"""
Testes que mantêm a versão do pacote igual à do ``pyproject.toml``.

A imagem roda o pacote sem instalá-lo, então a versão é escrita duas vezes. O teste lê o
``pyproject.toml`` do repositório; nada toca rede.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from copiafiel import __version__

# A raiz do repositório, um nível acima da pasta de testes.
_RAIZ = Path(__file__).resolve().parents[1]


def test_versao_do_pacote_igual_a_do_pyproject() -> None:
    projeto = tomllib.loads((_RAIZ / "pyproject.toml").read_text(encoding="utf-8"))

    assert __version__ == projeto["project"]["version"]
