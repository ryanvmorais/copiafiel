"""
O log da execução, com a máscara de segredos.

Cada evento vira uma linha ``[etapa] mensagem``: o andamento vai para a saída padrão, e a falha
para a saída de erro, onde o agendador a destaca. Antes de escrever, cada segredo da
configuração (e a forma percent-codificada dele, que é como a senha aparece na URL) vira
``***``. A saída de erro das ferramentas passa pela mesma máscara antes de entrar no log.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from typing import TextIO
from urllib.parse import quote, quote_plus

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# O que fica no lugar de cada segredo.
MASCARA = "***"


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------


class Registro:
    """Escreve as linhas do log, mascarando os segredos."""

    def __init__(self, segredos: Iterable[str] = ()) -> None:
        """
        Guarda as formas de cada segredo que o log precisa esconder.

        Args:
            segredos (Iterable[str]): os valores que nunca aparecem no log.
        """
        formas: set[str] = set()
        for segredo in segredos:
            formas.update((segredo, quote(segredo, safe=""), quote_plus(segredo, safe="")))
        # O mais longo primeiro: um segredo que contém outro sai inteiro, sem sobrar um pedaço.
        self._formas = sorted((forma for forma in formas if forma), key=len, reverse=True)

    def mascarar(self, texto: str) -> str:
        """
        Troca cada forma de cada segredo por ``***``.

        Args:
            texto (str): o texto a escrever.

        Returns:
            str: o texto sem nenhum segredo.
        """
        for forma in self._formas:
            texto = texto.replace(forma, MASCARA)
        return texto

    def info(self, etapa: str, mensagem: str) -> None:
        """
        Escreve o andamento na saída padrão.

        Args:
            etapa (str): a etapa da execução, como ``dump`` ou ``envio``.
            mensagem (str): o que aconteceu; cada linha ganha o prefixo da etapa.
        """
        self._escrever(sys.stdout, etapa, mensagem)

    def falha(self, etapa: str, mensagem: str) -> None:
        """
        Escreve a falha na saída de erro.

        Args:
            etapa (str): a etapa em que a execução falhou.
            mensagem (str): o que falhou; cada linha ganha o prefixo da etapa.
        """
        self._escrever(sys.stderr, etapa, mensagem)

    def _escrever(self, destino: TextIO, etapa: str, mensagem: str) -> None:
        """
        Mascara e escreve uma linha por linha da mensagem.

        Args:
            destino (TextIO): a saída padrão ou a de erro.
            etapa (str): o prefixo de cada linha.
            mensagem (str): o texto, com uma ou mais linhas.
        """
        # A máscara vem antes da quebra em linhas: um segredo nunca é cortado ao meio por ela.
        linhas = self.mascarar(mensagem).split("\n")
        for linha in linhas:
            destino.write(f"[{etapa}] {linha}\n")
        destino.flush()


def numero(valor: int) -> str:
    """
    Escreve um inteiro com o ponto separando os milhares, como o log mostra os totais.

    Args:
        valor (int): o número.

    Returns:
        str: como ``1.284.211.712``.
    """
    return f"{valor:,}".replace(",", ".")
