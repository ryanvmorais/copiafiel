"""
Linha de comando, na forma ``python -m copiafiel``.

``--version`` mostra a versão, e ``backup`` roda o backup com a configuração das variáveis de
ambiente. Sem argumento, o comando mostra o uso e sai com código 2, o mesmo do argumento errado:
num agendador (cron), uma chamada incompleta aparece como falha, nunca como backup feito.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from copiafiel import __version__
from copiafiel.configuracao import ErroDeConfiguracao, ler
from copiafiel.registro import Registro

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# Falha sem arquivo enviado: configuração, major, dump, cifra, envio ou interrupção.
_FALHA = 1

# O código que o argparse usa no argumento errado.
_USO_ERRADO = 2


# ---------------------------------------------------------------------------
# Comando
# ---------------------------------------------------------------------------


def criar_parser() -> argparse.ArgumentParser:
    """
    Monta o parser da linha de comando.

    Returns:
        argparse.ArgumentParser: o parser, com ``--version`` e o subcomando ``backup``.
    """
    parser = argparse.ArgumentParser(
        prog="copiafiel",
        description="Backup do Postgres cifrado com age, enviado para um armazenamento S3.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subcomandos = parser.add_subparsers(dest="comando", title="subcomandos")
    # Sem argumentos próprios: a configuração vem só das variáveis de ambiente, para que a senha
    # nunca apareça na lista de processos nem no histórico do agendador.
    subcomandos.add_parser(
        "backup",
        help="faz o backup com a configuração das variáveis de ambiente",
        description="Faz o backup com a configuração das variáveis de ambiente.",
    )
    return parser


def executar_backup() -> int:
    """
    Lê a configuração e roda o backup.

    Returns:
        int: o código de saída.
    """
    try:
        configuracao = ler(os.environ)
    except ErroDeConfiguracao as erro:
        Registro().falha("configuração", str(erro))
        return _FALHA
    registro = Registro(configuracao.segredos())
    registro.falha("backup", "o backup ainda não está implementado")
    return _FALHA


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
    argumentos = parser.parse_args(argv)
    if argumentos.comando == "backup":
        return executar_backup()
    parser.print_usage(sys.stderr)
    return _USO_ERRADO


if __name__ == "__main__":
    sys.exit(main())
