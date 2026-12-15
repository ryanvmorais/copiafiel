"""
O roteiro de recuperação do README, lido como texto.

O README traz, na seção de recuperação, o bloco que quem tem a chave privada roda (RF-11). O teste
de ponta a ponta executa esse bloco como está (ADR-15), e o teste dos READMEs confere que o bloco
é o mesmo nos dois idiomas; os dois o leem por aqui.
"""

from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta de testes.
RAIZ = Path(__file__).resolve().parents[1]

# O título da seção de recuperação em cada README.
TITULOS = {"README.md": "## Recuperar um backup", "README.en.md": "## Recover a backup"}


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------


def bloco_de_recuperacao(nome: str) -> str:
    """
    Extrai o primeiro bloco ``bash`` da seção de recuperação de um README.

    Args:
        nome (str): O arquivo, ``README.md`` ou ``README.en.md``.

    Returns:
        str: O conteúdo do bloco, terminado em quebra de linha.

    Raises:
        ValueError: A seção não existe, ou acaba antes de um bloco ``bash`` fechado.
    """
    titulo = TITULOS[nome]
    linhas = (RAIZ / nome).read_text(encoding="utf-8").splitlines()
    if titulo not in linhas:
        raise ValueError(f"{nome} não tem a seção {titulo!r}")
    inicio = linhas.index(titulo) + 1
    for posicao in range(inicio, len(linhas)):
        if linhas[posicao].startswith("## "):
            break
        if linhas[posicao] == "```bash" and "```" in linhas[posicao + 1 :]:
            fim = linhas.index("```", posicao + 1)
            return "\n".join(linhas[posicao + 1 : fim]) + "\n"
    raise ValueError(f"a seção {titulo!r} de {nome} não tem um bloco bash fechado")
