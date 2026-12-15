"""
A fronteira com o sistema: abre, lê e encerra os processos das ferramentas externas.

É o único módulo do pacote que importa o ``subprocess``. Todo processo abre com uma lista de
argumentos, sem shell, e com o ambiente que quem chama montou (nunca o herdado do programa). Os
testes unitários trocam o ``ExecutorDoSistema`` por processos falsos programáveis; o
comportamento real das ferramentas fica com o teste de ponta a ponta.
"""

from __future__ import annotations

import errno
import subprocess
import threading
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import PurePath
from typing import IO, Protocol

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# Quanto o processo tem para sair depois do pedido de término, antes do ``kill``. O ``docker stop``
# espera 10 s antes do ``SIGKILL``: sobra tempo para apagar o diretório da execução depois.
PRAZO_PARA_ENCERRAR = 5.0

# Quantas linhas da saída de erro de cada processo o log recebe na falha: as últimas trazem o
# erro, e o resto de um processo que fala muito só ocuparia memória.
LINHAS_GUARDADAS = 20


# ---------------------------------------------------------------------------
# Falha
# ---------------------------------------------------------------------------


class FalhaNaEtapa(Exception):
    """
    Uma etapa do backup falhou; a mensagem vai para o log, depois da máscara de segredos.

    Attributes:
        etapa (str): a etapa que falhou, como ``dump`` ou ``envio``.
        mensagem (str): o que falhou, com as linhas de erro da ferramenta quando houver.
    """

    def __init__(self, etapa: str, mensagem: str) -> None:
        """
        Guarda a etapa e a mensagem.

        Args:
            etapa (str): a etapa que falhou.
            mensagem (str): o que falhou.
        """
        super().__init__(f"[{etapa}] {mensagem}")
        self.etapa = etapa
        self.mensagem = mensagem


# ---------------------------------------------------------------------------
# Contratos
# ---------------------------------------------------------------------------


class Processo(Protocol):
    """
    Um processo filho aberto pelo executor.

    Attributes:
        argumentos (tuple[str, ...]): a lista de argumentos com que ele abriu.
        entrada (IO[bytes] | None): a entrada padrão, quando aberta em pipe.
        saida (IO[bytes] | None): a saída padrão, quando aberta em pipe.
    """

    argumentos: tuple[str, ...]
    entrada: IO[bytes] | None
    saida: IO[bytes] | None

    @property
    def codigo(self) -> int | None:
        """
        O código de saída, ou ``None`` enquanto o processo roda.

        Returns:
            int | None: o código, ou ``None``.
        """
        ...

    @property
    def erros(self) -> list[str]:
        """
        As últimas linhas da saída de erro, já decodificadas.

        Returns:
            list[str]: até ``LINHAS_GUARDADAS`` linhas, sem a quebra de linha.
        """
        ...

    def esperar(self) -> int:
        """
        Fecha a entrada, espera o processo sair e fecha a saída.

        Returns:
            int: o código de saída.
        """
        ...

    def encerrar(self, prazo: float) -> None:
        """
        Pede o término e, se o processo não sair dentro do prazo, o mata.

        Args:
            prazo (float): os segundos entre o pedido de término e o ``kill``.
        """
        ...


class Executor(Protocol):
    """O que abre os processos e encerra os que ainda rodam."""

    @property
    def vivos(self) -> list[Processo]:
        """
        Os processos abertos que ainda rodam.

        Returns:
            list[Processo]: na ordem em que abriram.
        """
        ...

    def abrir(
        self,
        argumentos: Sequence[str],
        ambiente: Mapping[str, str],
        *,
        entrada: bool = False,
        saida: bool = False,
    ) -> Processo:
        """
        Abre um processo.

        Args:
            argumentos (Sequence[str]): o programa e os argumentos dele.
            ambiente (Mapping[str, str]): o ambiente inteiro do processo.
            entrada (bool): abre a entrada padrão em pipe; senão, ela fica vazia.
            saida (bool): abre a saída padrão em pipe; senão, ela é descartada.

        Returns:
            Processo: o processo aberto.
        """
        ...

    def encerrar_todos(self) -> None:
        """Encerra todo processo que ainda roda, o mais novo primeiro."""
        ...


# ---------------------------------------------------------------------------
# Processos do sistema
# ---------------------------------------------------------------------------


class ProcessoDoSistema:
    """
    Um processo real, com a saída de erro lida numa thread.

    A thread esvazia o pipe da saída de erro enquanto o processo roda: sem ela, um processo que
    escreve mais do que cabe no pipe trava esperando alguém ler.

    Attributes:
        argumentos (tuple[str, ...]): a lista de argumentos com que ele abriu.
        entrada (IO[bytes] | None): a entrada padrão, quando aberta em pipe.
        saida (IO[bytes] | None): a saída padrão, quando aberta em pipe.
    """

    def __init__(self, popen: subprocess.Popen[bytes], argumentos: tuple[str, ...]) -> None:
        """
        Guarda o processo e começa a ler a saída de erro.

        Args:
            popen (subprocess.Popen[bytes]): o processo, com a saída de erro em pipe.
            argumentos (tuple[str, ...]): a lista de argumentos com que ele abriu.
        """
        self.argumentos = argumentos
        self.entrada = popen.stdin
        self.saida = popen.stdout
        self._popen = popen
        self._linhas: deque[str] = deque(maxlen=LINHAS_GUARDADAS)
        self._leitora = threading.Thread(target=self._ler_erros, daemon=True)
        self._leitora.start()

    @property
    def codigo(self) -> int | None:
        """
        O código de saída, ou ``None`` enquanto o processo roda.

        Returns:
            int | None: o código, ou ``None``.
        """
        return self._popen.poll()

    @property
    def erros(self) -> list[str]:
        """
        As últimas linhas da saída de erro, já decodificadas.

        Returns:
            list[str]: até ``LINHAS_GUARDADAS`` linhas, sem a quebra de linha.
        """
        return list(self._linhas)

    def esperar(self) -> int:
        """
        Fecha a entrada, espera o processo sair e fecha a saída.

        Returns:
            int: o código de saída.
        """
        self._fechar_entrada()
        codigo = self._popen.wait()
        self._fechar()
        return codigo

    def encerrar(self, prazo: float) -> None:
        """
        Pede o término e, se o processo não sair dentro do prazo, o mata.

        Args:
            prazo (float): os segundos entre o pedido de término e o ``kill``.
        """
        if self._popen.poll() is None:
            self._popen.terminate()
            try:
                self._popen.wait(prazo)
            except subprocess.TimeoutExpired:
                self._popen.kill()
                self._popen.wait()
        self._fechar_entrada()
        self._fechar()

    def _fechar_entrada(self) -> None:
        """Fecha a entrada; os bytes que ainda estavam no buffer de um processo morto se perdem."""
        if self.entrada is None:
            return
        try:
            self.entrada.close()
        except OSError as erro:
            # O processo saiu sem ler tudo: o ``close`` tenta entregar o resto e acha o pipe
            # fechado. Ele já fechou o arquivo mesmo assim, e quem chama lê o código de saída.
            if not pipe_fechado(erro):
                raise

    def _ler_erros(self) -> None:
        """Lê a saída de erro até o fim, guardando as últimas linhas."""
        erros = self._popen.stderr
        if erros is None:  # pragma: no cover - o executor sempre a abre em pipe
            return
        with erros:
            for linha in erros:
                self._linhas.append(linha.decode("utf-8", errors="replace").rstrip("\r\n"))

    def _fechar(self) -> None:
        """Espera a leitura da saída de erro acabar e fecha a saída padrão."""
        self._leitora.join()
        if self.saida is not None:
            self.saida.close()


class ExecutorDoSistema:
    """Abre processos reais e guarda cada um, para encerrar os que ainda rodam."""

    def __init__(self, prazo: float = PRAZO_PARA_ENCERRAR) -> None:
        """
        Começa sem processos.

        Args:
            prazo (float): os segundos entre o pedido de término e o ``kill``, no encerramento.
        """
        self._prazo = prazo
        self._abertos: list[ProcessoDoSistema] = []

    @property
    def vivos(self) -> list[Processo]:
        """
        Os processos abertos que ainda rodam.

        Returns:
            list[Processo]: na ordem em que abriram.
        """
        return [processo for processo in self._abertos if processo.codigo is None]

    def abrir(
        self,
        argumentos: Sequence[str],
        ambiente: Mapping[str, str],
        *,
        entrada: bool = False,
        saida: bool = False,
    ) -> Processo:
        """
        Abre um processo, sem shell e com exatamente o ambiente dado.

        Args:
            argumentos (Sequence[str]): o programa e os argumentos dele.
            ambiente (Mapping[str, str]): o ambiente inteiro do processo.
            entrada (bool): abre a entrada padrão em pipe; senão, ela fica vazia.
            saida (bool): abre a saída padrão em pipe; senão, ela é descartada.

        Returns:
            Processo: o processo aberto.
        """
        lista = tuple(argumentos)
        # Lista de argumentos e shell desligado: nenhum valor passa por interpretação de shell.
        popen = subprocess.Popen(  # noqa: S603 - os argumentos são montados pelo programa
            lista,
            env=dict(ambiente),
            stdin=subprocess.PIPE if entrada else subprocess.DEVNULL,
            stdout=subprocess.PIPE if saida else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            shell=False,
        )
        processo = ProcessoDoSistema(popen, lista)
        self._abertos.append(processo)
        return processo

    def encerrar_todos(self) -> None:
        """Encerra todo processo que ainda roda, o mais novo primeiro."""
        # O mais novo primeiro: quem lê a saída de outro sai antes de quem escreve nela.
        for processo in reversed(self._abertos):
            processo.encerrar(self._prazo)


# ---------------------------------------------------------------------------
# Execução curta
# ---------------------------------------------------------------------------


def pipe_fechado(erro: OSError) -> bool:
    """
    Diz se o erro é o da escrita num pipe que o processo do outro lado fechou.

    Args:
        erro (OSError): o erro da escrita ou do ``close``.

    Returns:
        bool: ``True`` para ``BrokenPipeError`` e, no Windows, para o ``EINVAL`` que o
        ``flush`` dá depois de o processo sair (o mesmo par que o ``subprocess`` ignora).
    """
    return isinstance(erro, BrokenPipeError) or erro.errno == errno.EINVAL


def descrever_falha(processo: Processo, codigo: int) -> str:
    """
    Descreve a saída com erro de um processo, com as últimas linhas da saída de erro dele.

    Args:
        processo (Processo): o processo que saiu.
        codigo (int): o código com que ele saiu.

    Returns:
        str: ``o <programa> saiu com o código N`` e, nas linhas seguintes, os erros dele.
    """
    nome = PurePath(processo.argumentos[0]).name
    return "\n".join([f"o {nome} saiu com o código {codigo}", *processo.erros])


def rodar(
    executor: Executor,
    argumentos: Sequence[str],
    ambiente: Mapping[str, str],
    *,
    etapa: str,
    entrada: bytes | None = None,
) -> bytes:
    """
    Roda um processo curto até o fim e devolve a saída padrão dele.

    Serve só para entrada e saída pequenas: a entrada é escrita inteira antes de a saída ser lida.

    Args:
        executor (Executor): quem abre o processo.
        argumentos (Sequence[str]): o programa e os argumentos dele.
        ambiente (Mapping[str, str]): o ambiente inteiro do processo.
        etapa (str): a etapa do backup que a falha nomeia.
        entrada (bytes | None): o que escrever na entrada padrão; ``None`` a deixa vazia.

    Returns:
        bytes: a saída padrão inteira.

    Raises:
        FalhaNaEtapa: o processo saiu com código diferente de 0.
    """
    processo = executor.abrir(argumentos, ambiente, entrada=entrada is not None, saida=True)
    if entrada is not None and processo.entrada is not None:
        try:
            processo.entrada.write(entrada)
            processo.entrada.close()
        except OSError as erro:
            # O processo saiu antes de ler a entrada: o código de saída diz por quê.
            if not pipe_fechado(erro):
                raise
    saida = processo.saida.read() if processo.saida is not None else b""
    codigo = processo.esperar()
    if codigo != 0:
        raise FalhaNaEtapa(etapa, descrever_falha(processo, codigo))
    return saida
