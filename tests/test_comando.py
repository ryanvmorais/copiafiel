"""
Testes da linha de comando (``python -m copiafiel``).

Os testes chamam ``main`` com a lista de argumentos e leem a saída pelo ``capsys``: nenhum processo
é criado, e nada toca rede nem disco.
"""

from __future__ import annotations

import pytest

from copiafiel import __version__
from copiafiel.__main__ import main


def test_version_mostra_o_nome_e_a_versao(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as saida:
        main(["--version"])

    assert saida.value.code == 0
    assert capsys.readouterr().out == f"copiafiel {__version__}\n"


def test_sem_argumento_mostra_o_uso_e_falha(capsys: pytest.CaptureFixture[str]) -> None:
    # Num agendador, uma chamada incompleta tem de aparecer como falha, nunca como backup feito.
    assert main([]) == 2
    assert capsys.readouterr().err.startswith("usage: copiafiel")
