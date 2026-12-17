"""
Testes dos passos da publicação das imagens (``scripts/publicacao.py``).

A promessa desta parte: o ``conferir`` só deixa publicar a tag ``vX.Y.Z`` de um commit da
``main``, com a mesma versão no ``pyproject.toml`` e no ``copiafiel/__init__.py``, e recusa o
resto antes de qualquer outra leitura. Os rótulos ``org.opencontainers.image.*`` saem do
``pyproject.toml`` com a revisão e a major pedidas, e o digest lido de um arquivo OCI é o do
único manifesto de imagem ``linux/amd64``; um índice com mais de um manifesto é recusado, nunca
resolvido escolhendo um. O ``enviar`` lê as tags ``X.Y.Z-pgNN`` de todas as majors antes de
enviar qualquer uma, nunca muda uma tag já publicada e confere cada envio; o ``mover`` só move as
``pgNN`` com as quatro tags da versão no registro.
Isolamento: os arquivos OCI são montados com o ``tarfile`` em ``tmp_path``, e o ``pyproject.toml``
e o ``copiafiel/__init__.py`` dos casos de erro também; o ``git``, o ``skopeo`` e o registro são
falsos que registram as chamadas. Só a execução padrão e o teste do código de saída rodam um
processo, o próprio Python; nada fala com a rede.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from copiafiel import __version__
from publicacao import RAIZ, Resultado, executar_processo, main, versao_do_pacote

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# Um SHA de commit e dois digests de exemplo, no formato completo.
_REVISAO = "0123456789abcdef0123456789abcdef01234567"
_DIGEST = "sha256:" + "a" * 64
_OUTRO_DIGEST = "sha256:" + "b" * 64

# O tipo de mídia de um manifesto de imagem OCI.
_MANIFESTO_OCI = "application/vnd.oci.image.manifest.v1+json"


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _manifesto(digest: str = _DIGEST, **extras: Any) -> dict[str, Any]:
    """
    Monta o descritor de um manifesto, como o ``index.json`` o lista.

    Args:
        digest (str): O digest do manifesto.
        **extras (Any): Campos que substituem ou acrescentam aos do descritor.

    Returns:
        dict[str, Any]: O descritor.
    """
    return {"mediaType": _MANIFESTO_OCI, "digest": digest, "size": 1234, **extras}


def _arquivo_oci(tmp_path: Path, *manifestos: dict[str, Any], indice: bytes | None = None) -> Path:
    """
    Grava um arquivo OCI mínimo: o ``oci-layout`` e o ``index.json`` com os manifestos dados.

    Args:
        tmp_path (Path): A pasta temporária do teste.
        *manifestos (dict[str, Any]): Os descritores do índice.
        indice (bytes | None): O conteúdo do ``index.json`` no lugar do montado, ou ``None``.

    Returns:
        Path: O arquivo ``.tar``.
    """
    conteudo = {
        "oci-layout": json.dumps({"imageLayoutVersion": "1.0.0"}).encode(),
        "index.json": indice
        if indice is not None
        else json.dumps({"schemaVersion": 2, "manifests": list(manifestos)}).encode(),
    }
    arquivo = tmp_path / "copiafiel-pg17.tar"
    with tarfile.open(arquivo, "w") as tar:
        for nome, dados in conteudo.items():
            info = tarfile.TarInfo(nome)
            info.size = len(dados)
            tar.addfile(info, io.BytesIO(dados))
    return arquivo


def _rotulos(saida: str) -> dict[str, str]:
    """
    Lê a saída do subcomando ``rotulos``.

    Args:
        saida (str): As linhas ``chave=valor``.

    Returns:
        dict[str, str]: Os rótulos, na ordem impressa.
    """
    return dict(linha.split("=", 1) for linha in saida.splitlines())


def _pyproject(tmp_path: Path, texto: str) -> Path:
    """
    Grava um ``pyproject.toml`` numa pasta própria.

    Args:
        tmp_path (Path): A pasta temporária do teste.
        texto (str): O conteúdo.

    Returns:
        Path: A pasta, para passar como raiz.
    """
    (tmp_path / "pyproject.toml").write_text(texto, encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------------------
# rotulos
# ---------------------------------------------------------------------------


def test_os_rotulos_saem_do_pyproject_com_a_revisao_e_a_major(
    capsys: pytest.CaptureFixture[str],
) -> None:
    projeto = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["project"]

    assert main(["rotulos", "--revisao", _REVISAO, "--major", "17"]) == 0

    assert _rotulos(capsys.readouterr().out) == {
        "org.opencontainers.image.source": projeto["urls"]["Repository"],
        "org.opencontainers.image.version": projeto["version"],
        "org.opencontainers.image.revision": _REVISAO,
        "org.opencontainers.image.licenses": projeto["license"],
        "org.opencontainers.image.description": f"{projeto['description']} PostgreSQL 17.",
    }


def test_os_rotulos_seguem_a_versao_e_a_major_pedidas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _pyproject(
        tmp_path,
        '[project]\nversion = "2.3.4"\nlicense = "MIT"\ndescription = "Backup."\n'
        '[project.urls]\nRepository = "https://exemplo.invalid/repo"\n',
    )

    assert main(["rotulos", "--revisao", _REVISAO, "--major", "19"], raiz=raiz) == 0

    rotulos = _rotulos(capsys.readouterr().out)
    assert rotulos["org.opencontainers.image.version"] == "2.3.4"
    assert rotulos["org.opencontainers.image.licenses"] == "MIT"
    assert rotulos["org.opencontainers.image.source"] == "https://exemplo.invalid/repo"
    assert rotulos["org.opencontainers.image.description"] == "Backup. PostgreSQL 19."


@pytest.mark.parametrize(
    ("revisao", "major", "mensagem"),
    [
        (_REVISAO[:7], "17", "SHA completo"),
        (_REVISAO.upper(), "17", "SHA completo"),
        (_REVISAO, "pg17", "não é um número"),
        (_REVISAO, "017", "não é um número"),
    ],
)
def test_revisao_ou_major_fora_do_formato_sao_recusadas(
    revisao: str, major: str, mensagem: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["rotulos", "--revisao", revisao, "--major", major]) == 1

    saida = capsys.readouterr()
    assert saida.out == ""
    assert mensagem in saida.err


def test_pyproject_sem_um_campo_e_recusado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _pyproject(tmp_path, '[project]\nversion = "2.3.4"\n')

    assert main(["rotulos", "--revisao", _REVISAO, "--major", "17"], raiz=raiz) == 1

    saida = capsys.readouterr()
    assert saida.out == ""
    assert "falta o campo" in saida.err


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [(None, "não deu para ler"), ("[project", "não deu para ler"), ("[tool.x]\n", "[project]")],
)
def test_pyproject_ausente_ou_invalido_e_recusado(
    conteudo: str | None, mensagem: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = tmp_path if conteudo is None else _pyproject(tmp_path, conteudo)

    assert main(["rotulos", "--revisao", _REVISAO, "--major", "17"], raiz=raiz) == 1

    assert mensagem in capsys.readouterr().err


# ---------------------------------------------------------------------------
# digest
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "plataforma",
    [None, {"os": "linux", "architecture": "amd64"}],
    ids=["sem-plataforma", "linux-amd64"],
)
def test_o_digest_e_o_do_unico_manifesto_do_arquivo(
    plataforma: dict[str, str] | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    extras: dict[str, Any] = {} if plataforma is None else {"platform": plataforma}
    arquivo = _arquivo_oci(tmp_path, _manifesto(**extras))

    assert main(["digest", "--arquivo", str(arquivo)]) == 0

    assert capsys.readouterr().out == f"{_DIGEST}\n"


def test_indice_com_dois_manifestos_e_recusado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # O controle positivo é o teste acima: o mesmo arquivo com um manifesto só passa.
    arquivo = _arquivo_oci(tmp_path, _manifesto(), _manifesto(_OUTRO_DIGEST))

    assert main(["digest", "--arquivo", str(arquivo)]) == 1

    saida = capsys.readouterr()
    assert saida.out == ""
    assert "tem 2 manifesto(s)" in saida.err


@pytest.mark.parametrize(
    ("manifestos", "mensagem"),
    [
        ([], "tem 0 manifesto(s)"),
        (
            [_manifesto(mediaType="application/vnd.oci.image.index.v1+json")],
            "não é de imagem",
        ),
        (
            [_manifesto(platform={"os": "linux", "architecture": "arm64"})],
            "não é linux/amd64",
        ),
        ([_manifesto("sha256:curto")], "digest do manifesto"),
    ],
    ids=["vazio", "indice-aninhado", "arm64", "digest-invalido"],
)
def test_manifesto_fora_do_esperado_e_recusado(
    manifestos: list[dict[str, Any]],
    mensagem: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    arquivo = _arquivo_oci(tmp_path, *manifestos)

    assert main(["digest", "--arquivo", str(arquivo)]) == 1

    saida = capsys.readouterr()
    assert saida.out == ""
    assert mensagem in saida.err


@pytest.mark.parametrize(
    ("indice", "mensagem"),
    [(b"{", "não deu para ler"), (b"[]", "tem 0 manifesto(s)")],
    ids=["json-quebrado", "nao-e-objeto"],
)
def test_index_json_invalido_e_recusado(
    indice: bytes, mensagem: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arquivo = _arquivo_oci(tmp_path, indice=indice)

    assert main(["digest", "--arquivo", str(arquivo)]) == 1

    assert mensagem in capsys.readouterr().err


def test_arquivo_sem_o_index_json_ou_que_nao_e_tar_e_recusado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sem_indice = tmp_path / "sem-indice.tar"
    with tarfile.open(sem_indice, "w") as tar:
        tar.addfile(tarfile.TarInfo("oci-layout"), io.BytesIO(b""))
    indice_pasta = tmp_path / "indice-pasta.tar"
    with tarfile.open(indice_pasta, "w") as tar:
        pasta = tarfile.TarInfo("index.json")
        pasta.type = tarfile.DIRTYPE
        tar.addfile(pasta)
    nao_e_tar = tmp_path / "nao-e-tar.tar"
    nao_e_tar.write_bytes(b"isto nao e um tar")

    assert main(["digest", "--arquivo", str(sem_indice)]) == 1
    assert "não tem o index.json" in capsys.readouterr().err
    assert main(["digest", "--arquivo", str(indice_pasta)]) == 1
    assert "não tem o index.json" in capsys.readouterr().err
    assert main(["digest", "--arquivo", str(nao_e_tar)]) == 1
    assert "não deu para ler o arquivo OCI" in capsys.readouterr().err
    assert main(["digest", "--arquivo", str(tmp_path / "ausente.tar")]) == 1
    assert "não deu para ler o arquivo OCI" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# conferir
# ---------------------------------------------------------------------------


# A versão da tag dos testes e a ref que a publica.
_VERSAO_DA_TAG = "1.0.0"
_REF = f"refs/tags/v{_VERSAO_DA_TAG}"


class _GitFalso:
    """
    Faz o papel do ``git``: responde com um código fixo e registra cada chamada.

    Attributes:
        resultado (Resultado): A resposta de toda chamada.
        chamadas (list[list[str]]): Os argumentos de cada chamada, em ordem.
    """

    def __init__(self, codigo: int = 0, erro: str = "") -> None:
        self.resultado = Resultado(codigo, "", erro)
        self.chamadas: list[list[str]] = []

    def __call__(self, argumentos: Sequence[str]) -> Resultado:
        self.chamadas.append(list(argumentos))
        return self.resultado


def _repositorio(
    tmp_path: Path, projeto: str = _VERSAO_DA_TAG, pacote: str = _VERSAO_DA_TAG
) -> Path:
    """
    Monta uma raiz com a versão no ``pyproject.toml`` e no ``copiafiel/__init__.py``.

    Args:
        tmp_path (Path): A pasta temporária do teste.
        projeto (str): A versão do ``pyproject.toml``.
        pacote (str): A versão do ``copiafiel/__init__.py``.

    Returns:
        Path: A raiz.
    """
    raiz = tmp_path / "repo"
    (raiz / "copiafiel").mkdir(parents=True)
    (raiz / "pyproject.toml").write_text(f'[project]\nversion = "{projeto}"\n', encoding="utf-8")
    (raiz / "copiafiel" / "__init__.py").write_text(
        f'"""Pacote."""\n\n__version__ = "{pacote}"\n', encoding="utf-8"
    )
    return raiz


def _conferir(raiz: Path, git: _GitFalso, ref: str = _REF) -> int:
    """
    Roda o ``conferir`` com o ``git`` falso.

    Args:
        raiz (Path): A raiz do repositório.
        git (_GitFalso): O ``git`` falso.
        ref (str): A ref do evento.

    Returns:
        int: O código de saída.
    """
    return main(["conferir", "--ref", ref], raiz=raiz, executar=git)


def test_a_tag_de_versao_de_um_commit_da_main_publica(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _repositorio(tmp_path)
    git = _GitFalso()

    assert _conferir(raiz, git) == 0

    assert capsys.readouterr().out == f"{_VERSAO_DA_TAG}\n"
    # O commit do HEAD, o da tag no checkout, contra a main que o checkout trouxe.
    assert git.chamadas == [
        ["git", "-C", str(raiz), "merge-base", "--is-ancestor", "HEAD", "refs/remotes/origin/main"]
    ]


def test_a_versao_do_pacote_e_lida_sem_importar_o_pacote() -> None:
    # O __init__.py real, lido como texto: a mesma versão que o pacote importado expõe.
    assert versao_do_pacote(RAIZ) == __version__


@pytest.mark.parametrize(
    "ref",
    [
        "refs/tags/v1.0",
        "refs/tags/v1.0.0-rc.1",
        "refs/tags/teste",
        "refs/heads/main",
        "refs/tags/1.0.0",
        "refs/tags/v01.0.0",
        "refs/tags/v1.0.0.1",
    ],
    ids=["curta", "pre-versao", "teste", "branch", "sem-v", "zero-a-esquerda", "quatro-numeros"],
)
def test_a_ref_fora_do_formato_e_recusada_antes_de_tudo(
    ref: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # O controle positivo é a v1.0.0 do teste acima, na mesma raiz e com o mesmo git.
    git = _GitFalso()

    assert _conferir(_repositorio(tmp_path), git, ref) == 1

    assert git.chamadas == []
    erro = capsys.readouterr().err
    assert f"a ref {ref!r} não é uma tag de versão vX.Y.Z" in erro


@pytest.mark.parametrize(
    ("projeto", "pacote", "divergente"),
    [
        ("1.0.1", _VERSAO_DA_TAG, "o pyproject.toml tem '1.0.1'"),
        (_VERSAO_DA_TAG, "1.0.0.dev0", "o copiafiel/__init__.py tem '1.0.0.dev0'"),
    ],
    ids=["pyproject", "pacote"],
)
def test_a_versao_divergente_e_recusada_nomeando_as_duas(
    projeto: str,
    pacote: str,
    divergente: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    git = _GitFalso()

    assert _conferir(_repositorio(tmp_path, projeto, pacote), git) == 1

    assert git.chamadas == []
    erro = capsys.readouterr().err
    assert f"a tag v{_VERSAO_DA_TAG} publica a versão {_VERSAO_DA_TAG}, mas {divergente}" in erro
    assert " e o " not in erro


def test_as_duas_versoes_divergentes_sao_nomeadas_juntas(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _repositorio(tmp_path, "1.0.1", "1.0.2")

    assert _conferir(raiz, _GitFalso()) == 1

    assert (
        "mas o pyproject.toml tem '1.0.1' e o copiafiel/__init__.py tem '1.0.2'"
        in capsys.readouterr().err
    )


@pytest.mark.parametrize(
    ("conteudo", "mensagem"),
    [
        ("VERSAO = '1.0.0'\n", "não atribui um texto ao __version__"),
        ("__version__ = 100\n", "não atribui um texto ao __version__"),
        ("def (\n", "não deu para ler o copiafiel/__init__.py"),
    ],
    ids=["sem-version", "nao-e-texto", "nao-e-python"],
)
def test_o_pacote_sem_a_versao_legivel_e_recusado(
    conteudo: str, mensagem: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _repositorio(tmp_path)
    (raiz / "copiafiel" / "__init__.py").write_text(conteudo, encoding="utf-8")
    git = _GitFalso()

    assert _conferir(raiz, git) == 1

    assert git.chamadas == []
    assert mensagem in capsys.readouterr().err


def test_o_commit_fora_da_main_e_recusado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # O código 1 do `git merge-base --is-ancestor`: o commit não é ancestral da main.
    git = _GitFalso(1)

    assert _conferir(_repositorio(tmp_path), git) == 1

    assert len(git.chamadas) == 1
    erro = capsys.readouterr().err
    assert f"o commit da tag v{_VERSAO_DA_TAG} não está na main" in erro
    assert "só um commit da main é publicado" in erro


def test_o_git_que_falha_faz_a_conferencia_falhar_com_o_erro_dele(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Sem o histórico da main no checkout, o git sai com 128: não é "fora da main", é erro.
    git = _GitFalso(128, "fatal: Not a valid object name refs/remotes/origin/main\n")

    assert _conferir(_repositorio(tmp_path), git) == 1

    erro = capsys.readouterr().err
    assert f"não deu para conferir se o commit da tag v{_VERSAO_DA_TAG} está na main" in erro
    assert "fatal: Not a valid object name" in erro


# ---------------------------------------------------------------------------
# enviar e mover
# ---------------------------------------------------------------------------


# O registro dos testes, a versão do pyproject.toml deles e as majors das pastas docker/pgNN.
_REGISTRO = "localhost:5000/copiafiel"
_VERSAO = "2.3.4"
_MAJORS = ("16", "17", "18", "19")


def _digest(major: str) -> str:
    """
    Dá o digest do arquivo OCI de uma major nos testes: um diferente por major.

    Args:
        major (str): A major.

    Returns:
        str: O digest.
    """
    return "sha256:" + major[-1] * 64


class _SkopeoFalso:
    """
    Faz o papel do ``skopeo`` e do registro: guarda as tags e registra cada chamada.

    Attributes:
        tags (dict[str, str]): O digest de cada ``<registro>:<tag>`` no registro.
        arquivos (dict[str, str]): O digest de cada arquivo OCI, pelo caminho.
        chamadas (list[list[str]]): Os argumentos de cada chamada, em ordem.
        corromper (bool): Se o ``copy`` grava um digest diferente do da origem.
        falhas (dict[str, Resultado]): A resposta de um subcomando (``inspect``, ``copy``) que
            falha, no lugar da normal.
    """

    def __init__(self, arquivos: dict[str, str], tags: dict[str, str] | None = None) -> None:
        self.tags = dict(tags or {})
        self.arquivos = arquivos
        self.chamadas: list[list[str]] = []
        self.corromper = False
        self.falhas: dict[str, Resultado] = {}

    def __call__(self, argumentos: Sequence[str]) -> Resultado:
        self.chamadas.append(list(argumentos))
        assert argumentos[0] == "skopeo"
        subcomando = argumentos[1]
        if subcomando in self.falhas:
            return self.falhas[subcomando]
        if subcomando == "inspect":
            digest = self.tags.get(argumentos[-1].removeprefix("docker://"))
            if digest is None:
                return Resultado(2, "", "Error: reading manifest: manifest unknown\n")
            return Resultado(0, f"{digest}\n", "")
        assert subcomando == "copy"
        assert "--preserve-digests" in argumentos
        origem, destino = argumentos[-2], argumentos[-1].removeprefix("docker://")
        if origem.startswith("oci-archive:"):
            digest = self.arquivos[origem.removeprefix("oci-archive:")]
        else:
            digest = origem.rsplit("@", 1)[1]
        self.tags[destino] = _OUTRO_DIGEST if self.corromper else digest
        return Resultado(0, "", "")

    def resumo(self) -> list[tuple[str, str]]:
        """
        Resume as chamadas como ``(subcomando, destino)``.

        Returns:
            list[tuple[str, str]]: O subcomando e o último argumento, sem o ``docker://``.
        """
        return [(c[1], c[-1].removeprefix("docker://")) for c in self.chamadas]


def _raiz(tmp_path: Path, versao: str = _VERSAO, majors: Sequence[str] = _MAJORS) -> Path:
    """
    Monta uma raiz de repositório: o ``pyproject.toml`` com a versão e as pastas ``docker/pgNN``.

    Args:
        tmp_path (Path): A pasta temporária do teste.
        versao (str): A versão do projeto.
        majors (Sequence[str]): As majors com ``Dockerfile``.

    Returns:
        Path: A raiz.
    """
    raiz = tmp_path / "repo"
    raiz.mkdir()
    for major in majors:
        (raiz / "docker" / f"pg{major}").mkdir(parents=True)
        (raiz / "docker" / f"pg{major}" / "Dockerfile").write_text("FROM x\n", encoding="utf-8")
    (raiz / "pyproject.toml").write_text(f'[project]\nversion = "{versao}"\n', encoding="utf-8")
    return raiz


def _artefatos(tmp_path: Path, majors: Sequence[str] = _MAJORS) -> tuple[Path, dict[str, str]]:
    """
    Grava o arquivo OCI de cada major numa pasta de artefatos, cada um com o próprio digest.

    Args:
        tmp_path (Path): A pasta temporária do teste.
        majors (Sequence[str]): As majors.

    Returns:
        tuple[Path, dict[str, str]]: A pasta e o digest de cada arquivo, pelo caminho.
    """
    pasta = tmp_path / "artefatos"
    pasta.mkdir()
    digests = {}
    for major in majors:
        montado = _arquivo_oci(tmp_path, _manifesto(_digest(major)))
        arquivo = montado.rename(pasta / f"copiafiel-pg{major}.tar")
        digests[str(arquivo)] = _digest(major)
    return pasta, digests


def _tag(tag: str) -> str:
    """
    Dá a referência completa de uma tag no registro dos testes.

    Args:
        tag (str): A tag, como ``2.3.4-pg17``.

    Returns:
        str: ``<registro>:<tag>``.
    """
    return f"{_REGISTRO}:{tag}"


def _enviar(raiz: Path, pasta: Path, skopeo: _SkopeoFalso, *extras: str) -> int:
    """
    Roda o ``enviar`` contra o registro dos testes.

    Args:
        raiz (Path): A raiz do repositório.
        pasta (Path): A pasta dos artefatos.
        skopeo (_SkopeoFalso): O ``skopeo`` falso.
        *extras (str): Argumentos a mais.

    Returns:
        int: O código de saída.
    """
    argumentos = ["enviar", "--registro", _REGISTRO, "--artefatos", str(pasta), *extras]
    return main(argumentos, raiz=raiz, executar=skopeo)


def test_as_tags_seguem_a_versao_do_pyproject_e_as_majors_do_repositorio(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    projeto = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pasta, digests = _artefatos(tmp_path)
    skopeo = _SkopeoFalso(digests)

    assert _enviar(RAIZ, pasta, skopeo) == 0

    enviadas = [destino for subcomando, destino in skopeo.resumo() if subcomando == "copy"]
    assert enviadas == [_tag(f"{projeto['version']}-pg{major}") for major in _MAJORS]
    assert "erro" not in capsys.readouterr().err


def test_o_enviar_le_as_quatro_tags_e_envia_e_confere_cada_uma(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path)
    skopeo = _SkopeoFalso(digests)

    assert _enviar(_raiz(tmp_path), pasta, skopeo) == 0

    tags = [_tag(f"{_VERSAO}-pg{major}") for major in _MAJORS]
    assert skopeo.resumo() == [("inspect", tag) for tag in tags] + [
        passo for tag in tags for passo in (("copy", tag), ("inspect", tag))
    ]
    assert skopeo.tags == {_tag(f"{_VERSAO}-pg{m}"): _digest(m) for m in _MAJORS}
    copias = [c for c in skopeo.chamadas if c[1] == "copy"]
    assert [c[-2] for c in copias] == [
        f"oci-archive:{pasta / f'copiafiel-pg{m}.tar'}" for m in _MAJORS
    ]
    saida = capsys.readouterr().out
    assert saida.count(" enviada\n") == 4


def test_a_tag_ja_presente_com_o_mesmo_digest_nao_e_regravada(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path)
    existente = _tag(f"{_VERSAO}-pg17")
    skopeo = _SkopeoFalso(digests, {existente: _digest("17")})

    assert _enviar(_raiz(tmp_path), pasta, skopeo) == 0

    copiadas = [destino for subcomando, destino in skopeo.resumo() if subcomando == "copy"]
    assert existente not in copiadas
    # Controle positivo: a tag existente foi lida, e as ausentes das outras majors foram enviadas.
    assert ("inspect", existente) in skopeo.resumo()
    assert copiadas == [_tag(f"{_VERSAO}-pg{m}") for m in ("16", "18", "19")]
    assert f"{existente} {_digest('17')} já presente, mantida" in capsys.readouterr().out


def test_a_tag_com_outro_digest_faz_o_envio_falhar_sem_enviar_nenhuma(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _raiz(tmp_path)
    pasta, digests = _artefatos(tmp_path)
    divergente = _tag(f"{_VERSAO}-pg19")
    skopeo = _SkopeoFalso(digests, {divergente: _OUTRO_DIGEST})

    assert _enviar(raiz, pasta, skopeo) == 1

    assert [subcomando for subcomando, _ in skopeo.resumo()] == ["inspect"] * 4
    assert skopeo.tags == {divergente: _OUTRO_DIGEST}
    erro = capsys.readouterr().err
    assert "já foi publicada com outro conteúdo" in erro
    assert f"{divergente} aponta {_OUTRO_DIGEST}" in erro
    # Controle positivo: o mesmo cenário sem a divergência envia as quatro.
    sem_divergencia = _SkopeoFalso(digests)
    assert _enviar(raiz, pasta, sem_divergencia) == 0
    assert len(sem_divergencia.tags) == 4


def test_o_digest_que_nao_confere_depois_do_envio_faz_o_envio_falhar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path)
    skopeo = _SkopeoFalso(digests)
    skopeo.corromper = True

    assert _enviar(_raiz(tmp_path), pasta, skopeo) == 1

    tag = _tag(f"{_VERSAO}-pg16")
    assert skopeo.resumo()[-2:] == [("copy", tag), ("inspect", tag)]
    assert f"{tag} aponta {_OUTRO_DIGEST}, e não {_digest('16')}" in capsys.readouterr().err


def test_o_enviar_grava_os_digests_na_saida_do_passo(tmp_path: Path) -> None:
    pasta, digests = _artefatos(tmp_path)
    saida = tmp_path / "github_output"
    saida.write_text("anterior=1\n", encoding="utf-8")

    assert _enviar(_raiz(tmp_path), pasta, _SkopeoFalso(digests), "--saida", str(saida)) == 0

    linhas = saida.read_text(encoding="utf-8").splitlines()
    assert linhas == ["anterior=1", *(f"pg{m}={_digest(m)}" for m in _MAJORS)]


def test_a_saida_que_nao_pode_ser_gravada_faz_o_passo_falhar(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path)

    # Uma pasta no lugar do arquivo de saída.
    assert _enviar(_raiz(tmp_path), pasta, _SkopeoFalso(digests), "--saida", str(pasta)) == 1

    assert "não deu para gravar a saída do passo" in capsys.readouterr().err


def test_falta_um_arquivo_oci_e_nada_roda(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path, ("16", "17", "19"))
    skopeo = _SkopeoFalso(digests)

    assert _enviar(_raiz(tmp_path), pasta, skopeo) == 1

    assert skopeo.chamadas == []
    erro = capsys.readouterr().err
    assert "faltam os arquivos OCI" in erro
    assert "copiafiel-pg18.tar" in erro


@pytest.mark.parametrize(
    ("subcomando", "mensagem"),
    [("inspect", "não deu para ler"), ("copy", "não deu para enviar")],
)
def test_o_skopeo_que_falha_faz_o_passo_falhar_com_o_erro_dele(
    subcomando: str, mensagem: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path)
    skopeo = _SkopeoFalso(digests)
    skopeo.falhas[subcomando] = Resultado(1, "", "aviso\nError: dial tcp: no such host\n")

    assert _enviar(_raiz(tmp_path), pasta, skopeo) == 1

    erro = capsys.readouterr().err
    assert mensagem in erro
    assert erro.rstrip().endswith("Error: dial tcp: no such host")


def test_o_registro_que_devolve_um_digest_invalido_e_recusado(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pasta, digests = _artefatos(tmp_path)
    skopeo = _SkopeoFalso(digests)
    skopeo.falhas["inspect"] = Resultado(0, "sha256:curto\n", "")

    assert _enviar(_raiz(tmp_path), pasta, skopeo) == 1

    assert "digest inválido" in capsys.readouterr().err


def test_o_sem_tls_desliga_a_verificacao_so_quando_pedido(tmp_path: Path) -> None:
    raiz = _raiz(tmp_path)
    pasta, digests = _artefatos(tmp_path)
    com_tls = _SkopeoFalso(digests)
    sem_tls = _SkopeoFalso(digests)

    assert _enviar(raiz, pasta, com_tls) == 0
    assert _enviar(raiz, pasta, sem_tls, "--sem-tls") == 0

    assert not any("verify=false" in a for c in com_tls.chamadas for a in c)
    for chamada in sem_tls.chamadas:
        opcoes = {a for a in chamada if a.endswith("verify=false")}
        esperadas = (
            {"--tls-verify=false"}
            if chamada[1] == "inspect"
            else {
                "--src-tls-verify=false",
                "--dest-tls-verify=false",
            }
        )
        assert opcoes == esperadas, chamada


@pytest.mark.parametrize(
    ("registro", "versao", "majors", "mensagem"),
    [
        ("localhost:5000/copiafiel:1.0", _VERSAO, _MAJORS, "sem tag"),
        ("Localhost/copiafiel", _VERSAO, _MAJORS, "sem tag"),
        (_REGISTRO, "1.0+local", _MAJORS, "não cabe numa tag"),
        (_REGISTRO, _VERSAO, (), "nenhuma pasta docker/pgNN"),
    ],
    ids=["com-tag", "maiuscula", "versao-local", "sem-majors"],
)
def test_registro_versao_ou_majors_invalidos_sao_recusados(
    registro: str,
    versao: str,
    majors: tuple[str, ...],
    mensagem: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # O controle positivo é o teste do mover logo abaixo: registro, versão e majors válidos movem.
    raiz = _raiz(tmp_path, versao=versao, majors=majors)
    skopeo = _SkopeoFalso({})

    assert main(["mover", "--registro", registro], raiz=raiz, executar=skopeo) == 1

    assert skopeo.chamadas == []
    assert mensagem in capsys.readouterr().err


def test_o_mover_aponta_cada_pgnn_para_o_digest_da_versao(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    versoes = {_tag(f"{_VERSAO}-pg{m}"): _digest(m) for m in _MAJORS}
    # A pg17 aponta uma versão anterior: o movimento a atualiza.
    skopeo = _SkopeoFalso({}, {**versoes, _tag("pg17"): _OUTRO_DIGEST})

    argumentos = ["mover", "--registro", _REGISTRO]
    assert main(argumentos, raiz=_raiz(tmp_path), executar=skopeo) == 0

    assert skopeo.tags == {**versoes, **{_tag(f"pg{m}"): _digest(m) for m in _MAJORS}}
    copias = [c for c in skopeo.chamadas if c[1] == "copy"]
    assert [c[-2] for c in copias] == [f"docker://{_REGISTRO}@{_digest(m)}" for m in _MAJORS]
    assert skopeo.resumo()[4:6] == [("copy", _tag("pg16")), ("inspect", _tag("pg16"))]
    assert f"{_tag('pg19')} -> {_digest('19')}" in capsys.readouterr().out


def test_o_mover_sem_uma_tag_da_versao_nao_move_nenhuma(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raiz = _raiz(tmp_path)
    versoes = {_tag(f"{_VERSAO}-pg{m}"): _digest(m) for m in _MAJORS}
    sem_pg19 = {tag: d for tag, d in versoes.items() if not tag.endswith("-pg19")}
    skopeo = _SkopeoFalso({}, sem_pg19)

    assert main(["mover", "--registro", _REGISTRO], raiz=raiz, executar=skopeo) == 1

    assert [subcomando for subcomando, _ in skopeo.resumo()] == ["inspect"] * 4
    assert skopeo.tags == sem_pg19
    assert f"{_tag(f'{_VERSAO}-pg19')} não está no registro" in capsys.readouterr().err
    # Controle positivo: com as quatro, o mesmo mover move.
    completo = _SkopeoFalso({}, versoes)
    assert main(["mover", "--registro", _REGISTRO], raiz=raiz, executar=completo) == 0
    assert len(completo.tags) == 8


def test_a_execucao_padrao_roda_o_processo_e_devolve_o_resultado() -> None:
    # O filho escreve UTF-8, como o skopeo; no Windows, o print usaria a página de código.
    filho = (
        "import sys; sys.stdout.buffer.write('ç\\n'.encode()); sys.stderr.write('e'); sys.exit(3)"
    )
    resultado = executar_processo([sys.executable, "-c", filho])

    assert resultado == Resultado(3, "ç\n", "e")


def test_o_script_rodado_pelo_workflow_sai_com_o_codigo_do_passo() -> None:
    # O workflow só vê o código do processo: um script que saísse sempre com 0 publicaria uma
    # tag recusada. A recusa vem antes do git, e nenhum dos dois casos fala com a rede.
    def rodar(*argumentos: str) -> subprocess.CompletedProcess[bytes]:
        script = str(RAIZ / "scripts" / "publicacao.py")
        return subprocess.run(  # noqa: S603
            [sys.executable, script, *argumentos], capture_output=True, check=False
        )

    recusada = rodar("conferir", "--ref", "refs/heads/main")
    aceita = rodar("rotulos", "--revisao", _REVISAO, "--major", "17")

    assert (recusada.returncode, recusada.stdout) == (1, b"")
    assert recusada.stderr.startswith(b"erro: a ref 'refs/heads/main' ")
    assert (aceita.returncode, aceita.stderr) == (0, b"")
    assert aceita.stdout.startswith(b"org.opencontainers.image.source=https://")


def test_sem_subcomando_a_linha_de_comando_falha() -> None:
    with pytest.raises(SystemExit) as saida:
        main([])

    assert saida.value.code == 2
