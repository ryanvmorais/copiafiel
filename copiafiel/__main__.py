"""
Linha de comando, na forma ``python -m copiafiel``.

``--version`` mostra a versão. Sem argumento, o comando mostra o uso e sai com código 2, o mesmo
do argumento errado: num agendador (cron), uma chamada incompleta aparece como falha, nunca como
backup feito.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from copiafiel import __version__

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# O código que o argparse usa no argumento errado.
_USO_ERRADO = 2


# ---------------------------------------------------------------------------
# Comando
# ---------------------------------------------------------------------------


def criar_parser() -> argparse.ArgumentParser:
    """
    Monta o parser da linha de comando.

    Returns:
        argparse.ArgumentParser: o parser, com ``--version``.
    """
    parser = argparse.ArgumentParser(
        prog="copiafiel",
        description="Backup do Postgres cifrado com age, enviado para um armazenamento S3.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """
    Lê os argumentos e roda o comando.

    Args:
        argv (Sequence[str] | None): os argumentos, sem o nome do programa; ``None`` lê os da
            linha de comando.

    Returns:
        int: o código de saída.
    """
    parser = criar_parser()
    parser.parse_args(argv)
    parser.print_usage(sys.stderr)
    return _USO_ERRADO


if __name__ == "__main__":
    sys.exit(main())
