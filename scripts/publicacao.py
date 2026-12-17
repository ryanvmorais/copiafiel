"""
Calcula e confere o que a publicação das imagens no registro usa.

Os workflows de imagem só encadeiam passos; as decisões ficam aqui, testáveis sem rede. Cada
subcomando sai com 0, ou com 1 e uma mensagem que nomeia o problema. Usa só a biblioteca padrão.

Subcomandos::

    uv run --no-project scripts/publicacao.py conferir --ref refs/tags/v1.2.3
    uv run --no-project scripts/publicacao.py rotulos --revisao <sha> --major 17
    uv run --no-project scripts/publicacao.py digest --arquivo copiafiel-pg17.tar
    uv run --no-project scripts/publicacao.py enviar --registro <nome> --artefatos <pasta>
    uv run --no-project scripts/publicacao.py mover --registro <nome>

``conferir`` decide se uma ref publica: só a tag ``vX.Y.Z``, com a mesma versão no
``pyproject.toml`` e no ``copiafiel/__init__.py``, num commit da ``main``; imprime a versão.
``rotulos`` imprime os rótulos ``org.opencontainers.image.*`` da imagem, um ``chave=valor`` por
linha, lidos do ``pyproject.toml``. ``digest`` imprime o digest do único manifesto de um arquivo
OCI, o mesmo que o registro vai mostrar, e recusa um índice com mais de um manifesto ou com outra
plataforma que não ``linux/amd64``.

``enviar`` publica a tag ``X.Y.Z-pgNN`` de cada major (as pastas ``docker/pgNN``), com a versão do
``pyproject.toml``, a partir do arquivo ``copiafiel-pgNN.tar`` da pasta de artefatos. Primeiro lê
as quatro tags no registro: uma com outro digest faz o passo falhar antes de qualquer envio, e uma
com o mesmo digest fica como está (a retomada de uma publicação interrompida). ``mover`` aponta
cada ``pgNN`` para o digest de ``X.Y.Z-pgNN``, só depois de achar as quatro. O ``skopeo`` faz as
leituras e os envios, sempre com o digest preservado; ``--sem-tls`` serve ao registro local do
ensaio, que só fala HTTP.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tarfile
import tomllib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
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

# O nome de um repositório num registro, sem tag nem digest: `localhost:5000/copiafiel`,
# `ghcr.io/dono/copiafiel`.
REGISTRO: Final = re.compile(r"[a-z0-9.-]+(:[0-9]+)?(/[a-z0-9._-]+)+")

# O que uma tag aceita (a especificação de distribuição da OCI), para a versão que vai nela.
TAG: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")

# A ref de uma tag de versão: `refs/tags/vX.Y.Z`, com três números sem zero à esquerda. Uma
# pré-versão (`v1.0.0-rc.1`), uma versão curta (`v1.0`) e uma branch não publicam.
REF_DE_VERSAO: Final = re.compile(
    r"refs/tags/v((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))"
)

# A main como o checkout com o histórico completo a traz; só um commit dela publica.
MAIN: Final = "refs/remotes/origin/main"

# O código com que o `git merge-base --is-ancestor` diz que o commit não está na branch; um erro
# do git (ref ausente, pasta que não é repositório) sai com outro.
GIT_FORA_DA_BRANCH: Final = 1

# O código com que o `skopeo inspect` diz que a imagem não existe no registro; erro de rede, de
# credencial ou de argumento sai com 1.
SKOPEO_AUSENTE: Final = 2

# Os códigos de saída do script.
SAIDA_OK: Final = 0
SAIDA_ERRO: Final = 1


class ErroDePublicacao(Exception):
    """Um problema que impede o passo; a mensagem é a que sai no log."""


@dataclass(frozen=True)
class Resultado:
    """
    O fim de um processo: o código de saída e o que ele escreveu.

    Attributes:
        codigo (int): O código de saída.
        saida (str): A saída padrão.
        erro (str): O erro padrão.
    """

    codigo: int
    saida: str
    erro: str


# Roda um processo pela lista de argumentos e devolve o resultado; os testes passam uma falsa.
type Executar = Callable[[Sequence[str]], Resultado]


def executar_processo(argumentos: Sequence[str]) -> Resultado:
    """
    Roda um processo sem shell e espera o fim dele.

    Args:
        argumentos (Sequence[str]): O programa e os argumentos.

    Returns:
        Resultado: O código de saída, a saída e o erro padrão.
    """
    processo = subprocess.run(  # noqa: S603 - lista de argumentos montada no script, sem shell
        list(argumentos), capture_output=True, text=True, encoding="utf-8", check=False
    )
    return Resultado(processo.returncode, processo.stdout, processo.stderr)


# ---------------------------------------------------------------------------
# Conferência da tag
# ---------------------------------------------------------------------------


def versao_do_pacote(raiz: Path) -> str:
    """
    Lê o ``__version__`` do ``copiafiel/__init__.py`` sem importar o pacote.

    Args:
        raiz (Path): A raiz do repositório.

    Returns:
        str: A versão.

    Raises:
        ErroDePublicacao: O arquivo falta, não é Python ou não atribui um texto ao ``__version__``.
    """
    caminho = raiz / "copiafiel" / "__init__.py"
    try:
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError) as erro:
        raise ErroDePublicacao(f"não deu para ler o copiafiel/__init__.py: {erro}") from erro
    for no in arvore.body:
        if (
            isinstance(no, ast.Assign)
            and any(isinstance(alvo, ast.Name) and alvo.id == "__version__" for alvo in no.targets)
            and isinstance(no.value, ast.Constant)
            and isinstance(no.value.value, str)
        ):
            return no.value.value
    raise ErroDePublicacao("o copiafiel/__init__.py não atribui um texto ao __version__")


def conferir(executar: Executar, raiz: Path, ref: str) -> str:
    """
    Confere que uma ref publica: a tag ``vX.Y.Z``, com a mesma versão no código, num commit da main.

    Args:
        executar (Executar): Roda o ``git``.
        raiz (Path): A raiz do repositório, com o commit da tag no ``HEAD``.
        ref (str): A ref que disparou o workflow, como ``refs/tags/v1.2.3``.

    Returns:
        str: A versão ``X.Y.Z`` da tag.

    Raises:
        ErroDePublicacao: A ref não é uma tag ``vX.Y.Z``, a versão do ``pyproject.toml`` ou do
            ``copiafiel/__init__.py`` é outra, ou o commit não está na ``main``.
    """
    achado = REF_DE_VERSAO.fullmatch(ref)
    if achado is None:
        raise ErroDePublicacao(
            f"a ref {ref!r} não é uma tag de versão vX.Y.Z; só uma tag assim publica"
        )
    versao = achado[1]
    tag = ref.removeprefix("refs/tags/")
    # As duas leituras vêm antes da comparação: a recusa nomeia todos os arquivos divergentes.
    no_codigo = {
        "pyproject.toml": ler_projeto(raiz).get("version"),
        "copiafiel/__init__.py": versao_do_pacote(raiz),
    }
    divergentes = [
        f"o {arquivo} tem {achada!r}" for arquivo, achada in no_codigo.items() if achada != versao
    ]
    if divergentes:
        raise ErroDePublicacao(
            f"a tag {tag} publica a versão {versao}, mas " + " e ".join(divergentes)
        )
    resultado = executar(["git", "-C", str(raiz), "merge-base", "--is-ancestor", "HEAD", MAIN])
    if resultado.codigo == GIT_FORA_DA_BRANCH:
        raise ErroDePublicacao(
            f"o commit da tag {tag} não está na main; só um commit da main é publicado"
        )
    if resultado.codigo != 0:
        raise ErroDePublicacao(
            f"não deu para conferir se o commit da tag {tag} está na main: {_falha(resultado)}"
        )
    return versao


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
# Registro
# ---------------------------------------------------------------------------


def majors(raiz: Path) -> list[str]:
    """
    Lista as majors publicadas: as pastas ``docker/pgNN`` com um ``Dockerfile``.

    Args:
        raiz (Path): A raiz do repositório.

    Returns:
        list[str]: As majors, em ordem numérica.

    Raises:
        ErroDePublicacao: Não há nenhuma.
    """
    achadas = [
        dockerfile.parent.name.removeprefix("pg")
        for dockerfile in (raiz / "docker").glob("pg*/Dockerfile")
    ]
    validas = sorted((m for m in achadas if MAJOR.fullmatch(m)), key=int)
    if not validas:
        raise ErroDePublicacao(f"nenhuma pasta docker/pgNN com Dockerfile em {raiz}")
    return validas


def versao_da_tag(projeto: dict[str, Any]) -> str:
    """
    Lê a versão do projeto e confere que ela cabe numa tag.

    Args:
        projeto (dict[str, Any]): A seção ``[project]`` do ``pyproject.toml``.

    Returns:
        str: A versão, como vai na tag ``X.Y.Z-pgNN``.

    Raises:
        ErroDePublicacao: Falta a versão, ou ela tem um caractere que uma tag não aceita.
    """
    versao = projeto.get("version")
    if not isinstance(versao, str) or not TAG.fullmatch(f"{versao}-pg0"):
        raise ErroDePublicacao(f"a versão {versao!r} do pyproject.toml não cabe numa tag")
    return versao


def _tls(sem_tls: bool, *opcoes: str) -> list[str]:
    """
    Monta as opções que desligam o TLS no ``skopeo``, para o registro local do ensaio.

    Args:
        sem_tls (bool): Se o registro só fala HTTP.
        *opcoes (str): As opções do subcomando, como ``--tls-verify``.

    Returns:
        list[str]: ``<opção>=false`` para cada opção, ou nada com o TLS ligado.
    """
    return [f"{opcao}=false" for opcao in opcoes] if sem_tls else []


def _falha(resultado: Resultado) -> str:
    """
    Resume o erro de um processo para a mensagem do passo.

    Args:
        resultado (Resultado): O processo que falhou.

    Returns:
        str: A última linha do erro padrão, ou o código de saída se ele não escreveu nada.
    """
    linhas = resultado.erro.strip().splitlines()
    return linhas[-1] if linhas else f"código {resultado.codigo}"


def digest_no_registro(executar: Executar, referencia: str, *, sem_tls: bool) -> str | None:
    """
    Lê o digest do manifesto de uma tag no registro.

    Args:
        executar (Executar): Roda o ``skopeo``.
        referencia (str): ``<registro>:<tag>``.
        sem_tls (bool): Se o registro só fala HTTP.

    Returns:
        str | None: O digest, ou ``None`` se a tag não existe.

    Raises:
        ErroDePublicacao: O ``skopeo`` falhou por outro motivo, ou devolveu um digest inválido.
    """
    resultado = executar(
        [
            "skopeo",
            "inspect",
            "--no-tags",
            *_tls(sem_tls, "--tls-verify"),
            "--format",
            "{{.Digest}}",
            f"docker://{referencia}",
        ]
    )
    if resultado.codigo == SKOPEO_AUSENTE:
        return None
    if resultado.codigo != 0:
        raise ErroDePublicacao(f"não deu para ler {referencia} no registro: {_falha(resultado)}")
    digest = resultado.saida.strip()
    if not DIGEST.fullmatch(digest):
        raise ErroDePublicacao(
            f"o registro devolveu um digest inválido para {referencia}: {digest!r}"
        )
    return digest


def _copiar(executar: Executar, origem: str, destino: str, *, sem_tls: bool) -> None:
    """
    Copia uma imagem com o ``skopeo``, sem mudar o digest do manifesto.

    Args:
        executar (Executar): Roda o ``skopeo``.
        origem (str): A imagem de origem, com o transporte (``oci-archive:``, ``docker://``).
        destino (str): ``<registro>:<tag>``.
        sem_tls (bool): Se o registro só fala HTTP.

    Raises:
        ErroDePublicacao: O ``skopeo`` falhou.
    """
    # O `--preserve-digests` faz o skopeo falhar em vez de enviar um manifesto convertido.
    resultado = executar(
        [
            "skopeo",
            "copy",
            "--quiet",
            "--preserve-digests",
            *_tls(sem_tls, "--src-tls-verify", "--dest-tls-verify"),
            origem,
            f"docker://{destino}",
        ]
    )
    if resultado.codigo != 0:
        raise ErroDePublicacao(f"não deu para enviar {destino}: {_falha(resultado)}")


def _conferir(executar: Executar, referencia: str, esperado: str, *, sem_tls: bool) -> None:
    """
    Confere que uma tag do registro aponta o digest esperado, depois de um envio.

    Args:
        executar (Executar): Roda o ``skopeo``.
        referencia (str): ``<registro>:<tag>``.
        esperado (str): O digest que a tag tem de ter.
        sem_tls (bool): Se o registro só fala HTTP.

    Raises:
        ErroDePublicacao: A tag não existe ou aponta outro digest.
    """
    achado = digest_no_registro(executar, referencia, sem_tls=sem_tls)
    if achado != esperado:
        raise ErroDePublicacao(
            f"depois do envio, {referencia} aponta {achado}, e não {esperado}, o digest esperado"
        )


def enviar(
    executar: Executar,
    registro: str,
    versao: str,
    arquivos: dict[str, Path],
    *,
    sem_tls: bool,
) -> dict[str, str]:
    """
    Publica a tag ``X.Y.Z-pgNN`` de cada major, sem nunca mudar uma tag já publicada.

    Args:
        executar (Executar): Roda o ``skopeo``.
        registro (str): O repositório no registro, sem tag.
        versao (str): A versão ``X.Y.Z`` das tags.
        arquivos (dict[str, Path]): O arquivo OCI de cada major.
        sem_tls (bool): Se o registro só fala HTTP.

    Returns:
        dict[str, str]: O digest publicado de cada major.

    Raises:
        ErroDePublicacao: Uma tag já existe com outro digest (nada é enviado), ou um envio
            falhou ou não conferiu.
    """
    locais = {major: digest_do_arquivo(arquivo) for major, arquivo in arquivos.items()}
    tags = {major: f"{registro}:{versao}-pg{major}" for major in arquivos}
    # As quatro leituras vêm antes de qualquer envio: tudo ou nada entre as majors.
    remotos = {
        major: digest_no_registro(executar, tag, sem_tls=sem_tls) for major, tag in tags.items()
    }
    divergentes = [
        f"{tags[major]} aponta {remoto}, e o arquivo tem {locais[major]}"
        for major, remoto in remotos.items()
        if remoto is not None and remoto != locais[major]
    ]
    if divergentes:
        raise ErroDePublicacao(
            f"a versão {versao} já foi publicada com outro conteúdo; nada foi enviado: "
            + "; ".join(divergentes)
        )
    for major, tag in tags.items():
        if remotos[major] is not None:
            print(f"{tag} {locais[major]} já presente, mantida")
            continue
        _copiar(executar, f"oci-archive:{arquivos[major]}", tag, sem_tls=sem_tls)
        _conferir(executar, tag, locais[major], sem_tls=sem_tls)
        print(f"{tag} {locais[major]} enviada")
    return locais


def mover(
    executar: Executar, registro: str, versao: str, majors_: Sequence[str], *, sem_tls: bool
) -> dict[str, str]:
    """
    Aponta cada ``pgNN`` para o digest de ``X.Y.Z-pgNN``, só depois de achar as quatro.

    Args:
        executar (Executar): Roda o ``skopeo``.
        registro (str): O repositório no registro, sem tag.
        versao (str): A versão ``X.Y.Z`` das tags.
        majors_ (Sequence[str]): As majors.
        sem_tls (bool): Se o registro só fala HTTP.

    Returns:
        dict[str, str]: O digest para o qual cada ``pgNN`` aponta.

    Raises:
        ErroDePublicacao: Falta uma tag ``X.Y.Z-pgNN`` (nenhuma ``pgNN`` se move), ou um
            movimento falhou ou não conferiu.
    """
    digests: dict[str, str] = {}
    for major in majors_:
        tag = f"{registro}:{versao}-pg{major}"
        digest = digest_no_registro(executar, tag, sem_tls=sem_tls)
        if digest is None:
            raise ErroDePublicacao(f"{tag} não está no registro; nenhuma tag pgNN foi movida")
        digests[major] = digest
    for major, digest in digests.items():
        tag = f"{registro}:pg{major}"
        _copiar(executar, f"docker://{registro}@{digest}", tag, sem_tls=sem_tls)
        _conferir(executar, tag, digest, sem_tls=sem_tls)
        print(f"{tag} -> {digest}")
    return digests


def _arquivos(artefatos: Path, majors_: Sequence[str]) -> dict[str, Path]:
    """
    Acha o arquivo OCI de cada major na pasta dos artefatos.

    Args:
        artefatos (Path): A pasta com os ``copiafiel-pgNN.tar``.
        majors_ (Sequence[str]): As majors.

    Returns:
        dict[str, Path]: O arquivo de cada major.

    Raises:
        ErroDePublicacao: Falta o arquivo de alguma major.
    """
    arquivos = {major: artefatos / f"copiafiel-pg{major}.tar" for major in majors_}
    faltam = [arquivo.name for arquivo in arquivos.values() if not arquivo.is_file()]
    if faltam:
        raise ErroDePublicacao(f"faltam os arquivos OCI em {artefatos}: {', '.join(faltam)}")
    return arquivos


def _gravar_saida(saida: Path, digests: dict[str, str]) -> None:
    """
    Acrescenta o digest de cada major à saída do passo, uma linha ``pgNN=<digest>`` por major.

    Args:
        saida (Path): O arquivo de saída do passo (o ``GITHUB_OUTPUT``).
        digests (dict[str, str]): O digest de cada major.

    Raises:
        ErroDePublicacao: O arquivo não pôde ser gravado.
    """
    linhas = "".join(f"pg{major}={digest}\n" for major, digest in digests.items())
    try:
        with saida.open("a", encoding="utf-8", newline="\n") as arquivo:
            arquivo.write(linhas)
    except OSError as erro:
        raise ErroDePublicacao(f"não deu para gravar a saída do passo: {erro}") from erro


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------


def _analisador() -> argparse.ArgumentParser:
    """
    Monta o analisador da linha de comando, com um subcomando por passo.

    Returns:
        argparse.ArgumentParser: Com os subcomandos ``conferir``, ``rotulos``, ``digest``,
            ``enviar`` e ``mover``.
    """
    analisador = argparse.ArgumentParser(description="Passos da publicação das imagens.")
    subcomandos = analisador.add_subparsers(dest="subcomando", required=True)

    conferir_ = subcomandos.add_parser("conferir", help="confere se a tag de versão publica")
    conferir_.add_argument("--ref", required=True, help="a ref do evento, como refs/tags/v1.2.3")

    rotulos_ = subcomandos.add_parser("rotulos", help="imprime os rótulos OCI da imagem")
    rotulos_.add_argument("--revisao", required=True, help="o SHA completo do commit construído")
    rotulos_.add_argument("--major", required=True, help="a major do PostgreSQL da imagem")

    digest = subcomandos.add_parser("digest", help="imprime o digest do manifesto do arquivo OCI")
    digest.add_argument("--arquivo", type=Path, required=True, help="o arquivo OCI (.tar)")

    enviar_ = subcomandos.add_parser("enviar", help="publica as tags X.Y.Z-pgNN no registro")
    enviar_.add_argument(
        "--artefatos", type=Path, required=True, help="a pasta com os copiafiel-pgNN.tar"
    )
    enviar_.add_argument(
        "--saida", type=Path, help="o arquivo onde acrescentar pgNN=<digest> (o GITHUB_OUTPUT)"
    )

    mover_ = subcomandos.add_parser("mover", help="aponta as tags pgNN para as X.Y.Z-pgNN")
    for subcomando in (enviar_, mover_):
        subcomando.add_argument(
            "--registro", required=True, help="o repositório no registro, sem tag"
        )
        subcomando.add_argument(
            "--sem-tls", action="store_true", help="fala HTTP com o registro (o local do ensaio)"
        )
    return analisador


def _registro(nome: str) -> str:
    """
    Confere o nome do repositório no registro.

    Args:
        nome (str): O nome recebido na linha de comando.

    Returns:
        str: O mesmo nome.

    Raises:
        ErroDePublicacao: O nome traz tag, digest ou caractere que um registro não aceita.
    """
    if not REGISTRO.fullmatch(nome):
        raise ErroDePublicacao(f"o registro {nome!r} não é <host>/<repositório>, sem tag")
    return nome


def main(
    argv: Sequence[str] | None = None,
    *,
    raiz: Path = RAIZ,
    executar: Executar = executar_processo,
) -> int:
    """
    Roda o script.

    Args:
        argv (Sequence[str] | None): Os argumentos; ``None`` para os da linha de comando.
        raiz (Path): A raiz do repositório, onde estão o ``pyproject.toml``, o pacote e as
            pastas ``docker/pgNN``; os testes passam outra.
        executar (Executar): Roda o ``git`` e o ``skopeo``; os testes passam um falso.

    Returns:
        int: ``0`` com o passo feito, ``1`` com o problema impresso no erro padrão.
    """
    argumentos = _analisador().parse_args(argv)
    try:
        if argumentos.subcomando == "conferir":
            print(conferir(executar, raiz, argumentos.ref))
        elif argumentos.subcomando == "rotulos":
            calculados = rotulos(ler_projeto(raiz), argumentos.revisao, argumentos.major)
            for chave, valor in calculados.items():
                print(f"{chave}={valor}")
        elif argumentos.subcomando == "digest":
            print(digest_do_arquivo(argumentos.arquivo))
        else:
            registro = _registro(argumentos.registro)
            versao = versao_da_tag(ler_projeto(raiz))
            if argumentos.subcomando == "enviar":
                arquivos = _arquivos(argumentos.artefatos, majors(raiz))
                digests = enviar(executar, registro, versao, arquivos, sem_tls=argumentos.sem_tls)
                if argumentos.saida is not None:
                    _gravar_saida(argumentos.saida, digests)
            else:
                mover(executar, registro, versao, majors(raiz), sem_tls=argumentos.sem_tls)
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
