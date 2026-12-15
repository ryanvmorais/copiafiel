"""
A fronteira com o sistema: abre, lê e encerra os processos das ferramentas externas.

É o único módulo do pacote que importa o ``subprocess``. Todo processo abre com uma lista de
argumentos, sem shell, e com o ambiente que quem chama montou (nunca o herdado do programa). Os
testes unitários trocam o ``ExecutorDoSistema`` por processos falsos programáveis; o
comportamento real das ferramentas fica com o teste de ponta a ponta.
"""

from __future__ import annotations

import subprocess
import threading
from collections import deque
from collections.abc import Mapping, Sequence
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
        if self.entrada is not None:
            self.entrada.close()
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
        if self.entrada is not None:
            self.entrada.close()
        self._fechar()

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
