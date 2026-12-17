"""
Testes dos hooks do Claude Code (``.claude/hooks/``).

A promessa: cada hook roda com a sessão em qualquer pasta, porque o comando parte da raiz do
projeto, e os que agem sobre o arquivo editado só agem no que é do projeto. O agente também edita
arquivo de fora (um rascunho numa pasta temporária, outro projeto aberto na mesma sessão), e o
hook não pode formatar nem bloquear o que não é daqui.
Isolamento: os hooks rodam de verdade, com o evento pelo stdin, como o Claude Code faz. O arquivo
de fora fica em ``tmp_path`` e o de dentro, numa pasta criada e apagada pelo teste. O diagnóstico
da abertura da sessão roda sobre uma pasta vazia em ``tmp_path``.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------

_RAIZ = Path(__file__).resolve().parents[1]
_HOOKS = _RAIZ / ".claude" / "hooks"


def _carregar(nome: str) -> ModuleType:
    """
    Importa um módulo de ``.claude/hooks/``, que não é pacote.

    Args:
        nome (str): nome do arquivo, sem a extensão.

    Returns:
        ModuleType: o módulo carregado.
    """
    # Os hooks importam o `projeto` como o Python faz ao rodar o script: pela pasta dele.
    if str(_HOOKS) not in sys.path:
        sys.path.insert(0, str(_HOOKS))
    especificacao = importlib.util.spec_from_file_location(nome, _HOOKS / f"{nome}.py")
    assert especificacao is not None
    assert especificacao.loader is not None
    modulo = importlib.util.module_from_spec(especificacao)
    especificacao.loader.exec_module(modulo)
    return modulo


_projeto = _carregar("projeto")


def _rodar_hook(nome: str, evento: dict[str, object]) -> subprocess.CompletedProcess[str]:
    """
    Roda um hook como o Claude Code roda: o evento, em JSON, pelo stdin.

    Args:
        nome (str): nome do arquivo em ``.claude/hooks/``.
        evento (dict[str, object]): o evento enviado ao hook.

    Returns:
        subprocess.CompletedProcess[str]: o processo terminado, com o código e o stderr.
    """
    return subprocess.run(  # noqa: S603
        [sys.executable, str(_HOOKS / nome)],
        input=json.dumps(evento),
        capture_output=True,
        text=True,
        check=False,
    )


def _edicao_de(caminho: Path) -> dict[str, object]:
    """
    Monta o evento de uma edição.

    Args:
        caminho (Path): caminho absoluto do arquivo editado.

    Returns:
        dict[str, object]: o evento, como o Claude Code o envia ao hook.
    """
    return {"tool_name": "Edit", "tool_input": {"file_path": str(caminho)}}


@pytest.fixture
def pasta_do_projeto() -> Iterator[Path]:
    """
    Cria uma pasta temporária dentro do projeto e a apaga no fim do teste.

    O hook decide pelo caminho, e o controle positivo precisa de um arquivo que seja mesmo do
    projeto.

    Yields:
        Path: a pasta criada, ao lado deste arquivo.
    """
    pasta = Path(tempfile.mkdtemp(prefix="tmp-hook-", dir=Path(__file__).parent))
    yield pasta
    shutil.rmtree(pasta, ignore_errors=True)


# ---------------------------------------------------------------------------
# Comandos do settings.json
# ---------------------------------------------------------------------------


# O comando que acha o script com a sessão em qualquer pasta; o grupo é o script.
_COMANDO = re.compile(r'python3 "\$CLAUDE_PROJECT_DIR/(\.claude/hooks/\w+\.py)"')


def test_comandos_partem_da_raiz_e_apontam_para_script_que_existe() -> None:
    # Com caminho relativo, o comando só acha o script com a sessão na raiz; numa subpasta, a
    # edição que o hook devia bloquear passa.
    configuracao = json.loads((_RAIZ / ".claude" / "settings.json").read_text(encoding="utf-8"))
    comandos = [
        hook["command"]
        for grupos in configuracao["hooks"].values()
        for grupo in grupos
        for hook in grupo["hooks"]
    ]
    # Sem comando a conferir, o laço abaixo passaria de graça.
    assert comandos, "esperava hooks no settings.json"

    for comando in comandos:
        achado = _COMANDO.fullmatch(comando)
        assert achado, f"o comando '{comando}' não parte de $CLAUDE_PROJECT_DIR"
        assert (_RAIZ / achado[1]).is_file(), f"o script '{achado[1]}' não existe"


# ---------------------------------------------------------------------------
# O que é do projeto
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("partes", "esperado"),
    [
        (("pyproject.toml",), "pyproject.toml"),
        (("copiafiel", "__main__.py"), "copiafiel/__main__.py"),
        # Uma pasta do projeto cujo nome começa com dois pontos não é "a pasta de cima".
        (("..rascunho", "x.py"), "..rascunho/x.py"),
    ],
)
def test_da_o_caminho_relativo_do_arquivo_do_projeto(
    partes: tuple[str, ...], esperado: str
) -> None:
    assert _projeto.relativo_ao_projeto(str(_RAIZ.joinpath(*partes))) == esperado


@pytest.mark.parametrize(
    "caminho",
    [
        pytest.param(_RAIZ, id="raiz"),
        pytest.param(_RAIZ.parent, id="pasta_de_cima"),
        pytest.param(_RAIZ.parent / "x.py", id="arquivo_da_pasta_de_cima"),
        # O nome começa igual ao do projeto: comparar só o começo do texto o tomaria por dele.
        pytest.param(_RAIZ.parent / f"{_RAIZ.name}-copia" / "x.py", id="pasta_vizinha_parecida"),
        pytest.param(Path(tempfile.gettempdir()) / "x.py", id="pasta_temporaria"),
    ],
)
def test_da_none_para_o_que_fica_fora_do_projeto(caminho: Path) -> None:
    assert _projeto.relativo_ao_projeto(str(caminho)) is None


@pytest.mark.parametrize("caminho", ["", "pyproject.toml"], ids=["vazio", "relativo"])
def test_da_none_para_caminho_vazio_ou_relativo(
    caminho: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Da raiz, o caminho relativo apontaria para dentro do projeto se fosse resolvido.
    monkeypatch.chdir(_RAIZ)

    assert _projeto.relativo_ao_projeto(caminho) is None


@pytest.mark.skipif(sys.platform != "win32", reason="letra de unidade só existe no Windows")
def test_da_none_para_outra_unidade_de_disco() -> None:
    outra_unidade = "Y" if str(_RAIZ).upper().startswith("Z") else "Z"

    assert _projeto.relativo_ao_projeto(f"{outra_unidade}:\\projeto\\x.py") is None


# ---------------------------------------------------------------------------
# Proteção do que é gerado
# ---------------------------------------------------------------------------


# No Windows e no macOS, o nome em maiúsculas é o mesmo arquivo.
@pytest.mark.parametrize("relativo", ["uv.lock", "UV.LOCK"])
def test_bloqueia_a_edicao_do_arquivo_gerado(relativo: str) -> None:
    resultado = _rodar_hook("guard_generated.py", _edicao_de(_RAIZ / relativo))

    assert resultado.returncode == 2
    assert resultado.stderr.startswith("Edicao bloqueada: ")


# Um arquivo qualquer e dois de nome parecido com o protegido, que não são gerados.
@pytest.mark.parametrize("relativo", ["pyproject.toml", "notas-uv.lock", "docs/uv.lock"])
def test_deixa_editar_o_que_nao_e_gerado(relativo: str) -> None:
    resultado = _rodar_hook("guard_generated.py", _edicao_de(_RAIZ / relativo))

    assert resultado.returncode == 0
    assert resultado.stderr == ""


def test_nao_se_mete_com_o_uv_lock_de_fora_do_projeto(tmp_path: Path) -> None:
    resultado = _rodar_hook("guard_generated.py", _edicao_de(tmp_path / "uv.lock"))

    assert resultado.returncode == 0
    assert resultado.stderr == ""


# ---------------------------------------------------------------------------
# Formatação do arquivo editado
# ---------------------------------------------------------------------------


# Um módulo válido que o ruff reescreve: é o que mostra se o hook agiu.
_SEM_FORMATAR = b'"""Amostra."""\n\nx=1\n'
# O mesmo módulo depois do ``ruff format``.
_FORMATADO = b'"""Amostra."""\n\nx = 1\n'


def test_formata_o_arquivo_do_projeto_e_deixa_como_esta_o_de_fora(
    pasta_do_projeto: Path, tmp_path: Path
) -> None:
    dentro = pasta_do_projeto / "amostra.py"
    fora = tmp_path / "amostra.py"
    dentro.write_bytes(_SEM_FORMATAR)
    fora.write_bytes(_SEM_FORMATAR)

    assert _rodar_hook("project_format.py", _edicao_de(dentro)).returncode == 0
    assert _rodar_hook("project_format.py", _edicao_de(fora)).returncode == 0

    assert dentro.read_bytes() == _FORMATADO
    assert fora.read_bytes() == _SEM_FORMATAR


# ---------------------------------------------------------------------------
# Validação no fim do turno
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "esperado"),
    [
        (" M copiafiel/__main__.py\n", True),
        ("?? tests/test_novo.py\n", True),
        ("R  velho.py -> novo.py\n", True),
        (" M pyproject.toml\n?? README.md\n", False),
        ("", False),
    ],
    ids=["mudado", "novo", "renomeado", "sem_py", "vazio"],
)
def test_valida_so_quando_ha_python_mudado(status: str, esperado: bool) -> None:
    assert _carregar("validate").ha_python_mudado(status) is esperado


# ---------------------------------------------------------------------------
# Diagnóstico da abertura da sessão
# ---------------------------------------------------------------------------


def test_avisa_do_venv_e_do_pre_commit_que_faltam(tmp_path: Path) -> None:
    avisos = _carregar("session_start").avisos(tmp_path)

    assert [aviso.split("]")[0] for aviso in avisos] == ["[.venv", "[pre-commit"]


def test_nao_avisa_com_o_ambiente_em_dia(tmp_path: Path) -> None:
    # Controle positivo do teste acima: com o .venv e o hook ativo, nenhum aviso.
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "python").touch()
    for argumentos in (["init", "-q"], ["config", "core.hooksPath", ".githooks"]):
        # Lista de argumentos, sem shell; o `git` vem do PATH, como no hook.
        subprocess.run(["git", "-C", str(tmp_path), *argumentos], check=True)  # noqa: S603, S607

    assert _carregar("session_start").avisos(tmp_path) == []
