"""
A orquestração do backup e a limpeza.

A ordem é fixa: as chaves do age, a major do servidor, a sessão do snapshot, o Postgres
temporário, o dump ligado ao ``age`` e ao ``pg_restore``, a comparação das contagens e o envio do
arquivo cifrado. O dump nunca toca o disco em claro: o Python lê a saída do ``pg_dump`` em blocos e
escreve cada um nos dois processos (ADR-6). A prova que falha não impede o envio: o arquivo sobe
mesmo assim, e a execução termina com o código 3. Qualquer que seja o desfecho, inclusive o sinal
de término do agendador, o ``finally`` encerra os processos vivos, para o Postgres temporário e
apaga o diretório da execução.
"""

from __future__ import annotations

import os
import shutil
import signal
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from types import FrameType
from typing import Any

from copiafiel import envio, origem, processos, prova
from copiafiel.configuracao import Configuracao
from copiafiel.processos import (
    Executor,
    FalhaNaEtapa,
    Processo,
    descrever_falha,
    pipe_fechado,
    rodar,
)
from copiafiel.registro import Registro, numero

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# As etapas que o log nomeia, além da ``origem``, da ``prova`` e do ``envio`` dos módulos deles.
ETAPA_VERSAO = "versão"
ETAPA_CONFIGURACAO = "configuração"
ETAPA_DUMP = "dump"
ETAPA_CIFRA = "cifra"
ETAPA_LIMPEZA = "limpeza"
ETAPA_RESUMO = "resumo"

# O executável, achado pelo ``PATH`` do ambiente do processo.
AGE = "age"

# O tamanho de cada bloco do dump copiado para o ``age`` e para o ``pg_restore``.
TAMANHO_DO_BLOCO = 1024 * 1024

# O nome do arquivo cifrado dentro do diretório da execução.
_ARQUIVO_CIFRADO = "dump.age"

# O que o ``signal.signal`` aceita e devolve como tratador.
type Tratador = Callable[[int, FrameType | None], Any] | int | signal.Handlers | None

# Os sinais que levam ao ``finally``: o de término do agendador (``docker stop``) e o Ctrl+C.
SINAIS = (signal.SIGTERM, signal.SIGINT)


# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Resultado:
    """
    O desfecho da execução, que a linha de comando traduz no código de saída.

    Attributes:
        etapa_da_falha (str | None): a etapa que falhou, ou ``None`` no sucesso; ``prova``
            quando só a prova falhou e o arquivo foi enviado.
        enviado (bool): se o arquivo cifrado chegou ao bucket.
        objeto (str | None): o nome do objeto enviado.
        bytes_do_dump (int): o tamanho do dump, contado na cópia.
        bytes_cifrados (int): o tamanho do arquivo cifrado.
        prova_passou (bool): se a restauração terminou sem erro e com as contagens iguais.
        tabelas (int): as tabelas comparadas na prova.
        linhas (int): o total de linhas da origem, no snapshot do dump.
    """

    etapa_da_falha: str | None
    enviado: bool
    objeto: str | None = None
    bytes_do_dump: int = 0
    bytes_cifrados: int = 0
    prova_passou: bool = False
    tabelas: int = 0
    linhas: int = 0


class Interrompido(Exception):
    """
    O programa recebeu o sinal de término ou de interrupção.

    Attributes:
        sinal (str): o nome do sinal, como ``SIGTERM``.
    """

    def __init__(self, sinal: str) -> None:
        """
        Guarda o nome do sinal.

        Args:
            sinal (str): o nome do sinal.
        """
        super().__init__(sinal)
        self.sinal = sinal


@dataclass(frozen=True)
class _Copia:
    """
    O que a cópia do dump deixou para a prova.

    Attributes:
        bytes_do_dump (int): os bytes que passaram para o ``age``.
        restauracao (Processo | None): o ``pg_restore``, se a prova chegou a abri-lo.
        codigo_da_restauracao (int): o código com que ele saiu.
        restauracao_inteira (bool): se ele recebeu o dump inteiro.
    """

    bytes_do_dump: int
    restauracao: Processo | None
    codigo_da_restauracao: int
    restauracao_inteira: bool


class _Andamento:
    """O que a execução já fez, para a falha nomear a etapa e a limpeza achar o que apagar."""

    def __init__(self) -> None:
        """Começa na validação das chaves, sem diretório nem Postgres temporário."""
        self.etapa = ETAPA_CONFIGURACAO
        self.diretorio: str | None = None
        self.temporario: prova.Temporario | None = None
        self.interrompido = False
        self.limpando = False


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------


def executar(configuracao: Configuracao, registro: Registro) -> Resultado:
    """
    Roda o backup e limpa o que a execução criou, qualquer que seja o desfecho.

    Args:
        configuracao (Configuracao): a configuração validada.
        registro (Registro): o log, com a máscara dos segredos da configuração.

    Returns:
        Resultado: o desfecho; a falha já foi escrita no log.
    """
    executor = processos.ExecutorDoSistema()
    andamento = _Andamento()
    inicio = time.monotonic()
    anteriores = _instalar_tratadores(andamento)
    try:
        try:
            resultado = _etapas(executor, configuracao, registro, andamento)
        except FalhaNaEtapa as falha:
            registro.falha(falha.etapa, falha.mensagem)
            resultado = Resultado(etapa_da_falha=falha.etapa, enviado=False)
        except Interrompido as interrupcao:
            registro.falha(andamento.etapa, f"interrompido pelo sinal {interrupcao.sinal}")
            resultado = Resultado(etapa_da_falha=andamento.etapa, enviado=False)
        except OSError as erro:
            # Uma ferramenta que não está no ``PATH``, o disco cheio, a permissão negada.
            registro.falha(andamento.etapa, str(erro))
            resultado = Resultado(etapa_da_falha=andamento.etapa, enviado=False)
        finally:
            andamento.limpando = True
            _limpar(executor, andamento, registro)
    finally:
        for sinal, anterior in anteriores.items():
            signal.signal(sinal, anterior)

    if resultado.etapa_da_falha is None:
        registro.info(ETAPA_RESUMO, f"backup concluído em {_segundos(inicio)} s")
    elif resultado.enviado:
        registro.falha(
            ETAPA_RESUMO, "a prova de restauração falhou; o arquivo cifrado foi enviado ao bucket"
        )
    elif andamento.interrompido and resultado.etapa_da_falha == envio.ETAPA:
        registro.falha(
            ETAPA_RESUMO,
            "o backup foi interrompido durante o envio; o arquivo pode ter chegado ao bucket",
        )
    else:
        resumir_falha(registro, resultado.etapa_da_falha)
    return resultado


def resumir_falha(registro: Registro, etapa: str) -> None:
    """
    Escreve a última linha de uma execução que falhou antes do envio.

    Args:
        registro (Registro): o log.
        etapa (str): a etapa que falhou.
    """
    registro.falha(ETAPA_RESUMO, f"o backup falhou na etapa {etapa}; nada foi enviado ao bucket")


def _etapas(
    executor: Executor, configuracao: Configuracao, registro: Registro, andamento: _Andamento
) -> Resultado:
    """
    Roda as etapas na ordem, levantando a falha da primeira que impede o envio.

    A falha da prova não interrompe: ela vai para o log, e o arquivo cifrado segue para o envio.

    Args:
        executor (Executor): quem abre os processos.
        configuracao (Configuracao): a configuração validada.
        registro (Registro): o log.
        andamento (_Andamento): onde a etapa atual, o diretório e o temporário ficam anotados.

    Returns:
        Resultado: o envio feito, com a prova que passou ou falhou.
    """
    momento = datetime.now(UTC)
    validar_chaves(executor, configuracao)

    andamento.etapa = origem.ETAPA
    versoes = origem.conferir_major(executor, configuracao)
    registro.info(
        origem.ETAPA,
        f"servidor {versoes.servidor}, imagem pg{versoes.major}, "
        f"banco {configuracao.conexao.banco}",
    )
    sessao = origem.abrir_sessao(executor, configuracao)

    andamento.etapa = ETAPA_DUMP
    # O ``mkdtemp`` cria o diretório com permissão 0700: só o próprio usuário entra nele, e é
    # nele que fica o socket do Postgres temporário.
    andamento.diretorio = tempfile.mkdtemp(prefix="copiafiel-")
    temporario = prova.preparar(configuracao, andamento.diretorio)
    andamento.temporario = temporario
    restauracao = _iniciar_prova(executor, registro, temporario, sessao)

    arquivo = os.path.join(andamento.diretorio, _ARQUIVO_CIFRADO)
    inicio_do_dump = time.monotonic()
    copia = _dump_cifrado(executor, configuracao, arquivo, sessao.snapshot, restauracao)
    registro.info(
        ETAPA_DUMP, f"{numero(copia.bytes_do_dump)} bytes em {_segundos(inicio_do_dump)} s"
    )

    andamento.etapa = prova.ETAPA
    contagem = _provar(executor, registro, sessao, temporario, copia)
    sessao.fechar()

    andamento.etapa = envio.ETAPA
    bytes_cifrados = os.path.getsize(arquivo)
    objeto = envio.nome_do_objeto(
        configuracao.armazenamento.prefixo, configuracao.conexao.banco, versoes.major, momento
    )
    envio.enviar(executor, configuracao, arquivo, objeto)
    registro.info(envio.ETAPA, f"{objeto}, {numero(bytes_cifrados)} bytes")
    return Resultado(
        etapa_da_falha=None if contagem is not None else prova.ETAPA,
        enviado=True,
        objeto=objeto,
        bytes_do_dump=copia.bytes_do_dump,
        bytes_cifrados=bytes_cifrados,
        prova_passou=contagem is not None,
        tabelas=len(contagem.tabelas) if contagem is not None else 0,
        linhas=contagem.linhas if contagem is not None else 0,
    )


# ---------------------------------------------------------------------------
# Chaves
# ---------------------------------------------------------------------------


def validar_chaves(executor: Executor, configuracao: Configuracao) -> None:
    """
    Cifra uma entrada vazia com cada chave de ``AGE_RECIPIENTS``, antes de conectar ao banco.

    O formato das chaves é do ``age`` (ADR-13): validar com ele aceita qualquer destinatário que a
    versão da imagem aceite. Uma chave por vez, para a falha dizer a posição da inválida.

    Args:
        executor (Executor): quem abre os processos.
        configuracao (Configuracao): as chaves públicas.

    Raises:
        FalhaNaEtapa: o ``age`` recusou uma das chaves.
    """
    for posicao, chave in enumerate(configuracao.destinatarios, start=1):
        try:
            rodar(
                executor,
                [AGE, "--encrypt", "--recipient", chave],
                configuracao.ambiente_age(),
                etapa=ETAPA_CONFIGURACAO,
                entrada=b"",
            )
        except FalhaNaEtapa as falha:
            raise FalhaNaEtapa(
                ETAPA_CONFIGURACAO,
                f"a chave {posicao} de AGE_RECIPIENTS não é uma chave pública válida do age\n"
                f"{falha.mensagem}",
            ) from None


# ---------------------------------------------------------------------------
# Prova
# ---------------------------------------------------------------------------


def _iniciar_prova(
    executor: Executor,
    registro: Registro,
    temporario: prova.Temporario,
    sessao: origem.SessaoDoSnapshot,
) -> Processo | None:
    """
    Sobe o Postgres temporário e abre o ``pg_restore``; a falha vai para o log e não interrompe.

    Args:
        executor (Executor): quem abre os processos.
        registro (Registro): o log.
        temporario (prova.Temporario): os caminhos e o ambiente do temporário.
        sessao (origem.SessaoDoSnapshot): o locale e as extensões da origem.

    Returns:
        Processo | None: o ``pg_restore`` esperando o dump, ou ``None`` se a prova já falhou.
    """
    try:
        prova.iniciar(executor, temporario, sessao.locale, sessao.extensoes)
        return prova.abrir_restauracao(executor, temporario)
    except FalhaNaEtapa as falha:
        registro.falha(falha.etapa, falha.mensagem)
    except OSError as erro:
        registro.falha(prova.ETAPA, str(erro))
    return None


def _provar(
    executor: Executor,
    registro: Registro,
    sessao: origem.SessaoDoSnapshot,
    temporario: prova.Temporario,
    copia: _Copia,
) -> origem.Contagem | None:
    """
    Confere a restauração e compara as contagens; a falha vai para o log e não interrompe.

    Args:
        executor (Executor): quem abre os processos.
        registro (Registro): o log.
        sessao (origem.SessaoDoSnapshot): a sessão, ainda no snapshot do dump.
        temporario (prova.Temporario): o ambiente do temporário.
        copia (_Copia): o ``pg_restore`` e o que ele recebeu.

    Returns:
        origem.Contagem | None: a contagem da origem, quando a prova passou; ``None`` quando ela
        falhou.
    """
    if copia.restauracao is None:
        # O temporário não subiu, e a falha já está no log.
        return None
    try:
        prova.conferir_restauracao(
            copia.restauracao, copia.codigo_da_restauracao, copia.restauracao_inteira
        )
        da_origem = sessao.contar()
        prova.comparar(da_origem, prova.contar(executor, temporario))
    except FalhaNaEtapa as falha:
        registro.falha(falha.etapa, falha.mensagem)
        return None
    except OSError as erro:
        registro.falha(prova.ETAPA, str(erro))
        return None
    registro.info(
        prova.ETAPA,
        f"{numero(len(da_origem.tabelas))} tabelas, {numero(da_origem.linhas)} linhas, "
        "contagens iguais à origem",
    )
    return da_origem


# ---------------------------------------------------------------------------
# Dump e cifra
# ---------------------------------------------------------------------------


def _dump_cifrado(
    executor: Executor,
    configuracao: Configuracao,
    arquivo: str,
    snapshot: str,
    restauracao: Processo | None,
) -> _Copia:
    """
    Copia a saída do ``pg_dump`` para o ``age``, que grava o arquivo cifrado, e para a prova.

    Se o ``pg_restore`` para no meio (um erro na restauração), a cópia segue só para o ``age``:
    o arquivo cifrado sai inteiro, e a prova é que falha.

    Args:
        executor (Executor): quem abre os processos.
        configuracao (Configuracao): a conexão e as chaves públicas.
        arquivo (str): onde o ``age`` grava o arquivo cifrado.
        snapshot (str): o snapshot da sessão, que o ``pg_dump`` usa.
        restauracao (Processo | None): o ``pg_restore``, ou ``None`` se a prova já falhou.

    Returns:
        _Copia: os bytes copiados e o desfecho do ``pg_restore``.

    Raises:
        FalhaNaEtapa: o ``pg_dump`` ou o ``age`` falhou.
    """
    destinatarios = [
        argumento for chave in configuracao.destinatarios for argumento in ("--recipient", chave)
    ]
    dump = origem.abrir_dump(executor, configuracao, snapshot)
    age = executor.abrir(
        [AGE, "--encrypt", *destinatarios, "--output", arquivo],
        configuracao.ambiente_age(),
        entrada=True,
    )
    if dump.saida is None or age.entrada is None:  # pragma: no cover - abertos em pipe acima
        raise FalhaNaEtapa(ETAPA_DUMP, "os pipes do pg_dump e do age não abriram")

    para_a_prova = restauracao.entrada if restauracao is not None else None
    restauracao_inteira = restauracao is not None
    total = 0
    age_recebeu_tudo = True
    try:
        while bloco := dump.saida.read(TAMANHO_DO_BLOCO):
            age.entrada.write(bloco)
            total += len(bloco)
            if para_a_prova is None:
                continue
            try:
                para_a_prova.write(bloco)
            except OSError as erro:
                if not pipe_fechado(erro):
                    raise
                # O ``pg_restore`` parou: o código dele diz por quê, e o ``age`` segue sozinho.
                para_a_prova = None
                restauracao_inteira = False
    except OSError as erro:
        if not pipe_fechado(erro):
            raise
        age_recebeu_tudo = False

    codigo_do_age = age.esperar()
    if codigo_do_age != 0:
        raise FalhaNaEtapa(ETAPA_CIFRA, descrever_falha(age, codigo_do_age))
    if not age_recebeu_tudo:
        raise FalhaNaEtapa(ETAPA_CIFRA, "o age parou antes de receber o dump inteiro")
    # O ``pg_dump`` que falha no meio fecha a saída: o ``age`` cifra um dump cortado e sai com 0,
    # e é o código do ``pg_dump`` que diz que o arquivo não serve.
    codigo_do_dump = dump.esperar()
    if codigo_do_dump != 0:
        raise FalhaNaEtapa(ETAPA_DUMP, descrever_falha(dump, codigo_do_dump))
    codigo_da_restauracao = restauracao.esperar() if restauracao is not None else 0
    return _Copia(total, restauracao, codigo_da_restauracao, restauracao_inteira)


# ---------------------------------------------------------------------------
# Sinais e limpeza
# ---------------------------------------------------------------------------


def _instalar_tratadores(andamento: _Andamento) -> dict[signal.Signals, Tratador]:
    """
    Faz o sinal de término e o de interrupção levarem ao ``finally`` da execução.

    O tratador levanta ``Interrompido`` uma vez só; durante a limpeza, ou num segundo sinal, ele
    não faz nada, para a limpeza terminar.

    Args:
        andamento (_Andamento): onde a interrupção e a limpeza ficam anotadas.

    Returns:
        dict[signal.Signals, Tratador]: o tratador anterior de cada sinal, para restaurar.
    """

    def tratar(codigo: int, _quadro: FrameType | None) -> None:
        if andamento.interrompido or andamento.limpando:
            return
        andamento.interrompido = True
        raise Interrompido(signal.Signals(codigo).name)

    return {sinal: signal.signal(sinal, tratar) for sinal in SINAIS}


def _limpar(executor: Executor, andamento: _Andamento, registro: Registro) -> None:
    """
    Encerra os processos vivos, para o Postgres temporário e apaga o diretório da execução.

    Args:
        executor (Executor): quem abriu os processos.
        andamento (_Andamento): o diretório e o temporário, se chegaram a ser criados.
        registro (Registro): o log, para o que não saiu.
    """
    executor.encerrar_todos()
    temporario = andamento.temporario
    if temporario is not None and prova.esta_rodando(temporario):
        try:
            prova.parar(executor, temporario)
        except FalhaNaEtapa as falha:
            registro.falha(ETAPA_LIMPEZA, f"o Postgres temporário não parou: {falha.mensagem}")
        except OSError as erro:
            registro.falha(ETAPA_LIMPEZA, f"o Postgres temporário não parou: {erro}")
    if andamento.diretorio is None:
        return
    try:
        shutil.rmtree(andamento.diretorio)
    except OSError as erro:
        registro.falha(ETAPA_LIMPEZA, f"o diretório da execução não foi apagado: {erro}")


def _segundos(inicio: float) -> int:
    """
    Os segundos inteiros desde um instante do ``time.monotonic``.

    Args:
        inicio (float): o instante.

    Returns:
        int: os segundos, arredondados.
    """
    return round(time.monotonic() - inicio)
