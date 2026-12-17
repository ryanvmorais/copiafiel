"""
Testes que mantêm as cópias da marca iguais ao logo oficial.

A marca é o molde e a peça: dois ``<path>``, o molde em ardósia e a peça no verde da prova. Ela
vive no SVG oficial, no SVG do título dos dois READMEs e na fonte HTML da imagem social; sem este
teste, uma cópia muda e as outras envelhecem sem ninguém ver. Os dois SVGs também não podem usar
``mask``, ``clipPath``, ``<text>`` nem script, que algumas CSPs e leitores não aceitam.
Isolamento: só os arquivos de texto do repositório são lidos; o PNG da imagem social, gerado da
fonte HTML, não é conferido aqui.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta de testes.
_RAIZ = Path(__file__).resolve().parents[1]
_IMAGENS = _RAIZ / "docs" / "images"
_LOGO = _IMAGENS / "copiafiel-postgres-backup-logo.svg"
# O mesmo desenho, com a folga que o sobe no título do README.
_LOGO_DO_TITULO = _IMAGENS / "copiafiel-postgres-backup-title-logo.svg"
_LOGOS = [_LOGO, _LOGO_DO_TITULO]
_SOCIAL = _IMAGENS / "copiafiel-postgres-backup-social-preview.html"
_READMES = [_RAIZ / "README.md", _RAIZ / "README.en.md"]

# A marca aprovada, na grade de 24: a cor e o desenho de cada parte, na ordem do arquivo.
_MARCA = [
    ("#697991", "M2 5H10V8.5A3.5 3.5 0 0 0 10 15.5V19H2Z"),
    ("#138b3f", "M22 5V19H15V15.5A3.5 3.5 0 0 1 15 8.5V5Z"),
]

# Um <path> com `fill` e `d`, nessa ordem, como o logo e a imagem social escrevem.
_PATH = re.compile(r'<path fill="(#[0-9a-f]{6})"[^>]*\bd="([^"]+)"')


# ---------------------------------------------------------------------------
# Logo oficial e logo do título
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("caminho", _LOGOS, ids=lambda caminho: caminho.name)
def test_o_logo_tem_o_molde_e_a_peca_nas_cores_aprovadas(caminho: Path) -> None:
    svg = caminho.read_text(encoding="utf-8")

    assert _PATH.findall(svg) == _MARCA
    assert svg.count("<path") == len(_MARCA)


def test_o_viewbox_do_logo_oficial_e_rente_ao_desenho() -> None:
    # O card do marketplace do Railway usa este arquivo: uma folga deslocaria o ícone.
    svg = _LOGO.read_text(encoding="utf-8")

    assert 'viewBox="2 5 20 14"' in svg


def test_o_logo_do_titulo_tem_so_a_folga_que_o_sobe() -> None:
    # O GitHub centra a imagem na linha. A folga embaixo sobe o desenho até o topo do "l" do nome,
    # na largura que os READMEs usam.
    svg = _LOGO_DO_TITULO.read_text(encoding="utf-8")

    assert 'viewBox="2 5 20 15.75"' in svg


@pytest.mark.parametrize("caminho", _LOGOS, ids=lambda caminho: caminho.name)
def test_o_logo_tem_texto_alternativo_e_nada_que_uma_csp_recuse(caminho: Path) -> None:
    svg = caminho.read_text(encoding="utf-8")

    assert 'role="img"' in svg
    assert re.search(r'aria-label="[^"]+"', svg)
    assert "<title>Cópia Fiel</title>" in svg
    assert not re.search(r"<(mask|clipPath|text|script|style)\b", svg, re.IGNORECASE)


# ---------------------------------------------------------------------------
# Cópias
# ---------------------------------------------------------------------------


def test_a_imagem_social_usa_a_marca_do_logo_oficial() -> None:
    html = _SOCIAL.read_text(encoding="utf-8")

    assert _PATH.findall(html) == _MARCA


@pytest.mark.parametrize("caminho", _READMES, ids=lambda caminho: caminho.name)
def test_o_titulo_do_readme_mostra_o_logo_do_titulo(caminho: Path) -> None:
    titulo = caminho.read_text(encoding="utf-8").split("\n", 1)[0]

    assert titulo.startswith("# <img ")
    assert f'src="docs/images/{_LOGO_DO_TITULO.name}" width="40"' in titulo
    assert titulo.endswith("> Cópia Fiel")
