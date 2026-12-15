"""
A prova de restauração: o Postgres temporário, o ``pg_restore`` e a comparação das contagens.

O Postgres temporário (ADR-5) nasce no diretório da execução, com a codificação e o locale da
origem, sem porta TCP e com o socket nesse diretório, que só o próprio usuário abre; a
durabilidade fica desligada, porque o dado é descartado no fim. O ``pg_restore`` lê o dump pela
entrada padrão e para no primeiro erro. A prova passa só com a restauração sem erro e a contagem
de cada tabela igual à da origem, contada no snapshot do dump.
"""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass

from copiafiel import origem
from copiafiel.configuracao import BANCO_DA_PROVA, USUARIO_TEMPORARIO, Configuracao
from copiafiel.processos import (
    LINHAS_GUARDADAS,
    Executor,
    FalhaNaEtapa,
    Processo,
    descrever_falha,
    rodar,
)
from copiafiel.registro import numero

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A etapa que as falhas daqui nomeiam no log.
ETAPA = "prova"

# Os executáveis, achados pelo ``PATH`` do ambiente de cada processo.
INITDB = "initdb"
PG_CTL = "pg_ctl"
PG_RESTORE = "pg_restore"

# Onde ficam, dentro do diretório da execução, os dados e o log do Postgres temporário.
_DADOS = "dados"
_LOG = "postgres.log"

# O arquivo que o servidor cria ao subir e apaga ao parar.
_PID = "postmaster.pid"


# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Temporario:
    """
    Onde o Postgres temporário vive e o ambiente dos processos que falam com ele.

    Attributes:
        diretorio (str): o diretório da execução, onde fica o socket.
        dados (str): o diretório de dados do ``initdb``.
        log (str): o log do servidor, que o ``pg_ctl`` grava.
        ambiente (dict[str, str]): o ambiente dos processos, sem nenhum segredo.
    """

    diretorio: str
    dados: str
    log: str
    ambiente: dict[str, str]


# ---------------------------------------------------------------------------
# Postgres temporário
# ---------------------------------------------------------------------------


def preparar(configuracao: Configuracao, diretorio: str) -> Temporario:
    """
    Decide os caminhos e o ambiente do Postgres temporário, sem criar nada.

    Args:
        configuracao (Configuracao): a configuração, para o ambiente sem segredos.
        diretorio (str): o diretório da execução.

    Returns:
        Temporario: os caminhos e o ambiente.
    """
    return Temporario(
        diretorio=diretorio,
        dados=os.path.join(diretorio, _DADOS),
        log=os.path.join(diretorio, _LOG),
        ambiente=configuracao.ambiente_temporario(diretorio),
    )


def iniciar(executor: Executor, temporario: Temporario, locale: origem.Locale) -> None:
    """
    Cria o Postgres temporário com o locale da origem, sobe o servidor e cria o banco da prova.

    Args:
        executor (Executor): quem abre os processos.
        temporario (Temporario): os caminhos e o ambiente.
        locale (origem.Locale): a codificação e o locale do banco de origem.

    Raises:
        FalhaNaEtapa: o ``initdb`` (um locale que a imagem não tem, por exemplo), o ``pg_ctl`` ou
            o ``psql`` falhou.
    """
    rodar(
        executor,
        [
            INITDB,
            f"--pgdata={temporario.dados}",
            f"--username={USUARIO_TEMPORARIO}",
            "--auth=trust",
            f"--encoding={locale.codificacao}",
            f"--lc-collate={locale.collate}",
            f"--lc-ctype={locale.ctype}",
            "--no-sync",
            "--no-instructions",
        ],
        temporario.ambiente,
        etapa=ETAPA,
    )
    _configurar(temporario)
    try:
        rodar(
            executor,
            [PG_CTL, "start", f"--pgdata={temporario.dados}", f"--log={temporario.log}", "--wait"],
            temporario.ambiente,
            etapa=ETAPA,
        )
    except FalhaNaEtapa as falha:
        # O ``pg_ctl`` só diz que o servidor não subiu; o motivo está no log do servidor.
        raise FalhaNaEtapa(ETAPA, "\n".join([falha.mensagem, *_fim_do_log(temporario)])) from None
    rodar(
        executor,
        [
            *origem.PSQL_DE_UM_VALOR,
            "--dbname=postgres",
            f"--command=CREATE DATABASE {BANCO_DA_PROVA} TEMPLATE template0",
        ],
        temporario.ambiente,
        etapa=ETAPA,
    )


def esta_rodando(temporario: Temporario) -> bool:
    """
    Diz se o servidor temporário pode estar no ar, pelo arquivo que ele cria ao subir.

    Args:
        temporario (Temporario): os caminhos.

    Returns:
        bool: ``True`` enquanto o ``postmaster.pid`` existe.
    """
    return os.path.exists(os.path.join(temporario.dados, _PID))


def parar(executor: Executor, temporario: Temporario) -> None:
    """
    Para o servidor temporário na hora, sem gravar nada: o diretório vai ser apagado.

    Args:
        executor (Executor): quem abre o processo.
        temporario (Temporario): os caminhos e o ambiente.

    Raises:
        FalhaNaEtapa: o ``pg_ctl`` falhou.
    """
    rodar(
        executor,
        [PG_CTL, "stop", f"--pgdata={temporario.dados}", "--mode=immediate", "--wait"],
        temporario.ambiente,
        etapa=ETAPA,
    )


def _configurar(temporario: Temporario) -> None:
    """
    Acrescenta ao ``postgresql.conf`` o socket, a ausência de porta TCP e a durabilidade desligada.

    A configuração vai para o arquivo, e não para o ``pg_ctl -o``, porque o ``pg_ctl`` passa essa
    opção por um shell, e o caminho do diretório não pode passar por interpretação de shell.

    Args:
        temporario (Temporario): os caminhos.
    """
    socket = temporario.diretorio.replace("'", "''")
    linhas = [
        "",
        "# Acrescentado pelo copiafiel: só socket, sem durabilidade.",
        "listen_addresses = ''",
        f"unix_socket_directories = '{socket}'",
        "fsync = off",
        "full_page_writes = off",
        "synchronous_commit = off",
    ]
    caminho = os.path.join(temporario.dados, "postgresql.conf")
    with open(caminho, "a", encoding="utf-8", newline="\n") as arquivo:
        arquivo.write("\n".join(linhas) + "\n")


def _fim_do_log(temporario: Temporario) -> list[str]:
    """
    As últimas linhas do log do servidor temporário.

    Args:
        temporario (Temporario): os caminhos.

    Returns:
        list[str]: até ``LINHAS_GUARDADAS`` linhas; nenhuma se o log não existe.
    """
    try:
        with open(temporario.log, encoding="utf-8", errors="replace") as arquivo:
            return [linha.rstrip("\n") for linha in deque(arquivo, maxlen=LINHAS_GUARDADAS)]
    except OSError:
        return []


# ---------------------------------------------------------------------------
# Restauração e contagem
# ---------------------------------------------------------------------------


def abrir_restauracao(executor: Executor, temporario: Temporario) -> Processo:
    """
    Abre o ``pg_restore`` no banco da prova, lendo o dump da entrada padrão.

    Sem ``--no-owner`` e ``--no-privileges``, a restauração pararia nos papéis da origem, que o
    temporário não tem.

    Args:
        executor (Executor): quem abre o processo.
        temporario (Temporario): o ambiente.

    Returns:
        Processo: o ``pg_restore`` rodando, com a entrada em pipe.
    """
    return executor.abrir(
        [
            PG_RESTORE,
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            f"--dbname={BANCO_DA_PROVA}",
        ],
        temporario.ambiente,
        entrada=True,
    )


def conferir_restauracao(processo: Processo, codigo: int, recebeu_tudo: bool) -> None:
    """
    Confere que o ``pg_restore`` terminou sem erro e com o dump inteiro.

    Args:
        processo (Processo): o ``pg_restore``, já terminado.
        codigo (int): o código com que ele saiu.
        recebeu_tudo (bool): se a cópia escreveu o dump inteiro na entrada dele.

    Raises:
        FalhaNaEtapa: ele saiu com erro, ou parou antes do fim do dump.
    """
    if codigo != 0:
        raise FalhaNaEtapa(ETAPA, descrever_falha(processo, codigo))
    if not recebeu_tudo:
        raise FalhaNaEtapa(ETAPA, "o pg_restore parou antes de receber o dump inteiro")


def contar(executor: Executor, temporario: Temporario) -> origem.Contagem:
    """
    Conta as linhas de cada tabela do banco da prova, com a mesma consulta da origem.

    Args:
        executor (Executor): quem abre o processo.
        temporario (Temporario): o ambiente.

    Returns:
        origem.Contagem: as linhas de cada tabela restaurada.

    Raises:
        FalhaNaEtapa: o ``psql`` falhou, ou a resposta não tem a forma esperada.
    """
    saida = rodar(
        executor,
        [*origem.PSQL_DE_UM_VALOR, "--quiet"],
        temporario.ambiente,
        etapa=ETAPA,
        entrada=(origem.CODIFICACAO_DO_CLIENTE + origem.CONTAR_TABELAS).encode(),
    )
    linhas = saida.decode("utf-8", errors="replace").splitlines()
    return origem.ler_contagem([linha for linha in linhas if linha], ETAPA)


def comparar(da_origem: origem.Contagem, restaurada: origem.Contagem) -> None:
    """
    Compara as linhas de cada tabela dos dois lados.

    Args:
        da_origem (origem.Contagem): a contagem da origem, no snapshot do dump.
        restaurada (origem.Contagem): a contagem do banco da prova.

    Raises:
        FalhaNaEtapa: alguma tabela tem contagem diferente ou existe só de um lado; a mensagem
            lista cada uma com as duas contagens.
    """
    divergentes = [
        f"{nome}: origem {_contagem(da_origem, nome)}, restaurado {_contagem(restaurada, nome)}"
        for nome in sorted(da_origem.tabelas.keys() | restaurada.tabelas.keys())
        if da_origem.tabelas.get(nome) != restaurada.tabelas.get(nome)
    ]
    if divergentes:
        raise FalhaNaEtapa(
            ETAPA, "\n".join(["a contagem do banco restaurado difere da origem", *divergentes])
        )


def _contagem(contagem: origem.Contagem, nome: str) -> str:
    """
    As linhas de uma tabela, para a mensagem da divergência.

    Args:
        contagem (origem.Contagem): um dos lados.
        nome (str): a tabela.

    Returns:
        str: o número, ou ``ausente`` quando a tabela não existe desse lado.
    """
    linhas = contagem.tabelas.get(nome)
    return "ausente" if linhas is None else numero(linhas)
