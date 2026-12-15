"""
A orquestração do backup e a limpeza.

A ordem é fixa: as chaves do age, a major do servidor, o dump ligado ao ``age``, e o envio do
arquivo cifrado. O dump nunca toca o disco em claro: o Python lê a saída do ``pg_dump`` em blocos e
os escreve no ``age``, que grava o arquivo cifrado no diretório da execução. Qualquer que seja o
desfecho, o ``finally`` encerra os processos vivos e apaga o diretório.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from copiafiel import envio, origem, processos
from copiafiel.configuracao import Configuracao
from copiafiel.processos import Executor, FalhaNaEtapa, descrever_falha, pipe_fechado, rodar
from copiafiel.registro import Registro

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# As etapas que o log nomeia, além da ``origem`` e do ``envio`` dos módulos deles.
ETAPA_CONFIGURACAO = "configuração"
ETAPA_DUMP = "dump"
ETAPA_CIFRA = "cifra"
ETAPA_LIMPEZA = "limpeza"
ETAPA_RESUMO = "resumo"

# O executável, achado pelo ``PATH`` do ambiente do processo.
AGE = "age"

# O tamanho de cada bloco do dump copiado para o ``age``.
TAMANHO_DO_BLOCO = 1024 * 1024

# O nome do arquivo cifrado dentro do diretório da execução.
_ARQUIVO_CIFRADO = "dump.age"


# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Resultado:
    """
    O desfecho da execução, que a linha de comando traduz no código de saída.

    Attributes:
        etapa_da_falha (str | None): a etapa que falhou, ou ``None`` no sucesso.
        enviado (bool): se o arquivo cifrado chegou ao bucket.
        objeto (str | None): o nome do objeto enviado.
        bytes_do_dump (int): o tamanho do dump, contado na cópia para o ``age``.
        bytes_cifrados (int): o tamanho do arquivo cifrado.
    """

    etapa_da_falha: str | None
    enviado: bool
    objeto: str | None = None
    bytes_do_dump: int = 0
    bytes_cifrados: int = 0


class _Andamento:
    """O que a execução já fez, para a falha nomear a etapa e a limpeza achar o diretório."""

    def __init__(self) -> None:
        """Começa na validação das chaves, sem diretório."""
        self.etapa = ETAPA_CONFIGURACAO
        self.diretorio: str | None = None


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
    try:
        resultado = _etapas(executor, configuracao, registro, andamento)
    except FalhaNaEtapa as falha:
        registro.falha(falha.etapa, falha.mensagem)
        resultado = Resultado(etapa_da_falha=falha.etapa, enviado=False)
    except OSError as erro:
        # Uma ferramenta que não está no ``PATH``, o disco cheio, a permissão negada.
        registro.falha(andamento.etapa, str(erro))
        resultado = Resultado(etapa_da_falha=andamento.etapa, enviado=False)
    finally:
        _limpar(executor, andamento.diretorio, registro)

    if resultado.etapa_da_falha is None:
        registro.info(ETAPA_RESUMO, f"backup concluído em {_segundos(inicio)} s")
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
    Roda as etapas na ordem, levantando a falha da primeira que falhar.

    Args:
        executor (Executor): quem abre os processos.
        configuracao (Configuracao): a configuração validada.
        registro (Registro): o log.
        andamento (_Andamento): onde a etapa atual e o diretório ficam anotados.

    Returns:
        Resultado: o sucesso, com o objeto e os tamanhos.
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

    andamento.etapa = ETAPA_DUMP
    # O ``mkdtemp`` cria o diretório com permissão 0700: só o próprio usuário entra nele.
    andamento.diretorio = tempfile.mkdtemp(prefix="copiafiel-")
    arquivo = os.path.join(andamento.diretorio, _ARQUIVO_CIFRADO)
    inicio_do_dump = time.monotonic()
    bytes_do_dump = _dump_cifrado(executor, configuracao, arquivo)
    registro.info(ETAPA_DUMP, f"{_numero(bytes_do_dump)} bytes em {_segundos(inicio_do_dump)} s")

    andamento.etapa = envio.ETAPA
    bytes_cifrados = os.path.getsize(arquivo)
    objeto = envio.nome_do_objeto(
        configuracao.armazenamento.prefixo, configuracao.conexao.banco, versoes.major, momento
    )
    envio.enviar(executor, configuracao, arquivo, objeto)
    registro.info(envio.ETAPA, f"{objeto}, {_numero(bytes_cifrados)} bytes")
    return Resultado(
        etapa_da_falha=None,
        enviado=True,
        objeto=objeto,
        bytes_do_dump=bytes_do_dump,
        bytes_cifrados=bytes_cifrados,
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
# Dump e cifra
# ---------------------------------------------------------------------------


def _dump_cifrado(executor: Executor, configuracao: Configuracao, arquivo: str) -> int:
    """
    Liga o ``pg_dump`` ao ``age``, que grava o arquivo cifrado.

    Args:
        executor (Executor): quem abre os processos.
        configuracao (Configuracao): a conexão e as chaves públicas.
        arquivo (str): onde o ``age`` grava o arquivo cifrado.

    Returns:
        int: os bytes do dump que passaram para o ``age``.

    Raises:
        FalhaNaEtapa: o ``pg_dump`` ou o ``age`` falhou.
    """
    destinatarios = [
        argumento for chave in configuracao.destinatarios for argumento in ("--recipient", chave)
    ]
    dump = origem.abrir_dump(executor, configuracao)
    age = executor.abrir(
        [AGE, "--encrypt", *destinatarios, "--output", arquivo],
        configuracao.ambiente_age(),
        entrada=True,
    )
    if dump.saida is None or age.entrada is None:  # pragma: no cover - abertos em pipe acima
        raise FalhaNaEtapa(ETAPA_DUMP, "os pipes do pg_dump e do age não abriram")

    total = 0
    age_recebeu_tudo = True
    try:
        while bloco := dump.saida.read(TAMANHO_DO_BLOCO):
            age.entrada.write(bloco)
            total += len(bloco)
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
    return total


# ---------------------------------------------------------------------------
# Limpeza e formatação
# ---------------------------------------------------------------------------


def _limpar(executor: Executor, diretorio: str | None, registro: Registro) -> None:
    """
    Encerra os processos vivos e apaga o diretório da execução.

    Args:
        executor (Executor): quem abriu os processos.
        diretorio (str | None): o diretório da execução, se chegou a ser criado.
        registro (Registro): o log, para o diretório que não saiu.
    """
    executor.encerrar_todos()
    if diretorio is None:
        return
    try:
        shutil.rmtree(diretorio)
    except OSError as erro:
        registro.falha(ETAPA_LIMPEZA, f"o diretório da execução não foi apagado: {erro}")


def _numero(valor: int) -> str:
    """
    Escreve um inteiro com o ponto separando os milhares.

    Args:
        valor (int): o número.

    Returns:
        str: como ``1.284.211.712``.
    """
    return f"{valor:,}".replace(",", ".")


def _segundos(inicio: float) -> int:
    """
    Os segundos inteiros desde um instante do ``time.monotonic``.

    Args:
        inicio (float): o instante.

    Returns:
        int: os segundos, arredondados.
    """
    return round(time.monotonic() - inicio)
