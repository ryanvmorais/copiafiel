"""
O banco de origem: a major do servidor, a sessão do snapshot, o ``pg_dump`` e a contagem.

O ``pg_dump`` da imagem só faz backup de um servidor da mesma major (ADR-4): um servidor mais
antigo ele leria, mas o dump restaurado na prova da imagem mais nova não provaria a restauração no
servidor real. A conferência roda antes do dump e nomeia a imagem certa.

A sessão do snapshot (ADR-7) é um ``psql`` com a entrada e a saída em pipe, que abre uma transação
``REPEATABLE READ``, exporta o snapshot para o ``pg_dump --snapshot`` e fica aberta durante o dump.
Depois dele, a mesma transação conta as linhas de cada tabela: uma escrita feita durante o backup
não entra no dump nem na contagem, e não produz uma divergência falsa.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from copiafiel.configuracao import Configuracao
from copiafiel.processos import (
    Executor,
    FalhaNaEtapa,
    Processo,
    descrever_falha,
    pipe_fechado,
    rodar,
)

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
PSQL_DE_UM_VALOR = (
    PSQL,
    "--no-psqlrc",
    "--no-password",
    "--set=ON_ERROR_STOP=1",
    "--no-align",
    "--tuples-only",
)

# ``pg_dump (PostgreSQL) 17.6 (Debian 17.6-1.pgdg13+1)``: a major é o número depois do nome.
_VERSAO_DO_PG_DUMP = re.compile(r"\(PostgreSQL\) (\d+)")

# O nome de uma extensão, como o do pacote: letras, dígitos, ``_`` e ``-`` (``uuid-ossp``). O nome
# vai para um comando do superusuário do temporário, e o que fugir disso faz a sessão falhar.
_NOME_DE_EXTENSAO = re.compile(r"[A-Za-z0-9_-]{1,63}")

# A linha que o ``\echo`` escreve depois de cada lote de comandos da sessão: a leitura vai até
# ela. Nenhuma resposta a confunde, porque toda resposta da sessão é um identificador de snapshot
# ou um array JSON.
MARCADOR = "--copiafiel-fim--"

# Os nomes nas respostas chegam em UTF-8, qualquer que seja a codificação do banco.
CODIFICACAO_DO_CLIENTE = "SET client_encoding TO 'UTF8';\n"

# Gera um ``SELECT count(*)`` por tabela comum e o ``\gexec`` roda cada um; cada resposta é uma
# linha ``["schema", "tabela", N]``. Ficam de fora os catálogos e as tabelas temporárias, que o
# ``pg_dump`` não leva (as de outra sessão nem podem ser lidas). Serve à origem e ao temporário.
# O ``search_path`` só com o catálogo, e as funções qualificadas: uma função do banco com o mesmo
# nome (no temporário, vinda do dump) não entra na consulta nem na contagem que ela gera.
CONTAR_TABELAS = (
    "SET search_path = pg_catalog, pg_temp;\n"
    "SELECT pg_catalog.format("
    "'SELECT pg_catalog.json_build_array(%L, %L, pg_catalog.count(*)) FROM %I.%I', "
    "n.nspname, c.relname, n.nspname, c.relname) "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE c.relkind = 'r' AND c.relpersistence <> 't' "
    "AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
    "ORDER BY n.nspname, c.relname \\gexec\n"
)

# O começo da sessão: a transação do snapshot, o identificador dele, a codificação e o locale do
# banco, que o Postgres temporário copia, e as extensões do schema ``public``, que o superusuário
# do temporário cria antes da restauração (o ``plpgsql`` já vem em todo banco).
_ABRIR_SNAPSHOT = (
    CODIFICACAO_DO_CLIENTE + "BEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;\n"
    "SELECT pg_export_snapshot();\n"
    "SELECT json_build_array(pg_encoding_to_char(encoding), datcollate, datctype) "
    "FROM pg_database WHERE datname = current_database();\n"
    "SELECT coalesce(json_agg(e.extname ORDER BY e.extname), '[]') "
    "FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
    "WHERE n.nspname = 'public' AND e.extname <> 'plpgsql';\n"
)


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


@dataclass(frozen=True)
class Locale:
    """
    A codificação e o locale do banco de origem, que o Postgres temporário repete.

    Attributes:
        codificacao (str): a codificação, como ``UTF8``.
        collate (str): o ``LC_COLLATE``, como ``en_US.utf8``.
        ctype (str): o ``LC_CTYPE``.
    """

    codificacao: str
    collate: str
    ctype: str


@dataclass(frozen=True)
class Contagem:
    """
    As linhas de cada tabela de um lado da prova.

    Attributes:
        tabelas (dict[str, int]): as linhas, pelo nome qualificado ``schema.tabela``.
    """

    tabelas: dict[str, int]

    @property
    def linhas(self) -> int:
        """
        O total de linhas de todas as tabelas.

        Returns:
            int: a soma.
        """
        return sum(self.tabelas.values())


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
        [*PSQL_DE_UM_VALOR, "--command=SHOW server_version_num"],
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
            f"pg{major_da_imagem}; use a imagem ghcr.io/ryanvmorais/copiafiel:"
            f"pg{major_do_servidor}, da major do servidor",
        )
    return Versoes(servidor=f"{major_do_servidor}.{minor}", major=major_da_imagem)


# ---------------------------------------------------------------------------
# Sessão do snapshot
# ---------------------------------------------------------------------------


class SessaoDoSnapshot:
    """
    O ``psql`` que mantém aberta a transação do snapshot do dump.

    Attributes:
        snapshot (str): o identificador que o ``pg_dump --snapshot`` usa.
        locale (Locale): a codificação e o locale do banco.
        extensoes (tuple[str, ...]): as extensões do schema ``public``, sem o ``plpgsql``.
    """

    def __init__(self, processo: Processo) -> None:
        """
        Abre a transação, exporta o snapshot e lê o locale e as extensões do banco.

        Args:
            processo (Processo): o ``psql`` com a entrada e a saída em pipe.

        Raises:
            FalhaNaEtapa: o ``psql`` saiu, ou a resposta não tem a forma esperada.
        """
        self._processo = processo
        respostas = self._trocar(_ABRIR_SNAPSHOT)
        try:
            snapshot, locale, extensoes = respostas
            codificacao, collate, ctype = json.loads(locale)
            nomes = json.loads(extensoes)
            if not isinstance(nomes, list) or not all(
                isinstance(nome, str) and _NOME_DE_EXTENSAO.fullmatch(nome) for nome in nomes
            ):
                raise TypeError(extensoes)
        except (ValueError, TypeError):
            raise FalhaNaEtapa(ETAPA, "a sessão do snapshot respondeu fora do esperado") from None
        self.snapshot: str = snapshot
        self.locale = Locale(codificacao=codificacao, collate=collate, ctype=ctype)
        self.extensoes: tuple[str, ...] = tuple(nomes)

    def contar(self) -> Contagem:
        """
        Conta as linhas de cada tabela, no snapshot do dump.

        Returns:
            Contagem: as linhas de cada tabela da origem.

        Raises:
            FalhaNaEtapa: o ``psql`` saiu, ou a resposta não tem a forma esperada.
        """
        return ler_contagem(self._trocar(CONTAR_TABELAS), ETAPA)

    def fechar(self) -> None:
        """Fecha a entrada: o ``psql`` sai, e a transação, só de leitura, termina com ela."""
        self._processo.esperar()

    def _trocar(self, comandos: str) -> list[str]:
        """
        Envia os comandos e lê as respostas até o marcador.

        Args:
            comandos (str): os comandos, cada um terminado em quebra de linha.

        Returns:
            list[str]: as linhas da resposta, sem as vazias.

        Raises:
            FalhaNaEtapa: o ``psql`` saiu antes do marcador (um erro, com o ``ON_ERROR_STOP``).
        """
        entrada, saida = self._processo.entrada, self._processo.saida
        if entrada is None or saida is None:  # pragma: no cover - aberta em pipe por abrir_sessao
            raise FalhaNaEtapa(ETAPA, "os pipes da sessão do snapshot não abriram")
        try:
            entrada.write(f"{comandos}\\echo {MARCADOR}\n".encode())
            entrada.flush()
        except OSError as erro:
            # O ``psql`` já saiu: a leitura abaixo acha o fim da saída e o código diz por quê.
            if not pipe_fechado(erro):
                raise
        respostas: list[str] = []
        while linha := saida.readline():
            texto = linha.decode("utf-8", errors="replace").rstrip("\r\n")
            if texto == MARCADOR:
                return respostas
            if texto:
                respostas.append(texto)
        codigo = self._processo.esperar()
        raise FalhaNaEtapa(ETAPA, descrever_falha(self._processo, codigo))


def abrir_sessao(executor: Executor, configuracao: Configuracao) -> SessaoDoSnapshot:
    """
    Abre a sessão do snapshot na origem.

    Args:
        executor (Executor): quem abre o processo.
        configuracao (Configuracao): a conexão com a origem.

    Returns:
        SessaoDoSnapshot: a sessão, com o snapshot exportado.

    Raises:
        FalhaNaEtapa: o ``psql`` saiu, ou a resposta não tem a forma esperada.
    """
    processo = executor.abrir(
        [*PSQL_DE_UM_VALOR, "--quiet"],
        configuracao.ambiente_origem(),
        entrada=True,
        saida=True,
    )
    return SessaoDoSnapshot(processo)


def ler_contagem(linhas: list[str], etapa: str) -> Contagem:
    """
    Lê as linhas ``["schema", "tabela", N]`` que o ``CONTAR_TABELAS`` produz.

    Args:
        linhas (list[str]): as linhas, sem as vazias.
        etapa (str): a etapa que a falha nomeia.

    Returns:
        Contagem: as linhas de cada tabela.

    Raises:
        FalhaNaEtapa: uma linha não tem a forma esperada.
    """
    tabelas: dict[str, int] = {}
    for linha in linhas:
        try:
            schema, tabela, linhas_da_tabela = json.loads(linha)
            tabelas[f"{schema}.{tabela}"] = int(linhas_da_tabela)
        except (ValueError, TypeError):
            raise FalhaNaEtapa(etapa, "a contagem das tabelas respondeu fora do esperado") from None
    return Contagem(tabelas)


# ---------------------------------------------------------------------------
# Dump
# ---------------------------------------------------------------------------


def abrir_dump(executor: Executor, configuracao: Configuracao, snapshot: str) -> Processo:
    """
    Abre o ``pg_dump`` do banco da URL, no snapshot da sessão, com a saída em pipe.

    O formato é o custom; o ``pg_dump`` não leva os papéis nem as permissões globais do servidor
    (isso é do ``pg_dumpall``), e o banco vem do ``PGDATABASE`` do ambiente, nunca da linha de
    comando.

    Args:
        executor (Executor): quem abre o processo.
        configuracao (Configuracao): a conexão com a origem.
        snapshot (str): o snapshot exportado pela sessão, ainda aberta.

    Returns:
        Processo: o ``pg_dump`` rodando; a saída padrão é o dump.
    """
    return executor.abrir(
        [PG_DUMP, "--format=custom", "--no-password", f"--snapshot={snapshot}"],
        configuracao.ambiente_origem(),
        saida=True,
    )
