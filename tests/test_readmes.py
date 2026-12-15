"""
Testes que mantêm o README em inglês com a mesma forma do README em português.

O ``README.en.md`` é tradução, e tradução deriva: uma seção acrescentada ao ``README.md`` que
ninguém levou ao inglês deixa quem lê essa versão com um retrato antigo do projeto.
Os testes comparam estrutura, nunca texto: a sequência dos títulos, o número de linhas de cada
tabela, o link de troca de idioma e os arquivos do repositório para onde os links relativos
apontam. A exceção é o bloco de recuperação, que é código e não tradução: o teste de ponta a
ponta roda o do ``README.md``, e o do ``README.en.md`` precisa ser idêntico.
Isolamento: só os dois READMEs e a existência dos arquivos que eles linkam são lidos. Sem um dos
dois, os testes falham com o nome do que falta.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from recuperacao import bloco_de_recuperacao

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta de testes.
_RAIZ = Path(__file__).resolve().parents[1]
# Os dois arquivos comparados.
_PORTUGUES = _RAIZ / "README.md"
_INGLES = _RAIZ / "README.en.md"

# O destino de um link ou imagem: em Markdown, o texto entre "](" e o fecha-parêntese; em HTML, o
# valor de `src` ou de `srcset`.
_DESTINO = re.compile(r"(?:\]\(|\bsrc(?:set)?=\")([^)\s\"]+)[)\"]")

# Um título ATX; a sequência de "#" é o nível.
_TITULO = re.compile(r"^(#{1,6}) ")


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _fora_dos_blocos(caminho: Path) -> list[str]:
    """
    Lê um arquivo Markdown e descarta as linhas dentro de blocos de código cercados.

    Args:
        caminho (Path): O arquivo Markdown.

    Returns:
        list[str]: As linhas restantes, para que um comentário ``#`` de shell não vire título.
    """
    mantidas: list[str] = []
    cercado = False
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if linha.lstrip().startswith("```"):
            cercado = not cercado
        elif not cercado:
            mantidas.append(linha)
    return mantidas


def _niveis(caminho: Path) -> list[int]:
    """
    Lista os níveis dos títulos de um README, em ordem.

    Args:
        caminho (Path): O arquivo Markdown.

    Returns:
        list[int]: Um nível (1 a 6) por título.
    """
    achados = (_TITULO.match(linha) for linha in _fora_dos_blocos(caminho))
    return [len(m.group(1)) for m in achados if m]


def _linhas_das_tabelas(caminho: Path) -> list[int]:
    """
    Conta as linhas de cada tabela de um README, em ordem.

    Args:
        caminho (Path): O arquivo Markdown.

    Returns:
        list[int]: Por tabela, o número de linhas com ``|`` no início, cabeçalho e separador
        incluídos; uma linha de outro tipo fecha a tabela.
    """
    contagens: list[int] = []
    dentro = False
    for linha in _fora_dos_blocos(caminho):
        if linha.startswith("|"):
            if not dentro:
                contagens.append(0)
                dentro = True
            contagens[-1] += 1
        else:
            dentro = False
    return contagens


def _links_relativos(caminho: Path) -> list[str]:
    """
    Lista os destinos de link que apontam para dentro do repositório.

    Args:
        caminho (Path): O arquivo Markdown.

    Returns:
        list[str]: Os destinos sem esquema nem âncora pura, como aparecem no texto.
    """
    texto = caminho.read_text(encoding="utf-8")
    return [d for d in _DESTINO.findall(texto) if not d.startswith(("https://", "http://", "#"))]


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------


def test_os_dois_readmes_existem() -> None:
    # Um README renomeado falha aqui pelo nome, em vez de pular os testes abaixo em silêncio.
    assert [c.name for c in (_PORTUGUES, _INGLES) if not c.is_file()] == []


def test_os_dois_readmes_tem_os_mesmos_titulos_na_mesma_ordem() -> None:
    assert _niveis(_INGLES) == _niveis(_PORTUGUES)


def test_as_tabelas_tem_o_mesmo_numero_de_linhas_nos_dois_idiomas() -> None:
    # Uma variável ou um código de saída acrescentado só num idioma muda a contagem da tabela.
    portugues = _linhas_das_tabelas(_PORTUGUES)

    # Controle positivo: o README tem tabelas (variáveis, códigos de saída, provedores), e cada
    # uma tem ao menos o cabeçalho, o separador e uma linha.
    assert len(portugues) >= 3
    assert min(portugues) >= 3
    assert _linhas_das_tabelas(_INGLES) == portugues


def test_cada_readme_linka_o_outro_nas_primeiras_linhas() -> None:
    portugues = "\n".join(_fora_dos_blocos(_PORTUGUES)[:4])
    ingles = "\n".join(_fora_dos_blocos(_INGLES)[:4])

    assert "(README.en.md)" in portugues
    assert "(README.md)" in ingles


def test_o_bloco_de_recuperacao_e_o_mesmo_nos_dois_idiomas() -> None:
    portugues = bloco_de_recuperacao(_PORTUGUES.name)

    # Controle positivo: o bloco achado é o da recuperação, com as três ferramentas do roteiro.
    assert all(f"\n{x} " in f"\n{portugues}" for x in ("rclone", "age"))
    assert "pg_restore " in portugues
    assert bloco_de_recuperacao(_INGLES.name) == portugues


@pytest.mark.parametrize("caminho", [_PORTUGUES, _INGLES], ids=["portugues", "ingles"])
def test_os_links_relativos_apontam_para_arquivos_que_existem(caminho: Path) -> None:
    relativos = _links_relativos(caminho)

    faltando = [d for d in relativos if not (_RAIZ / d.split("#")[0]).exists()]

    # Controle positivo: o README tem links relativos, então "nenhum faltando" quer dizer algo.
    assert relativos
    assert faltando == []
