"""
Testes do log e da máscara de segredos (``copiafiel/registro.py``).

O log é lido pelo ``capsys``. A senha dos testes tem as três formas (crua, percent-codificada e
com ``+`` no lugar do espaço) diferentes entre si: um caso por forma prova que cada uma é mascarada.
"""

from __future__ import annotations

import pytest

from copiafiel.registro import Registro

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

SENHA = "p@ss w/ç%"


# ---------------------------------------------------------------------------
# Máscara
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "forma",
    [
        "p@ss w/ç%",  # crua, como o programa a usa
        "p%40ss%20w%2F%C3%A7%25",  # percent-codificada, como a URL a traz
        "p%40ss+w%2F%C3%A7%25",  # com ``+`` no lugar do espaço, como num formulário
    ],
)
def test_cada_forma_do_segredo_e_mascarada(forma: str, capsys: pytest.CaptureFixture[str]) -> None:
    Registro([SENHA]).falha("dump", f"erro: senha {forma} recusada")

    assert capsys.readouterr().err == "[dump] erro: senha *** recusada\n"


def test_o_segredo_com_quebra_de_linha_nao_e_cortado_ao_meio(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Uma senha com ``%0A`` na URL: mascarar linha por linha deixaria as duas metades no log.
    Registro(["pri\nmeira"]).falha("dump", "erro: senha pri\nmeira recusada")

    assert capsys.readouterr().err == "[dump] erro: senha *** recusada\n"


def test_o_segredo_que_contem_outro_sai_inteiro() -> None:
    registro = Registro(["abc", "xabcx"])

    assert registro.mascarar("xabcx e abc") == "*** e ***"


def test_o_segredo_vazio_nao_mascara_nada() -> None:
    registro = Registro(["", "abc"])

    assert registro.mascarar("texto com abc") == "texto com ***"


def test_sem_segredo_o_texto_passa_igual() -> None:
    assert Registro().mascarar("[origem] servidor 17.6") == "[origem] servidor 17.6"


# ---------------------------------------------------------------------------
# Linhas
# ---------------------------------------------------------------------------


def test_o_andamento_vai_para_a_saida_padrao(capsys: pytest.CaptureFixture[str]) -> None:
    Registro().info("origem", "servidor 17.6, imagem pg17")

    capturado = capsys.readouterr()
    assert (capturado.out, capturado.err) == ("[origem] servidor 17.6, imagem pg17\n", "")


def test_a_falha_vai_para_a_saida_de_erro(capsys: pytest.CaptureFixture[str]) -> None:
    Registro().falha("envio", "o arquivo não chegou ao bucket")

    capturado = capsys.readouterr()
    assert (capturado.out, capturado.err) == ("", "[envio] o arquivo não chegou ao bucket\n")


def test_cada_linha_da_mensagem_ganha_a_etapa(capsys: pytest.CaptureFixture[str]) -> None:
    Registro([SENHA]).falha("prova", f"pg_restore: erro\nsenha {SENHA}\nfim")

    assert capsys.readouterr().err == "[prova] pg_restore: erro\n[prova] senha ***\n[prova] fim\n"
