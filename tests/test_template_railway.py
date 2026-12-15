"""
Testes que amarram a tabela de variáveis do README ao que o programa lê.

A tabela de variáveis é o contrato do template do Railway (spec 004, ADR-4): o formulário do
template pede as variáveis dela, com as mesmas obrigatórias. Os testes descobrem as variáveis pelo
comportamento do ``configuracao.ler`` (ADR-6): um ambiente que anota cada nome consultado diz o
que o programa lê, e tirar uma variável de cada vez diz se ela é obrigatória. O resultado é
comparado com a tabela dos dois READMEs.
Isolamento: ``ler`` recebe o ambiente como mapeamento, e nenhum teste muda o ambiente do
processo; dos arquivos, só os dois READMEs são lidos.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

from copiafiel.configuracao import AMBIENTE_MINIMO, ErroDeConfiguracao, ler

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta de testes.
_RAIZ = Path(__file__).resolve().parents[1]

# Por README: o título da seção da tabela e o valor da coluna de obrigatória que quer dizer "sim".
_TABELAS = {
    "README.md": ("### Variáveis de ambiente", "sim"),
    "README.en.md": ("### Environment variables", "yes"),
}

# As seis obrigatórias, escritas aqui (e não importadas): o controle positivo de que o ``ler``
# rodou até o fim com o ambiente anotado.
_OBRIGATORIAS = {
    "DATABASE_URL",
    "AGE_RECIPIENTS",
    "S3_ENDPOINT",
    "S3_BUCKET",
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
}


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


class _AmbienteAnotado(Mapping[str, str]):
    """
    Um ambiente que anota cada nome consultado.

    ``get``, ``[]`` e ``in`` passam pelo ``__getitem__``; percorrer o ambiente anota todos os
    nomes, porque copiar o ambiente inteiro também é ler cada variável dele.

    Attributes:
        consultados (set[str]): os nomes consultados, existentes ou não.
    """

    def __init__(self, valores: dict[str, str]) -> None:
        """
        Guarda os valores do ambiente.

        Args:
            valores (dict[str, str]): as variáveis do ambiente.
        """
        self._valores = valores
        self.consultados: set[str] = set()

    def __getitem__(self, nome: str) -> str:
        """
        Anota o nome e devolve o valor.

        Args:
            nome (str): a variável consultada.

        Returns:
            str: o valor da variável.
        """
        self.consultados.add(nome)
        return self._valores[nome]

    def __iter__(self) -> Iterator[str]:
        """
        Anota todos os nomes e os percorre.

        Returns:
            Iterator[str]: os nomes do ambiente.
        """
        self.consultados.update(self._valores)
        return iter(self._valores)

    def __len__(self) -> int:
        """
        Conta as variáveis.

        Returns:
            int: o número de variáveis do ambiente.
        """
        return len(self._valores)


def _ambiente_completo() -> dict[str, str]:
    """
    Monta um ambiente válido com todas as variáveis da tabela e outras que o programa não lê.

    Returns:
        dict[str, str]: o ambiente.
    """
    return {
        "DATABASE_URL": "postgresql://app:senha@db.exemplo:5432/railway?sslmode=require",
        "AGE_RECIPIENTS": "age1primeira",
        "S3_ENDPOINT": "https://conta.r2.cloudflarestorage.com",
        "S3_BUCKET": "backups",
        "S3_ACCESS_KEY_ID": "id-do-armazenamento",
        "S3_SECRET_ACCESS_KEY": "segredo-do-armazenamento",
        "S3_PREFIX": "producao/",
        "S3_REGION": "auto",
        "PATH": "/usr/bin",
        "HOME": "/var/lib/postgresql",
        "LANG": "en_US.utf8",
        "AWS_SECRET_ACCESS_KEY": "do-ambiente-do-programa",
        "PGPASSWORD": "do-ambiente-do-programa",
    }


def _variaveis_do_programa() -> dict[str, bool]:
    """
    Descobre as variáveis que o programa lê e quais delas são obrigatórias.

    Returns:
        dict[str, bool]: por variável consultada pelo ``ler`` (menos as do ambiente mínimo dos
        processos), se a leitura falha sem ela.
    """
    completo = _ambiente_completo()
    anotado = _AmbienteAnotado(completo)
    ler(anotado)
    variaveis: dict[str, bool] = {}
    for nome in sorted(anotado.consultados - set(AMBIENTE_MINIMO)):
        sem_ela = {chave: valor for chave, valor in completo.items() if chave != nome}
        try:
            ler(sem_ela)
        except ErroDeConfiguracao:
            variaveis[nome] = True
        else:
            variaveis[nome] = False
    return variaveis


def _variaveis_da_tabela(caminho: Path, titulo: str, sim: str) -> dict[str, bool]:
    """
    Lê a tabela de variáveis de um README.

    Args:
        caminho (Path): o README.
        titulo (str): o título da seção da tabela.
        sim (str): o valor da coluna de obrigatória que quer dizer "sim".

    Returns:
        dict[str, bool]: por variável da tabela, se a coluna diz que ela é obrigatória.
    """
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    inicio = linhas.index(titulo) + 1
    variaveis: dict[str, bool] = {}
    for linha in linhas[inicio:]:
        if linha.startswith("#"):
            break
        if linha.startswith("| `"):
            nome, obrigatoria = (celula.strip() for celula in linha.strip("|").split("|")[:2])
            variaveis[nome.strip("`")] = obrigatoria == sim
    return variaveis


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------


def test_o_ambiente_anotado_ve_as_seis_obrigatorias() -> None:
    assert {nome for nome, obrigatoria in _variaveis_do_programa().items() if obrigatoria} == (
        _OBRIGATORIAS
    )


@pytest.mark.parametrize("nome_do_arquivo", sorted(_TABELAS))
def test_a_tabela_de_variaveis_e_a_que_o_programa_le(nome_do_arquivo: str) -> None:
    titulo, sim = _TABELAS[nome_do_arquivo]

    tabela = _variaveis_da_tabela(_RAIZ / nome_do_arquivo, titulo, sim)

    assert tabela == _variaveis_do_programa()
