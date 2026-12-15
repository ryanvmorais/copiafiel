"""
Hook SessionStart: diagnóstico leve do ambiente, sem bloquear.

Ao abrir uma sessão do Claude Code, avisa no stdout (que o Claude Code injeta como contexto) o que
falta para o portão de qualidade rodar: o ``.venv`` do ``uv sync`` e o pre-commit versionado
ativo. Nunca falha a abertura da sessão: qualquer erro é silenciado.

Os avisos são ASCII de propósito: o hook roda com o ``python3`` do sistema, cujo stdout no
Windows usa a página de código local, e um acento chegaria trocado.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from projeto import RAIZ, python_do_venv

# ---------------------------------------------------------------------------
# Verificações
# ---------------------------------------------------------------------------


def hooks_do_git(raiz: Path) -> str:
    """
    Lê a pasta de hooks que o Git usa no clone.

    Args:
        raiz (Path): a raiz do projeto.

    Returns:
        str: o valor de ``core.hooksPath``, ou ``""`` se não houver (ou se o Git falhar).
    """
    try:
        # Lista de argumentos, sem shell; o `git` vem do PATH, como em qualquer clone.
        resultado = subprocess.run(
            ["git", "config", "--get", "core.hooksPath"],  # noqa: S607
            cwd=raiz,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    return resultado.stdout.strip()


def avisos(raiz: Path = RAIZ) -> list[str]:
    """
    Junta os avisos do ambiente.

    Args:
        raiz (Path): a raiz do projeto.

    Returns:
        list[str]: um aviso por problema; vazia com o ambiente em dia.
    """
    encontrados: list[str] = []
    if python_do_venv(raiz) is None:
        encontrados.append("[.venv] ausente - rode: uv sync")
    if hooks_do_git(raiz) != ".githooks":
        encontrados.append(
            "[pre-commit] inativo neste clone - rode: git config core.hooksPath .githooks"
        )
    return encontrados


# ---------------------------------------------------------------------------
# Hook
# ---------------------------------------------------------------------------


def main() -> None:
    """Escreve os avisos no stdout; nunca falha."""
    try:
        encontrados = avisos()
    except Exception:  # qualquer erro: um diagnóstico nunca impede a sessão de abrir
        return
    if encontrados:
        linhas = "\n".join(f"- {aviso}" for aviso in encontrados)
        sys.stdout.write(f"Diagnostico do ambiente (copiafiel):\n{linhas}\n")


if __name__ == "__main__":
    main()
