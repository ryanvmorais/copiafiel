"""
Hook PostToolUse: formata o arquivo Python recém-editado.

Roda ``ruff check --fix`` e ``ruff format`` do ``.venv`` no ``.py`` editado. Enquanto o ``.venv``
não existir, não faz nada. Só formata arquivo do projeto: o de fora segue as regras do lugar dele.
Nunca bloqueia (sai sempre com 0).

O Claude Code envia o evento como JSON pelo stdin:
``{"tool_input": {"file_path": "/caminho/absoluto/arquivo.py"}}``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from projeto import python_do_venv, relativo_ao_projeto

# ---------------------------------------------------------------------------
# Formatação
# ---------------------------------------------------------------------------


def formatar(arquivo: Path) -> None:
    """
    Corrige o que o ruff corrige sozinho e formata o arquivo.

    Args:
        arquivo (Path): o ``.py`` editado, dentro do projeto.
    """
    python = python_do_venv()
    if python is None:
        return
    for argumentos in (["check", "--fix", "--quiet"], ["format", "--quiet"]):
        # Lista de argumentos, sem shell: o caminho do arquivo nunca vira comando.
        subprocess.run(  # noqa: S603
            [str(python), "-m", "ruff", *argumentos, str(arquivo)],
            capture_output=True,
            check=False,
        )


def main() -> None:
    """Lê o evento no stdin e formata o arquivo, se for um ``.py`` do projeto."""
    try:
        evento = json.load(sys.stdin)
    except ValueError:
        return

    caminho = (evento.get("tool_input") or {}).get("file_path", "")
    if not caminho or relativo_ao_projeto(caminho) is None:
        return
    arquivo = Path(caminho)
    if arquivo.suffix.lower() == ".py" and arquivo.exists():
        formatar(arquivo)


if __name__ == "__main__":
    main()
