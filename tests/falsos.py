"""
Processos falsos programáveis, no lugar do ``ExecutorDoSistema`` nos testes unitários.

Cada teste programa o que cada ferramenta faz (a saída, as linhas da saída de erro e o código) e
depois lê o que cada processo recebeu: os argumentos, o ambiente e os bytes da entrada. Nenhum
processo de verdade é criado, e nada espera. A fixture ``executor_falso`` troca o
``ExecutorDoSistema`` do pacote pelo falso; o ``tests/conftest.py`` a registra para todos os
testes.
"""

from __future__ import annotations

import errno
import io
from collections import deque
from collections.abc import Buffer, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePath
from typing import IO

import pytest

from copiafiel import processos

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# O código que um processo encerrado devolve: o do ``SIGTERM`` no Linux, onde a imagem roda.
CODIGO_DO_TERMINO = -15


# ---------------------------------------------------------------------------
# Programa e processo
# ---------------------------------------------------------------------------


class ProcessoNaoProgramado(AssertionError):
    """O código abriu uma ferramenta que o teste não programou."""


@dataclass(frozen=True)
class Programa:
    """
    O que um processo falso faz.

    Attributes:
        saida (bytes): o que ele escreve na saída padrão.
        erros (tuple[str, ...]): as linhas da saída de erro.
        codigo (int): o código de saída.
        ao_terminar (Callable[[ProcessoFalso], None] | None): roda quando ele sai sozinho, já
            com a entrada inteira; serve para gravar um arquivo ou olhar o disco naquela hora.
        recusa_entrada (bool): a escrita na entrada falha como num pipe que o processo fechou.
        ausente (bool): o executável não existe, e a abertura levanta ``FileNotFoundError``.
        ao_ler (Callable[[], None] | None): roda uma vez, logo depois da primeira leitura da
            saída padrão; serve para mandar um sinal no meio do dump.
    """

    saida: bytes = b""
    erros: tuple[str, ...] = ()
    codigo: int = 0
    ao_terminar: Callable[[ProcessoFalso], None] | None = None
    recusa_entrada: bool = False
    ausente: bool = False
    ao_ler: Callable[[], None] | None = None


class _SaidaFalsa(io.BytesIO):
    """A saída padrão de um processo falso, que pode rodar um efeito na primeira leitura."""

    def __init__(self, dados: bytes, ao_ler: Callable[[], None] | None) -> None:
        """
        Guarda os bytes e o efeito.

        Args:
            dados (bytes): o que o processo escreve.
            ao_ler (Callable[[], None] | None): o efeito da primeira leitura.
        """
        super().__init__(dados)
        self._ao_ler = ao_ler

    def read(self, tamanho: int | None = -1, /) -> bytes:
        """
        Lê como o ``BytesIO`` e, na primeira vez, roda o efeito.

        Args:
            tamanho (int | None): quantos bytes ler; ``-1`` ou ``None`` lê tudo.

        Returns:
            bytes: os bytes lidos.
        """
        dados = super().read(tamanho)
        efeito, self._ao_ler = self._ao_ler, None
        if efeito is not None:
            efeito()
        return dados


class _EntradaGravada(io.BytesIO):
    """A entrada padrão de um processo falso: guarda o que recebeu, mesmo depois de fechada."""

    def __init__(self, *, recusa: bool = False) -> None:
        """
        Começa vazia.

        Args:
            recusa (bool): a escrita levanta ``BrokenPipeError``.
        """
        super().__init__()
        self.recebido = b""
        self._recusa = recusa

    def write(self, dados: Buffer, /) -> int:
        """
        Guarda os bytes, ou falha como um pipe fechado.

        Args:
            dados (Buffer): os bytes escritos.

        Returns:
            int: quantos bytes entraram.

        Raises:
            BrokenPipeError: o programa recusa a entrada.
        """
        if self._recusa:
            raise BrokenPipeError(errno.EPIPE, "Broken pipe")
        return super().write(dados)

    def close(self) -> None:
        """Guarda os bytes recebidos e fecha."""
        if not self.closed:
            self.recebido = self.getvalue()
        super().close()


class ProcessoFalso:
    """
    Um processo que segue o programa e registra o que recebeu.

    Attributes:
        argumentos (tuple[str, ...]): a lista de argumentos com que ele abriu.
        ambiente (dict[str, str]): o ambiente com que ele abriu.
        entrada (IO[bytes] | None): a entrada padrão, quando aberta em pipe.
        saida (IO[bytes] | None): a saída padrão, quando aberta em pipe.
        encerrado (bool): se ele foi encerrado antes de sair sozinho.
    """

    def __init__(
        self,
        argumentos: tuple[str, ...],
        ambiente: dict[str, str],
        programa: Programa,
        *,
        entrada: bool,
        saida: bool,
    ) -> None:
        """
        Abre o processo falso.

        Args:
            argumentos (tuple[str, ...]): a lista de argumentos.
            ambiente (dict[str, str]): o ambiente.
            programa (Programa): o que ele faz.
            entrada (bool): se a entrada padrão abre em pipe.
            saida (bool): se a saída padrão abre em pipe.
        """
        self.argumentos = argumentos
        self.ambiente = ambiente
        self._programa = programa
        self._entrada = _EntradaGravada(recusa=programa.recusa_entrada) if entrada else None
        self.entrada: IO[bytes] | None = self._entrada
        self.saida: IO[bytes] | None = (
            _SaidaFalsa(programa.saida, programa.ao_ler) if saida else None
        )
        self._codigo: int | None = None
        self.encerrado = False

    @property
    def codigo(self) -> int | None:
        """
        O código de saída, ou ``None`` enquanto o processo roda.

        Returns:
            int | None: o código, ou ``None``.
        """
        return self._codigo

    @property
    def erros(self) -> list[str]:
        """
        As últimas linhas da saída de erro, como o processo real guarda.

        Returns:
            list[str]: até ``LINHAS_GUARDADAS`` linhas.
        """
        return list(self._programa.erros[-processos.LINHAS_GUARDADAS :])

    @property
    def recebido(self) -> bytes:
        """
        Os bytes escritos na entrada padrão até agora.

        Returns:
            bytes: o que o processo recebeu; vazio se a entrada não abriu em pipe.
        """
        if self._entrada is None:
            return b""
        return self._entrada.recebido if self._entrada.closed else self._entrada.getvalue()

    def esperar(self) -> int:
        """
        Fecha a entrada e a saída e devolve o código programado.

        Returns:
            int: o código de saída.
        """
        primeira_vez = self._codigo is None
        if self._codigo is None:
            self._codigo = self._programa.codigo
        self._fechar()
        if primeira_vez and self._programa.ao_terminar is not None:
            self._programa.ao_terminar(self)
        return self._codigo

    def encerrar(self, prazo: float) -> None:
        """
        Encerra o processo, se ele ainda roda.

        Args:
            prazo (float): ignorado; o falso sai na hora.
        """
        if self._codigo is None:
            self._codigo = CODIGO_DO_TERMINO
            self.encerrado = True
        self._fechar()

    def _fechar(self) -> None:
        """Fecha a entrada e a saída."""
        if self.entrada is not None:
            self.entrada.close()
        if self.saida is not None:
            self.saida.close()


# ---------------------------------------------------------------------------
# Executor
# ---------------------------------------------------------------------------


class ExecutorFalso:
    """
    Abre processos falsos conforme a fila programada para cada ferramenta.

    Attributes:
        abertos (list[ProcessoFalso]): os processos, na ordem em que abriram.
    """

    def __init__(self) -> None:
        """Começa sem programas e sem processos."""
        self._filas: dict[str, deque[Programa]] = {}
        self.abertos: list[ProcessoFalso] = []

    def programar(self, ferramenta: str, *programas: Programa) -> None:
        """
        Põe programas na fila de uma ferramenta: cada abertura consome o primeiro.

        Args:
            ferramenta (str): o nome do executável, como ``pg_dump``.
            *programas (Programa): o que cada abertura dela faz, na ordem.
        """
        self._filas.setdefault(ferramenta, deque()).extend(programas)

    def de(self, ferramenta: str) -> list[ProcessoFalso]:
        """
        Os processos abertos de uma ferramenta.

        Args:
            ferramenta (str): o nome do executável.

        Returns:
            list[ProcessoFalso]: na ordem em que abriram.
        """
        return [p for p in self.abertos if PurePath(p.argumentos[0]).name == ferramenta]

    @property
    def vivos(self) -> list[processos.Processo]:
        """
        Os processos abertos que ainda rodam.

        Returns:
            list[processos.Processo]: na ordem em que abriram.
        """
        return [processo for processo in self.abertos if processo.codigo is None]

    def abrir(
        self,
        argumentos: Sequence[str],
        ambiente: Mapping[str, str],
        *,
        entrada: bool = False,
        saida: bool = False,
    ) -> processos.Processo:
        """
        Abre o próximo programa da ferramenta.

        Args:
            argumentos (Sequence[str]): o programa e os argumentos dele.
            ambiente (Mapping[str, str]): o ambiente do processo.
            entrada (bool): se a entrada padrão abre em pipe.
            saida (bool): se a saída padrão abre em pipe.

        Returns:
            processos.Processo: o processo falso.

        Raises:
            ProcessoNaoProgramado: a fila da ferramenta está vazia.
            FileNotFoundError: o programa diz que o executável não existe, como o ``Popen``.
        """
        lista = tuple(argumentos)
        ferramenta = PurePath(lista[0]).name
        fila = self._filas.get(ferramenta)
        if not fila:
            raise ProcessoNaoProgramado(f"{ferramenta} abriu sem programa: {lista}")
        programa = fila.popleft()
        if programa.ausente:
            raise FileNotFoundError(errno.ENOENT, "No such file or directory", ferramenta)
        processo = ProcessoFalso(lista, dict(ambiente), programa, entrada=entrada, saida=saida)
        self.abertos.append(processo)
        return processo

    def encerrar_todos(self) -> None:
        """Encerra todo processo que ainda roda, o mais novo primeiro."""
        for processo in reversed(self.abertos):
            processo.encerrar(0)


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def executor_falso(monkeypatch: pytest.MonkeyPatch) -> Iterator[ExecutorFalso]:
    """
    Troca o ``ExecutorDoSistema`` do pacote por um executor falso.

    Args:
        monkeypatch (pytest.MonkeyPatch): desfaz a troca no fim do teste.

    Yields:
        ExecutorFalso: o executor que o pacote passa a criar.
    """
    falso = ExecutorFalso()
    monkeypatch.setattr(processos, "ExecutorDoSistema", lambda *_, **__: falso)
    yield falso
