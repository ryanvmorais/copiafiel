"""
Cópia Fiel: backup do Postgres cifrado com age, enviado para um armazenamento compatível com S3.

O pacote usa só a biblioteca padrão do Python. Está em construção: hoje tem a linha de comando,
com ``--version`` e o subcomando ``backup``, que lê e valida a configuração.
"""

from __future__ import annotations

# O pacote roda sem ser instalado, então a versão não pode vir dos metadados de instalação.
# É a mesma do ``pyproject.toml``, e um teste confere.
__version__ = "1.0.0.dev0"

__all__ = ["__version__"]
