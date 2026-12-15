"""
Hook Stop: valida o projeto com ruff e mypy quando o agente termina um turno.

Usa o Python do ``.venv``. Em falha, escreve os erros no stderr e sai com código 2: o Claude Code
os devolve ao agente, que corrige antes de encerrar. O pytest fica de fora de propósito: pode
estar vermelho no meio de uma mudança, e o portão completo é o do pre-commit e do CI.

Decisões de robustez:

- Só valida quando há ``.py`` mudado (pelo ``git status``).
- Sem o ``.venv``, não bloqueia: problema de ambiente não trava o agente.
- Respeita ``stop_hook_active``: na segunda tentativa, só avisa e libera, para não entrar em laço.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from projeto import RAIZ, python_do_venv

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# O código que faz o Claude Code devolver o stderr ao agente, em vez de encerrar o turno.
_DEVOLVER = 2


# ---------------------------------------------------------------------------
# Verificações
# ---------------------------------------------------------------------------


def ha_python_mudado(status: str) -> bool:
    """
    Diz se o ``git status --porcelain`` lista algum ``.py`` mudado ou novo.

    Args:
        status (str): o texto que o ``git status --porcelain`` escreveu.

    Returns:
        bool: ``True`` se uma das linhas for de um ``.py``.
    """
    # Cada linha é "XY caminho"; no renomeado, "XY antigo -> novo".
    return any(linha[3:].strip().endswith(".py") for linha in status.splitlines())


def _rodar(argumentos: list[str]) -> subprocess.CompletedProcess[str]:
    """
    Roda um comando na raiz do projeto e captura o que ele escreve.

    Args:
        argumentos (list[str]): o comando e os argumentos.

    Returns:
        subprocess.CompletedProcess[str]: o processo terminado.
    """
    # Lista de argumentos, sem shell: nada do evento entra no comando.
    return subprocess.run(  # noqa: S603
        argumentos, cwd=RAIZ, capture_output=True, text=True, check=False
    )


def problemas(python: Path) -> list[str]:
    """
    Roda o ruff e o mypy com a configuração do ``pyproject.toml``.

    Args:
        python (Path): o Python do ``.venv``.

    Returns:
        list[str]: o relatório de cada ferramenta que falhou; vazia com tudo verde.
    """
    encontrados: list[str] = []
    for nome, argumentos in (("RUFF", ["ruff", "check", "."]), ("MYPY", ["mypy"])):
        resultado = _rodar([str(python), "-m", *argumentos])
        if resultado.returncode != 0:
            encontrados.append(f"{nome}:\n{resultado.stdout}{resultado.stderr}")
    return encontrados


# ---------------------------------------------------------------------------
# Hook
# ---------------------------------------------------------------------------


def main() -> None:
    """Valida o projeto e sai com 2 se o ruff ou o mypy falharem."""
    try:
        evento = json.load(sys.stdin)
    except ValueError:
        evento = {}

    python = python_do_venv()
    if python is None:
        return
    try:
        status = _rodar(["git", "status", "--porcelain"]).stdout
    except OSError:
        status = " M sem-git.py"  # sem o Git, valida por segurança
    if not ha_python_mudado(status):
        return

    relatorio = "\n\n".join(problemas(python))
    if not relatorio:
        return
    if evento.get("stop_hook_active"):
        sys.stderr.write(f"Aviso: o ruff ou o mypy ainda falham depois da correcao:\n\n{relatorio}")
        return
    sys.stderr.write(f"O ruff ou o mypy falharam. Corrija antes de encerrar:\n\n{relatorio}")
    sys.exit(_DEVOLVER)


if __name__ == "__main__":
    main()
