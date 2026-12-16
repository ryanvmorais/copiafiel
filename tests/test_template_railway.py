"""
Testes que amarram o caminho do template do Railway no README ao programa e às imagens.

A tabela de variáveis é o contrato do template do Railway (spec 004, ADR-4): o formulário do
template pede as variáveis dela, com as mesmas obrigatórias. Os testes descobrem as variáveis pelo
comportamento do ``configuracao.ler`` (ADR-6): um ambiente que anota cada nome consultado diz o
que o programa lê, e tirar uma variável de cada vez diz se ela é obrigatória. O resultado é
comparado com a tabela dos dois READMEs. O botão "Deploy on Railway" tem o formato do ADR-5 e o
mesmo endereço nos dois READMEs, e a imagem do caminho do template é uma ``pgNN`` que este
repositório constrói (RF-05, RF-08).
Isolamento: ``ler`` recebe o ambiente como mapeamento, e nenhum teste muda o ambiente do
processo; dos arquivos, só os dois READMEs e a pasta ``docker/`` são lidos.
"""

from __future__ import annotations

import re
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

# Por README: o título da subseção do caminho do template no início rápido.
_SECOES_DO_TEMPLATE = {
    "README.md": "### No Railway, pelo template",
    "README.en.md": "### On Railway, with the template",
}

# O botão do ADR-5: a imagem oficial do Railway, com o link do template entre os parênteses.
_BOTAO = re.compile(
    r"\[!\[Deploy on Railway\]\(https://railway\.com/button\.svg\)\]\((?P<endereco>[^)\s]+)\)"
)

# O endereço do ADR-5: o código do template e a campanha ``copiafiel``.
_ENDERECO = re.compile(
    r"https://railway\.com/new/template/[a-z0-9-]+"
    r"\?utm_medium=integration&utm_source=button&utm_campaign=copiafiel"
)

# A imagem publicada citada no README, com a tag.
_IMAGEM = re.compile(r"ghcr\.io/ryanvmorais/copiafiel:(?P<tag>[\w.-]+)")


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


def _secao(caminho: Path, titulo: str) -> str:
    """
    Lê uma subseção de um README, do título até o título seguinte.

    Args:
        caminho (Path): o README.
        titulo (str): o título da subseção, com os ``#``.

    Returns:
        str: as linhas da subseção, sem o título.
    """
    linhas = caminho.read_text(encoding="utf-8").splitlines()
    inicio = linhas.index(titulo) + 1
    fim = next(
        (posicao for posicao in range(inicio, len(linhas)) if linhas[posicao].startswith("#")),
        len(linhas),
    )
    return "\n".join(linhas[inicio:fim])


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


def test_os_dois_readmes_tem_um_botao_com_o_mesmo_endereco_do_template() -> None:
    enderecos = {
        nome: [botao["endereco"] for botao in _BOTAO.finditer((_RAIZ / nome).read_text("utf-8"))]
        for nome in sorted(_SECOES_DO_TEMPLATE)
    }

    assert all(len(lista) == 1 for lista in enderecos.values()), enderecos
    assert all(_ENDERECO.fullmatch(lista[0]) for lista in enderecos.values()), enderecos
    assert enderecos["README.md"] == enderecos["README.en.md"]
    # O único botão de cada README fica no caminho do template do início rápido (RF-05).
    for nome, titulo in _SECOES_DO_TEMPLATE.items():
        assert _BOTAO.search(_secao(_RAIZ / nome, titulo)), (
            f"o botão está fora da subseção em {nome}"
        )


@pytest.mark.parametrize("nome_do_arquivo", sorted(_SECOES_DO_TEMPLATE))
def test_a_imagem_do_caminho_do_template_e_uma_pgnn_que_o_repositorio_constroi(
    nome_do_arquivo: str,
) -> None:
    secao = _secao(_RAIZ / nome_do_arquivo, _SECOES_DO_TEMPLATE[nome_do_arquivo])

    tags = [imagem["tag"] for imagem in _IMAGEM.finditer(secao)]

    # Controle positivo: a subseção cita a imagem, então o teste olhou o caminho do template.
    assert tags, f"a subseção do template em {nome_do_arquivo} não cita a imagem"
    for tag in tags:
        major = re.fullmatch(r"pg(\d{2})", tag)
        assert major, f"{tag!r} não é uma tag pgNN"
        assert (_RAIZ / "docker" / f"pg{major[1]}" / "Dockerfile").is_file(), tag
