"""
Testes que mantêm o que é versionado escrito para quem clonou o repositório.

Nenhum arquivo versionado cita o mantenedor pelo nome, fora da autoria e da licença; as
orientações para o Claude Code (``CLAUDE.md``, ``.claude/``) e as specs não dependem de comandos
(skills) que só existem na máquina do mantenedor; e nenhum arquivo traz caminho dessa máquina,
link para uma nota da memória do Claude nem rastro de uma sessão dele. O papel ("o mantenedor")
ocupa o lugar do nome, e o que só o mantenedor executa fica fora do repositório.
Isolamento: os testes leem o ``git ls-files``, então são pulados fora de um clone (um arquivo de
código-fonte, sem ``.git``); dentro de um, um ``git`` que falha é falha, nunca pulo.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta de testes.
_RAIZ = Path(__file__).resolve().parents[1]

# Autoria e licença são metadados, então o nome fica. Este arquivo o cita na regra abaixo.
_PODEM_CITAR_O_MANTENEDOR = {
    "LICENSE",
    "pyproject.toml",
    "tests/test_impessoalidade.py",
}

_NOME = re.compile(r"\bRyan\b")

# Comandos das skills pessoais: quem clona o repositório não os tem. As famílias entram por
# padrão, para que uma skill nova delas já seja pega. O lookbehind poupa um caminho como
# ``docs/stack.md`` ou ``/specs/``; o lookahead, uma palavra mais longa (``/specs``).
_COMANDO_PESSOAL = re.compile(
    r"(?<![\w/.-])/(spec|stack|idioma|qualidade|qualidade-python|estilo-arquivos|fechar-sessao"
    r"|limpar-branches|nova-interface|novo-projeto|preparar-release|retrospectiva"
    r"|revisar-dependabot|atualizar-[a-z]+|auditoria-[a-z]+|enxugar-[a-z]+)"
    r"(?![\w-])"
)

# Nota da memória do Claude: wikilink com hífen ou o caminho ``memory/<nome>``. Os blocos do TOML
# (``[[package]]``, ``[[verbete]]``) não têm hífen, e o ``in-memory/`` tem hífen antes da palavra:
# nenhum dos dois casa.
_LINK_DA_MEMORIA = re.compile(
    r"\[\[[a-z0-9]+(?:-[a-z0-9]+)+\]\]|(?<![\w/-])memory/[a-z0-9]+(?:-[a-z0-9]+)+"
)

# Caminho da máquina do mantenedor e rastro de sessão: não existem para quem clonou.
_RASTRO_DA_MAQUINA = re.compile(
    r"orientacoes-pessoais|~[\\/]\.claude|C:[\\/]+Users[\\/]+ryanv|/home/ryan"
    r"|CLAUDE\.md global|regra global|claude\.ai/(?:code/)?artifact",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _arquivos_versionados() -> list[str]:
    """
    Lista os arquivos que o git rastreia.

    Returns:
        list[str]: Caminhos relativos à raiz. Vazia fora de um clone (sem ``.git``); dentro de
        um, um ``git`` ausente ou que falha levanta exceção, e os testes falham em vez de pular.

    Raises:
        RuntimeError: Se, dentro de um clone, o ``git`` não estiver no ``PATH``.
    """
    if not (_RAIZ / ".git").exists():
        return []
    git = shutil.which("git")
    if git is None:
        msg = "o git não está no PATH, e os testes precisam do git ls-files"
        raise RuntimeError(msg)
    # Sem shell e com o caminho absoluto do git: nenhum argumento vem de fora.
    saida = subprocess.run(  # noqa: S603
        [git, "ls-files", "-z"],
        cwd=_RAIZ,
        capture_output=True,
        check=True,
    ).stdout
    return [nome for nome in saida.decode("utf-8").split("\0") if nome]


# Um arquivo de código-fonte não tem .git e é pulado; dentro de um clone, um git que falha é falha.
_DENTRO_DE_UM_CLONE = (_RAIZ / ".git").exists()
_VERSIONADOS = _arquivos_versionados()
_precisa_do_clone = pytest.mark.skipif(not _DENTRO_DE_UM_CLONE, reason="fora de um clone do git")


def _ocorrencias(caminhos: list[str], padrao: re.Pattern[str]) -> list[str]:
    """
    Acha as linhas dos arquivos dados que casam com um padrão.

    Um arquivo que não é texto UTF-8 (uma imagem, uma fonte) não tem o que conferir e é pulado.

    Args:
        caminhos (list[str]): Caminhos relativos à raiz.
        padrao (re.Pattern[str]): O que procurar em cada linha.

    Returns:
        list[str]: Uma entrada ``caminho:linha (trecho)`` por linha que casa.
    """
    achados: list[str] = []
    for caminho in caminhos:
        try:
            texto = (_RAIZ / caminho).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for numero, linha in enumerate(texto.splitlines(), start=1):
            casou = padrao.search(linha)
            if casou:
                achados.append(f"{caminho}:{numero} ({casou.group(0)})")
    return achados


# ---------------------------------------------------------------------------
# O nome do mantenedor
# ---------------------------------------------------------------------------


@_precisa_do_clone
def test_o_nome_do_mantenedor_so_aparece_na_autoria_e_na_licenca() -> None:
    """Cite o papel ("o mantenedor") no lugar do nome, ou deixe o trecho fora do repositório."""
    caminhos = [c for c in _VERSIONADOS if c not in _PODEM_CITAR_O_MANTENEDOR]
    # Controle positivo: a varredura percorre a árvore de verdade, não uma lista vazia.
    assert "README.md" in caminhos

    assert _ocorrencias(caminhos, _NOME) == []


def test_o_padrao_do_nome_pega_a_palavra_inteira() -> None:
    """Guarda da guarda: o nome é pego sozinho, mas não dentro de outra palavra."""
    assert _NOME.search("decisão do Ryan, em novembro")
    assert not _NOME.search("https://github.com/ryanvmorais/projeto e Bryant")


# ---------------------------------------------------------------------------
# As orientações para o Claude Code e as specs
# ---------------------------------------------------------------------------


@_precisa_do_clone
def test_claude_md_e_specs_nao_citam_skills_pessoais() -> None:
    """Descreva o procedimento no próprio arquivo: o clone de quem contribui não tem o comando."""
    caminhos = [c for c in _VERSIONADOS if c == "CLAUDE.md" or c.startswith((".claude/", "specs/"))]
    # Controle positivo: os dois lugares onde o comando costuma escapar entram na busca.
    assert "CLAUDE.md" in caminhos
    assert "specs/README.md" in caminhos

    assert _ocorrencias(caminhos, _COMANDO_PESSOAL) == []


# Escrita à parte do padrão de propósito: uma palavra que sair do padrão derruba o caso dela.
_TODO_COMANDO = [
    "spec",
    "stack",
    "idioma",
    "qualidade",
    "qualidade-python",
    "estilo-arquivos",
    "fechar-sessao",
    "limpar-branches",
    "enxugar-memoria",
    "enxugar-skill",
    "nova-interface",
    "novo-projeto",
    "preparar-release",
    "retrospectiva",
    "revisar-dependabot",
    "atualizar-docs",
    "atualizar-dependencias",
    "atualizar-ferramentas",
    "auditoria-seguranca",
    "auditoria-testes",
]


@pytest.mark.parametrize("skill", _TODO_COMANDO)
def test_o_padrao_das_skills_pega_cada_comando_e_poupa_o_caminho(skill: str) -> None:
    """Guarda da guarda, um comando por vez: uma palavra que sair do padrão falha aqui."""
    assert _COMANDO_PESSOAL.search(f"rode `/{skill}` antes"), skill
    assert not _COMANDO_PESSOAL.search(f"veja docs/{skill}.md e https://example.com/{skill}")


def test_o_padrao_das_skills_poupa_as_pastas_do_repositorio() -> None:
    """Guarda da guarda: as pastas ``specs/`` e ``docs/stack.md`` não são comando."""
    assert not _COMANDO_PESSOAL.search("veja /specs/README.md e specs/001-fundacao/")
    assert not _COMANDO_PESSOAL.search("o mapa em docs/stack.md e o job `qualidade`")


# ---------------------------------------------------------------------------
# Caminhos da máquina e rastro de sessão
# ---------------------------------------------------------------------------


@_precisa_do_clone
def test_nenhum_arquivo_tem_caminho_da_maquina_nem_rastro_de_sessao() -> None:
    """Quem clonou não tem a pasta pessoal do mantenedor nem o histórico das sessões dele."""
    caminhos = [c for c in _VERSIONADOS if c != "tests/test_impessoalidade.py"]
    # Controle positivo: a varredura percorre a árvore de verdade, não uma lista vazia.
    assert ".github/workflows/ci.yml" in caminhos

    assert _ocorrencias(caminhos, _RASTRO_DA_MAQUINA) == []


@pytest.mark.parametrize(
    "trecho",
    [
        "veja orientacoes-pessoais/projeto/operacao.md",
        "a regra em ~/.claude/regras/testes.md",
        r"a regra em ~\.claude\regras\testes.md",
        r"C:\Users\ryanv\Documents\projeto",
        "C:/Users/ryanv/Documents/projeto",
        "/home/ryanv/projeto",
        "como manda o CLAUDE.md global",
        "pela regra global de testes",
        "o mockup em https://claude.ai/artifact/123",
        "o mockup em https://claude.ai/code/artifact/123",
        # Em outra caixa: o Windows não distingue `C:\Users` de `c:\users`.
        r"c:\users\RyanV\Documents\projeto",
        "veja Orientacoes-Pessoais/projeto",
    ],
)
def test_o_padrao_da_maquina_pega_cada_forma(trecho: str) -> None:
    """Guarda da guarda, uma forma por vez: uma alternativa que sair do padrão falha aqui."""
    assert _RASTRO_DA_MAQUINA.search(trecho), trecho


@pytest.mark.parametrize(
    "trecho",
    ["Orientação para o Claude Code (claude.ai/code).", "a pasta /home/app do contêiner"],
)
def test_o_padrao_da_maquina_poupa_o_que_nao_e_do_mantenedor(trecho: str) -> None:
    """Guarda da guarda: o endereço do Claude Code e a pasta de outro usuário não são rastro."""
    assert not _RASTRO_DA_MAQUINA.search(trecho), trecho


# ---------------------------------------------------------------------------
# Notas da memória do Claude
# ---------------------------------------------------------------------------


@_precisa_do_clone
def test_nenhum_arquivo_aponta_para_a_memoria() -> None:
    """A memória do Claude fica na máquina do mantenedor: quem clonou não abre a nota."""
    caminhos = [c for c in _VERSIONADOS if c != "tests/test_impessoalidade.py"]
    # Controle positivo: a varredura percorre a árvore de verdade, não uma lista vazia.
    assert "CLAUDE.md" in caminhos

    assert _ocorrencias(caminhos, _LINK_DA_MEMORIA) == []


@pytest.mark.parametrize(
    "trecho",
    ["veja [[copiafiel-decisoes]]", "em memory/lacunas-conhecidas.md"],
)
def test_o_padrao_da_memoria_pega_cada_forma(trecho: str) -> None:
    """Guarda da guarda, uma forma por vez: uma alternativa que sair do padrão falha aqui."""
    assert _LINK_DA_MEMORIA.search(trecho), trecho


@pytest.mark.parametrize(
    "trecho",
    [
        "o bloco [[package]] do uv.lock",
        "o bloco [[verbete]] do glossário",
        "um cache in-memory/rapido-demais",
        "memory/notas",
    ],
)
def test_o_padrao_da_memoria_poupa_o_toml_e_o_in_memory(trecho: str) -> None:
    """Guarda da guarda: um bloco do TOML e uma palavra composta não são nota da memória."""
    assert not _LINK_DA_MEMORIA.search(trecho), trecho
