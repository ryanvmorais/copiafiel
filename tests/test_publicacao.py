"""
Testes dos passos da publicação das imagens (``scripts/publicacao.py``).

A promessa desta parte: os rótulos ``org.opencontainers.image.*`` saem do ``pyproject.toml`` com a
revisão e a major pedidas, e o digest lido de um arquivo OCI é o do único manifesto de imagem
``linux/amd64``; um índice com mais de um manifesto é recusado, nunca resolvido escolhendo um.
Isolamento: os arquivos OCI são montados com o ``tarfile`` em ``tmp_path``, e o ``pyproject.toml``
dos casos de erro também; nada roda processo nem fala com a rede.
"""

from __future__ import annotations

import io
import json
import tarfile
import tomllib
from pathlib import Path
from typing import Any

import pytest

from publicacao import RAIZ, main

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


def test_sem_subcomando_a_linha_de_comando_falha() -> None:
    with pytest.raises(SystemExit) as saida:
        main([])

    assert saida.value.code == 2
