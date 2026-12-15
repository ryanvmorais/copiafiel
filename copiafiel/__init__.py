"""
Cópia Fiel: backup do Postgres cifrado com age, enviado para um armazenamento compatível com S3.

O pacote usa só a biblioteca padrão do Python e orquestra as ferramentas da imagem (``pg_dump``,
``pg_restore``, ``age`` e ``rclone``) por ``subprocess``.
"""

from __future__ import annotations

# A imagem roda o pacote sem instalá-lo, então a versão não pode vir dos metadados de instalação.
# É a mesma do ``pyproject.toml``, e um teste confere.
__version__ = "1.0.0.dev0"

__all__ = ["__version__"]
