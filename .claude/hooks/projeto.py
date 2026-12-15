"""
Utilitário dos hooks do Claude Code: a raiz do projeto e o que é arquivo dela.

O agente também edita arquivo fora do repositório (um rascunho numa pasta temporária, outro
projeto aberto na mesma sessão). Os hooks que agem sobre o arquivo editado usam este módulo para
agir só no que é do projeto.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# <raiz>/.claude/hooks/projeto.py  ->  <raiz>
RAIZ = Path(__file__).resolve().parent.parent.parent


# ---------------------------------------------------------------------------
# Caminhos
# ---------------------------------------------------------------------------


def relativo_ao_projeto(caminho: str) -> str | None:
    """
    Dá o caminho de um arquivo em relação à raiz do projeto.

    Args:
        caminho (str): caminho absoluto do arquivo, como o Claude Code envia.

    Returns:
        str | None: o caminho relativo à raiz, com ``/``, ou ``None`` se o arquivo fica fora do
            projeto. A própria raiz (que não é arquivo) e o caminho relativo ou vazio também dão
            ``None``.
    """
    # Um caminho relativo dependeria da pasta em que o hook foi chamado.
    if not os.path.isabs(caminho):
        return None
    try:
        relativo = os.path.relpath(caminho, RAIZ)
    except ValueError:
        # No Windows, um arquivo em outra unidade de disco não tem caminho relativo.
        return None
    fora = relativo == os.pardir or relativo.startswith(os.pardir + os.sep)
    return None if relativo == os.curdir or fora else relativo.replace(os.sep, "/")


def python_do_venv(raiz: Path = RAIZ) -> Path | None:
    """
    Acha o Python do ``.venv`` que o ``uv sync`` cria, no Windows ou no Unix.

    Args:
        raiz (Path): a raiz do projeto.

    Returns:
        Path | None: o executável, ou ``None`` enquanto o ``.venv`` não existir.
    """
    for relativo in ("Scripts/python.exe", "bin/python"):
        candidato = raiz / ".venv" / relativo
        if candidato.exists():
            return candidato
    return None
