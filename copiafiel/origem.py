"""
O banco de origem: a major do servidor e o ``pg_dump``.

O ``pg_dump`` da imagem só faz backup de um servidor da mesma major (ADR-4): um servidor mais
antigo ele leria, mas o dump restaurado na prova da imagem mais nova não provaria a restauração no
servidor real. A conferência roda antes do dump e nomeia a imagem certa.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from copiafiel.configuracao import Configuracao
from copiafiel.processos import Executor, FalhaNaEtapa, Processo, rodar

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A etapa que as falhas daqui nomeiam no log.
ETAPA = "origem"

# Os executáveis, achados pelo ``PATH`` do ambiente de cada processo.
PSQL = "psql"
PG_DUMP = "pg_dump"

# O ``psql`` sem o ``.psqlrc`` de quem roda, sem pedir senha, parando no primeiro erro e com a
# saída sem cabeçalho nem alinhamento: só o valor.
_PSQL_DE_UM_VALOR = (
    PSQL,
    "--no-psqlrc",
    "--no-password",
    "--set=ON_ERROR_STOP=1",
    "--no-align",
    "--tuples-only",
)

# ``pg_dump (PostgreSQL) 17.6 (Debian 17.6-1.pgdg13+1)``: a major é o número depois do nome.
_VERSAO_DO_PG_DUMP = re.compile(r"\(PostgreSQL\) (\d+)")


# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Versoes:
    """
    A versão do servidor e a major do ``pg_dump`` da imagem, já conferidas.

    Attributes:
        servidor (str): a versão do servidor, como ``17.6``.
        major (int): a major comum ao servidor e à imagem.
    """

    servidor: str
    major: int


# ---------------------------------------------------------------------------
# Major
# ---------------------------------------------------------------------------


def conferir_major(executor: Executor, configuracao: Configuracao) -> Versoes:
    """
    Confere que o servidor e o ``pg_dump`` da imagem são da mesma major.

    Args:
        executor (Executor): quem abre os processos.
        configuracao (Configuracao): a conexão com a origem.

    Returns:
        Versoes: a versão do servidor e a major comum.

    Raises:
        FalhaNaEtapa: o ``psql`` ou o ``pg_dump`` falhou, a resposta de um deles não traz a
            versão, ou as majors diferem.
    """
    resposta = rodar(
        executor,
        [*_PSQL_DE_UM_VALOR, "--command=SHOW server_version_num"],
        configuracao.ambiente_origem(),
        etapa=ETAPA,
    )
    numero = resposta.decode("utf-8", errors="replace").strip()
    if not numero.isdecimal():
        raise FalhaNaEtapa(ETAPA, "o servidor não respondeu a versão (server_version_num)")
    # Da 10 em diante, ``server_version_num`` é a major vezes 10.000 mais a minor: 170006 é 17.6.
    major_do_servidor, minor = divmod(int(numero), 10_000)

    texto = rodar(executor, [PG_DUMP, "--version"], configuracao.ambiente_base, etapa=ETAPA).decode(
        "utf-8", errors="replace"
    )
    casado = _VERSAO_DO_PG_DUMP.search(texto)
    if casado is None:
        raise FalhaNaEtapa(ETAPA, "o pg_dump --version não trouxe a versão do PostgreSQL")
    major_da_imagem = int(casado.group(1))

    if major_do_servidor != major_da_imagem:
        raise FalhaNaEtapa(
            ETAPA,
            f"o servidor é do PostgreSQL {major_do_servidor} e esta imagem é a "
            f"pg{major_da_imagem}; use a imagem copiafiel:pg{major_do_servidor}, da major do "
            "servidor",
        )
    return Versoes(servidor=f"{major_do_servidor}.{minor}", major=major_da_imagem)


# ---------------------------------------------------------------------------
# Dump
# ---------------------------------------------------------------------------


def abrir_dump(executor: Executor, configuracao: Configuracao) -> Processo:
    """
    Abre o ``pg_dump`` do banco da URL, no formato custom, com a saída em pipe.

    O ``pg_dump`` não leva os papéis nem as permissões globais do servidor (isso é do
    ``pg_dumpall``), e o banco vem do ``PGDATABASE`` do ambiente, nunca da linha de comando.

    Args:
        executor (Executor): quem abre o processo.
        configuracao (Configuracao): a conexão com a origem.

    Returns:
        Processo: o ``pg_dump`` rodando; a saída padrão é o dump.
    """
    return executor.abrir(
        [PG_DUMP, "--format=custom", "--no-password"],
        configuracao.ambiente_origem(),
        saida=True,
    )
