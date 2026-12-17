"""
Testes da fronteira com o sistema (``copiafiel/processos.py``) e dos processos falsos.

Os testes do ``ExecutorDoSistema`` abrem processos reais, do próprio Python (``sys.executable``),
sem rede: é a única forma de provar o ambiente, o pipe e o encerramento. O ``kill`` depois do prazo
é provado com um ``Popen`` falso, sem esperar de verdade. O mesmo roteiro roda contra o executor
real e o falso, para o falso não se afastar do contrato que os outros testes supõem.
"""

from __future__ import annotations

import ast
import errno
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from falsos import CODIGO_DO_TERMINO, ExecutorFalso, ProcessoFalso, Programa

from copiafiel import processos
from copiafiel.processos import ExecutorDoSistema, ProcessoDoSistema

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

PACOTE = Path(__file__).resolve().parent.parent / "copiafiel"

# No Windows, o Python não sobe sem o ``SYSTEMROOT``; no Linux, onde a imagem roda, nada é preciso.
AMBIENTE_DO_SISTEMA = {"SYSTEMROOT": os.environ["SYSTEMROOT"]} if sys.platform == "win32" else {}

# Lê a entrada, devolve em maiúsculas, escreve duas linhas de erro e sai com 3.
ROTEIRO = (
    "import sys\n"
    "dados = sys.stdin.buffer.read()\n"
    "sys.stdout.buffer.write(dados.upper())\n"
    "sys.stderr.write('primeira\\nsegunda\\n')\n"
    "sys.exit(3)\n"
)

# Avisa que está pronto e dorme até ser encerrado.
DORMINHOCO = "import sys, time\nprint('pronto', flush=True)\ntime.sleep(600)\n"


# ---------------------------------------------------------------------------
# Construtores
# ---------------------------------------------------------------------------


def _python(codigo: str) -> list[str]:
    """
    Monta a lista de argumentos que roda um trecho de Python num processo filho.

    Args:
        codigo (str): o código do filho.

    Returns:
        list[str]: o executável e os argumentos.
    """
    return [sys.executable, "-I", "-c", codigo]


class _PopenTeimoso:
    """Um ``Popen`` que ignora o pedido de término e só sai com o ``kill``."""

    def __init__(self) -> None:
        """Começa rodando, sem pipes além da saída de erro vazia."""
        self.stdin = None
        self.stdout = None
        self.stderr = io.BytesIO(b"")
        self.chamadas: list[str] = []
        self.returncode: int | None = None

    def poll(self) -> int | None:
        """Devolve o código, ``None`` até o ``kill``."""
        return self.returncode

    def terminate(self) -> None:
        """Registra o pedido de término e o ignora."""
        self.chamadas.append("terminate")

    def kill(self) -> None:
        """Registra o ``kill`` e sai com o código dele."""
        self.chamadas.append("kill")
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        """
        Registra a espera; antes do ``kill``, estoura o prazo em vez de esperar.

        Args:
            timeout (float | None): o prazo; sem prazo e sem ``kill``, o teste falha.

        Returns:
            int: o código, depois do ``kill``.

        Raises:
            AssertionError: a espera sem prazo travaria o teste.
            subprocess.TimeoutExpired: o prazo passou sem o processo sair.
        """
        self.chamadas.append(f"wait({timeout})")
        if self.returncode is None:
            if timeout is None:
                raise AssertionError("esperaria para sempre")
            raise subprocess.TimeoutExpired("teimoso", timeout)
        return self.returncode


# ---------------------------------------------------------------------------
# O contrato, contra o real e o falso
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tipo", ["sistema", "falso"])
def test_o_roteiro_le_a_saida_o_erro_e_o_codigo(tipo: str) -> None:
    executor: processos.Executor
    if tipo == "sistema":
        executor = ExecutorDoSistema()
    else:
        falso = ExecutorFalso()
        nome = Path(sys.executable).name
        falso.programar(nome, Programa(saida=b"ABC", erros=("primeira", "segunda"), codigo=3))
        executor = falso

    processo = executor.abrir(_python(ROTEIRO), AMBIENTE_DO_SISTEMA, entrada=True, saida=True)
    assert processo.entrada is not None
    assert processo.saida is not None
    processo.entrada.write(b"abc")
    processo.entrada.close()
    lido = processo.saida.read()

    assert processo.esperar() == 3
    assert lido == b"ABC"
    assert processo.erros == ["primeira", "segunda"]
    assert processo.codigo == 3
    assert executor.vivos == []


def test_o_falso_registra_argumentos_ambiente_e_entrada() -> None:
    falso = ExecutorFalso()
    falso.programar("age", Programa())

    processo = falso.abrir(["age", "-r", "age1x"], {"PATH": "/bin"}, entrada=True)
    assert falso.vivos == [processo]
    assert processo.entrada is not None
    processo.entrada.write(b"dump")
    processo.esperar()

    assert falso.de("age") == [processo]
    assert isinstance(processo, ProcessoFalso)
    assert processo.argumentos == ("age", "-r", "age1x")
    assert processo.ambiente == {"PATH": "/bin"}
    assert processo.recebido == b"dump"


def test_o_falso_recusa_a_ferramenta_sem_programa() -> None:
    falso = ExecutorFalso()
    falso.programar("age", Programa())
    falso.abrir(["age"], {})

    with pytest.raises(AssertionError, match=r"^age abriu sem programa: \('age',\)$"):
        falso.abrir(["age"], {})


def test_o_falso_encerra_quem_ainda_roda() -> None:
    falso = ExecutorFalso()
    falso.programar("pg_dump", Programa())
    falso.programar("age", Programa())
    terminado = cast("ProcessoFalso", falso.abrir(["pg_dump"], {}))
    rodando = cast("ProcessoFalso", falso.abrir(["age"], {}))
    terminado.esperar()

    falso.encerrar_todos()

    assert (terminado.codigo, terminado.encerrado) == (0, False)
    assert (rodando.codigo, rodando.encerrado) == (CODIGO_DO_TERMINO, True)


def test_a_fixture_troca_o_executor_do_sistema(executor_falso: ExecutorFalso) -> None:
    criado: object = processos.ExecutorDoSistema()

    assert criado is executor_falso


# ---------------------------------------------------------------------------
# Processos reais
# ---------------------------------------------------------------------------


def test_o_processo_recebe_so_o_ambiente_dado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COPIAFIEL_DO_PAI", "nao-herda")
    assert os.environ["COPIAFIEL_DO_PAI"] == "nao-herda"  # o pai tem a variável
    executor = ExecutorDoSistema()
    codigo = "import json, os\nprint(json.dumps(dict(os.environ)))\n"

    processo = executor.abrir(
        _python(codigo), {**AMBIENTE_DO_SISTEMA, "COPIAFIEL_DADO": "sim"}, saida=True
    )
    assert processo.saida is not None
    ambiente = json.loads(processo.saida.read())
    processo.esperar()

    assert ambiente["COPIAFIEL_DADO"] == "sim"
    assert "COPIAFIEL_DO_PAI" not in ambiente


def test_a_saida_de_erro_grande_nao_trava_e_guarda_as_ultimas_linhas() -> None:
    # 2.000 linhas de ~110 bytes passam dos 64 KiB do pipe: sem a thread, o filho travaria.
    codigo = (
        "import sys\n"
        "for i in range(2000):\n"
        "    sys.stderr.write(f'linha {i:04} ' + 'x' * 100 + '\\n')\n"
    )
    executor = ExecutorDoSistema()

    processo = executor.abrir(_python(codigo), AMBIENTE_DO_SISTEMA)

    assert processo.esperar() == 0
    assert processo.erros == [f"linha {i:04} " + "x" * 100 for i in range(1980, 2000)]


def test_a_saida_de_erro_que_nao_e_utf8_vira_substituto() -> None:
    codigo = "import sys\nsys.stderr.buffer.write(b'senha \\xff errada\\r\\n')\n"
    executor = ExecutorDoSistema()

    processo = executor.abrir(_python(codigo), AMBIENTE_DO_SISTEMA)
    processo.esperar()

    assert processo.erros == ["senha \ufffd errada"]


def test_encerrar_termina_o_processo_que_roda_e_poupa_o_que_saiu() -> None:
    executor = ExecutorDoSistema()
    terminado = executor.abrir(_python("pass"), AMBIENTE_DO_SISTEMA)
    terminado.esperar()
    processo = executor.abrir(_python(DORMINHOCO), AMBIENTE_DO_SISTEMA, entrada=True, saida=True)
    assert processo.saida is not None
    assert processo.saida.readline().strip() == b"pronto"
    assert executor.vivos == [processo]

    executor.encerrar_todos()

    assert terminado.codigo == 0
    assert processo.codigo not in (None, 0)
    assert processo.entrada is not None
    assert processo.entrada.closed
    assert executor.vivos == []


def test_encerrar_mata_quem_ignora_o_termino_depois_do_prazo() -> None:
    popen = _PopenTeimoso()
    processo = ProcessoDoSistema(cast("subprocess.Popen[bytes]", popen), ("teimoso",))

    processo.encerrar(prazo=0)

    assert popen.chamadas == ["terminate", "wait(0)", "kill", "wait(None)"]
    assert processo.codigo == -9


def test_encerrar_todos_comeca_pelo_mais_novo_com_o_prazo_que_cabe_no_agendador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # O ``docker stop`` mata o contêiner depois de 10 s: com um prazo maior, o diretório da
    # execução ficaria sem apagar. O mais novo sai primeiro: ele lê a saída do anterior.
    encerrados: list[tuple[str, float]] = []

    def encerrar(processo: ProcessoDoSistema, prazo: float) -> None:
        encerrados.append((processo.argumentos[0], prazo))

    monkeypatch.setattr(subprocess, "Popen", lambda *_, **__: _PopenTeimoso())
    monkeypatch.setattr(ProcessoDoSistema, "encerrar", encerrar)
    executor = ExecutorDoSistema()
    executor.abrir(["pg_dump"], {})
    executor.abrir(["age"], {})

    executor.encerrar_todos()

    assert encerrados == [("age", 5.0), ("pg_dump", 5.0)]


# ---------------------------------------------------------------------------
# Pipe fechado
# ---------------------------------------------------------------------------


# Sai sem ler a entrada, depois de avisar pela saída.
QUE_NAO_LE = "print('fim', flush=True)\n"


@pytest.mark.parametrize("tipo", ["sistema", "falso"])
def test_escrever_para_quem_saiu_sem_ler_e_pipe_fechado(tipo: str) -> None:
    executor: processos.Executor
    if tipo == "sistema":
        executor = ExecutorDoSistema()
    else:
        falso = ExecutorFalso()
        falso.programar(Path(sys.executable).name, Programa(saida=b"fim\n", recusa_entrada=True))
        executor = falso

    processo = executor.abrir(_python(QUE_NAO_LE), AMBIENTE_DO_SISTEMA, entrada=True, saida=True)
    assert processo.saida is not None
    assert processo.entrada is not None
    # A saída chega ao fim: o filho saiu, e o lado de leitura da entrada fechou com ele.
    assert processo.saida.read().strip() == b"fim"

    with pytest.raises(OSError) as erro:
        processo.entrada.write(b"x" * (1024 * 1024))

    assert processos.pipe_fechado(erro.value)
    assert processo.esperar() == 0


def test_esperar_quem_saiu_sem_ler_descarta_o_que_ficou_no_buffer() -> None:
    executor = ExecutorDoSistema()
    processo = executor.abrir(_python(QUE_NAO_LE), AMBIENTE_DO_SISTEMA, entrada=True, saida=True)
    assert processo.saida is not None
    assert processo.entrada is not None
    assert processo.saida.read().strip() == b"fim"
    # Cabe no buffer: a escrita não chega ao pipe, e só o ``close`` do ``esperar`` a tenta.
    processo.entrada.write(b"resto")

    assert processo.esperar() == 0
    assert processo.entrada.closed


@pytest.mark.parametrize(
    ("erro", "fechado"),
    [
        (BrokenPipeError(errno.EPIPE, "Broken pipe"), True),
        (OSError(errno.EINVAL, "Invalid argument"), True),
        (OSError(errno.ENOSPC, "No space left on device"), False),
    ],
    ids=["epipe", "einval-do-windows", "controle-disco-cheio"],
)
def test_pipe_fechado_reconhece_so_os_erros_do_pipe(erro: OSError, fechado: bool) -> None:
    assert processos.pipe_fechado(erro) is fechado


def test_rodar_quem_recusa_a_entrada_falha_pelo_codigo() -> None:
    falso = ExecutorFalso()
    falso.programar(
        "age", Programa(codigo=1, erros=("age: error: chave torta",), recusa_entrada=True)
    )

    with pytest.raises(processos.FalhaNaEtapa) as falha:
        processos.rodar(falso, ["age"], {}, etapa="configuração", entrada=b"dados")

    assert falha.value.etapa == "configuração"
    assert falha.value.mensagem == "o age saiu com o código 1\nage: error: chave torta"


def test_rodar_devolve_a_saida_de_quem_sai_com_0() -> None:
    falso = ExecutorFalso()
    falso.programar("psql", Programa(saida=b"170006\n"))

    assert processos.rodar(falso, ["psql"], {}, etapa="origem") == b"170006\n"
    (psql,) = falso.de("psql")
    assert psql.entrada is None


# ---------------------------------------------------------------------------
# Código do pacote
# ---------------------------------------------------------------------------


def test_so_processos_importa_subprocess_e_nenhuma_chamada_usa_shell() -> None:
    importam: set[str] = set()
    shell: list[tuple[str, object]] = []
    for arquivo in sorted(PACOTE.glob("*.py")):
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
        for no in ast.walk(arvore):
            if isinstance(no, ast.Import) and any(a.name == "subprocess" for a in no.names):
                importam.add(arquivo.name)
            if isinstance(no, ast.ImportFrom) and no.module == "subprocess":
                importam.add(arquivo.name)
            if isinstance(no, ast.keyword) and no.arg == "shell":
                valor = no.value.value if isinstance(no.value, ast.Constant) else no.value
                shell.append((arquivo.name, valor))

    assert importam == {"processos.py"}
    # Controle: a chamada do executor existe e diz ``shell=False`` por extenso.
    assert shell == [("processos.py", False)]
