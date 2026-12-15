"""
Calcula e confere o que a publicação das imagens no registro usa.

Os workflows de imagem só encadeiam passos; as decisões ficam aqui, testáveis sem rede. Cada
subcomando sai com 0, ou com 1 e uma mensagem que nomeia o problema. Usa só a biblioteca padrão.

Subcomandos::

    uv run --no-project scripts/publicacao.py rotulos --revisao <sha> --major 17
    uv run --no-project scripts/publicacao.py digest --arquivo copiafiel-pg17.tar

``rotulos`` imprime os rótulos ``org.opencontainers.image.*`` da imagem, um ``chave=valor`` por
linha, lidos do ``pyproject.toml``. ``digest`` imprime o digest do único manifesto de um arquivo
OCI, o mesmo que o registro vai mostrar, e recusa um índice com mais de um manifesto ou com outra
plataforma que não ``linux/amd64``.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import tarfile
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta do script.
RAIZ: Final = Path(__file__).resolve().parents[1]

# O prefixo dos rótulos padrão de imagem da OCI.
PREFIXO: Final = "org.opencontainers.image."

# Os tipos de mídia de um manifesto de imagem de uma plataforma só; um índice dentro do índice é
# imagem multiplataforma, que a publicação não faz.
MANIFESTOS: Final = frozenset(
    {
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    }
)

# A única plataforma publicada.
PLATAFORMA: Final = {"os": "linux", "architecture": "amd64"}

# Os formatos aceitos: o SHA completo de um commit, uma major e um digest SHA-256.
REVISAO: Final = re.compile(r"[0-9a-f]{40}")
MAJOR: Final = re.compile(r"[1-9][0-9]*")
DIGEST: Final = re.compile(r"sha256:[0-9a-f]{64}")

# Os códigos de saída do script.
SAIDA_OK: Final = 0
SAIDA_ERRO: Final = 1


class ErroDePublicacao(Exception):
    """Um problema que impede o passo; a mensagem é a que sai no log."""


# ---------------------------------------------------------------------------
# Rótulos
# ---------------------------------------------------------------------------


def ler_projeto(raiz: Path) -> dict[str, Any]:
    """
    Lê a seção ``[project]`` do ``pyproject.toml``.

    Args:
        raiz (Path): A pasta do ``pyproject.toml``.

    Returns:
        dict[str, Any]: A seção, como o ``tomllib`` a devolve.

    Raises:
        ErroDePublicacao: O arquivo falta, não é TOML ou não tem a seção.
    """
    caminho = raiz / "pyproject.toml"
    try:
        dados = tomllib.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as erro:
        raise ErroDePublicacao(f"não deu para ler o {caminho.name}: {erro}") from erro
    projeto = dados.get("project")
    if not isinstance(projeto, dict):
        raise ErroDePublicacao(f"o {caminho.name} não tem a seção [project]")
    return projeto


def rotulos(projeto: dict[str, Any], revisao: str, major: str) -> dict[str, str]:
    """
    Calcula os rótulos ``org.opencontainers.image.*`` da imagem de uma major.

    Args:
        projeto (dict[str, Any]): A seção ``[project]`` do ``pyproject.toml``.
        revisao (str): O SHA completo do commit construído.
        major (str): A major do PostgreSQL da imagem.

    Returns:
        dict[str, str]: O nome completo de cada rótulo e o valor dele, na ordem de impressão.

    Raises:
        ErroDePublicacao: A revisão ou a major estão fora do formato, ou falta um campo no projeto.
    """
    if not REVISAO.fullmatch(revisao):
        raise ErroDePublicacao(f"a revisão {revisao!r} não é o SHA completo de um commit")
    if not MAJOR.fullmatch(major):
        raise ErroDePublicacao(f"a major {major!r} não é um número")
    try:
        valores = {
            "source": projeto["urls"]["Repository"],
            "version": projeto["version"],
            "revision": revisao,
            "licenses": projeto["license"],
            "description": f"{projeto['description']} PostgreSQL {major}.",
        }
    except (KeyError, TypeError) as erro:
        raise ErroDePublicacao(f"falta o campo {erro} na seção [project]") from erro
    return {f"{PREFIXO}{chave}": str(valor) for chave, valor in valores.items()}


# ---------------------------------------------------------------------------
# Digest do arquivo OCI
# ---------------------------------------------------------------------------


def digest_do_arquivo(arquivo: Path) -> str:
    """
    Lê o digest do único manifesto de imagem de um arquivo OCI.

    Args:
        arquivo (Path): O arquivo ``.tar`` gravado pelo ``buildx`` com ``type=oci``.

    Returns:
        str: O digest, como ``sha256:<64 hex>``.

    Raises:
        ErroDePublicacao: O arquivo não é um arquivo OCI legível, o índice não tem exatamente um
            manifesto de imagem, ou a plataforma declarada não é ``linux/amd64``.
    """
    try:
        with tarfile.open(arquivo) as tar:
            membro = tar.extractfile("index.json")
            if membro is None:
                # Um index.json que é pasta ou link não é o índice de um arquivo OCI.
                raise KeyError("index.json")
            indice = json.loads(membro.read())
    except KeyError as erro:
        raise ErroDePublicacao(f"{arquivo.name} não tem o index.json de um arquivo OCI") from erro
    except (OSError, tarfile.TarError, ValueError) as erro:
        raise ErroDePublicacao(f"não deu para ler o arquivo OCI {arquivo.name}: {erro}") from erro

    manifestos = indice.get("manifests") if isinstance(indice, dict) else None
    if not isinstance(manifestos, list) or len(manifestos) != 1:
        quantos = len(manifestos) if isinstance(manifestos, list) else 0
        raise ErroDePublicacao(
            f"o índice de {arquivo.name} tem {quantos} manifesto(s); a publicação espera um só, "
            "de linux/amd64, sem as atestações do buildx"
        )
    manifesto = manifestos[0]
    if not isinstance(manifesto, dict) or manifesto.get("mediaType") not in MANIFESTOS:
        tipo = manifesto.get("mediaType") if isinstance(manifesto, dict) else None
        raise ErroDePublicacao(f"o manifesto de {arquivo.name} não é de imagem: {tipo}")
    plataforma = manifesto.get("platform")
    if plataforma is not None and (
        not isinstance(plataforma, dict)
        or {chave: plataforma.get(chave) for chave in PLATAFORMA} != PLATAFORMA
    ):
        raise ErroDePublicacao(f"a plataforma de {arquivo.name} não é linux/amd64: {plataforma}")
    digest = manifesto.get("digest")
    if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
        raise ErroDePublicacao(f"o digest do manifesto de {arquivo.name} é inválido: {digest!r}")
    return digest


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------


def _analisador() -> argparse.ArgumentParser:
    """
    Monta o analisador da linha de comando, com um subcomando por passo.

    Returns:
        argparse.ArgumentParser: Com os subcomandos ``rotulos`` e ``digest``.
    """
    analisador = argparse.ArgumentParser(description="Passos da publicação das imagens.")
    subcomandos = analisador.add_subparsers(dest="subcomando", required=True)

    rotulos_ = subcomandos.add_parser("rotulos", help="imprime os rótulos OCI da imagem")
    rotulos_.add_argument("--revisao", required=True, help="o SHA completo do commit construído")
    rotulos_.add_argument("--major", required=True, help="a major do PostgreSQL da imagem")

    digest = subcomandos.add_parser("digest", help="imprime o digest do manifesto do arquivo OCI")
    digest.add_argument("--arquivo", type=Path, required=True, help="o arquivo OCI (.tar)")
    return analisador


def main(argv: Sequence[str] | None = None, *, raiz: Path = RAIZ) -> int:
    """
    Roda o script.

    Args:
        argv (Sequence[str] | None): Os argumentos; ``None`` para os da linha de comando.
        raiz (Path): A raiz do repositório, onde está o ``pyproject.toml``; os testes passam outra.

    Returns:
        int: ``0`` com o passo feito, ``1`` com o problema impresso no erro padrão.
    """
    argumentos = _analisador().parse_args(argv)
    try:
        if argumentos.subcomando == "rotulos":
            calculados = rotulos(ler_projeto(raiz), argumentos.revisao, argumentos.major)
            for chave, valor in calculados.items():
                print(f"{chave}={valor}")
        else:
            print(digest_do_arquivo(argumentos.arquivo))
    except ErroDePublicacao as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return SAIDA_ERRO
    return SAIDA_OK


if __name__ == "__main__":
    # A saída vira rótulo da imagem: UTF-8 e linhas com `\n`, mesmo onde o sistema usa outra
    # codificação ou o `\r\n`.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.exit(main())
