"""
A configuração do backup, lida só das variáveis de ambiente.

``ler`` confere as variáveis, decompõe a ``DATABASE_URL`` e devolve uma ``Configuracao`` já
validada. Ela monta o ambiente de cada processo filho a partir de um ambiente mínimo, nunca do
herdado do programa: o ``age`` e o Postgres temporário não veem a senha do banco nem as chaves do
armazenamento, e nenhum segredo vai para a linha de comando.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# As variáveis sem as quais o backup não roda, na ordem em que a mensagem de falta as lista.
OBRIGATORIAS = (
    "DATABASE_URL",
    "AGE_RECIPIENTS",
    "S3_ENDPOINT",
    "S3_BUCKET",
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
)

# O que os processos filhos herdam do ambiente do programa: o mínimo para achar os executáveis,
# escrever com a codificação certa e ter um diretório temporário e um ``HOME``.
AMBIENTE_MINIMO = ("PATH", "LANG", "TMPDIR", "HOME")

# A região que o R2 espera; os outros provedores aceitam o valor ou o ignoram.
REGIAO_PADRAO = "auto"

# Os esquemas que a libpq aceita numa URL de conexão.
_ESQUEMAS = ("postgresql", "postgres")

# Os parâmetros da URL que a conexão repassa, com a variável da libpq de cada um. Um parâmetro
# fora da lista é recusado: repassado em silêncio, ele mudaria a conexão sem ninguém saber, e o
# ``sslpassword`` é um segredo que não pode ir para o ambiente de ninguém.
PARAMETROS_DA_URL = {
    "application_name": "PGAPPNAME",
    "channel_binding": "PGCHANNELBINDING",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "gssencmode": "PGGSSENCMODE",
    "options": "PGOPTIONS",
    "require_auth": "PGREQUIREAUTH",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "sslmode": "PGSSLMODE",
    "sslnegotiation": "PGSSLNEGOTIATION",
    "sslrootcert": "PGSSLROOTCERT",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
}

# A forma de um nome de parâmetro da libpq; o que foge dela não é citado na mensagem de erro.
_NOME_DE_PARAMETRO = re.compile(r"[a-z_]{1,40}")

# O sufixo do host dos endpoints do R2, que o rclone trata como provedor próprio.
_SUFIXO_R2 = "r2.cloudflarestorage.com"

# O usuário dono do Postgres temporário da prova de restauração, superusuário dele: só cria o
# papel da prova, o banco e as extensões, antes de qualquer conteúdo do dump.
USUARIO_TEMPORARIO = "copiafiel"

# O papel que restaura e conta, sem superusuário: o dump é conteúdo da origem, e o que ele executa
# na restauração fica dentro do banco, sem alcançar o sistema nem o ambiente do programa.
PAPEL_DA_PROVA = "restauracao"

# O banco do Postgres temporário onde o dump é restaurado. O nome é fixo: o ``pg_restore`` sem
# ``--create`` restaura em qualquer banco, e um nome fixo não colide com o ``postgres`` que o
# ``initdb`` cria nem precisa ser escapado.
BANCO_DA_PROVA = "prova"

# As chaves do age vêm separadas por espaço, vírgula ou quebra de linha.
_SEPARADOR_DE_CHAVES = re.compile(r"[\s,]+")

# O começo de toda chave privada do age (``AGE-SECRET-KEY-1``, ``AGE-SECRET-KEY-PQ-1``,
# ``AGE-PLUGIN-``); a pública começa com ``age1``.
_PREFIXO_DE_CHAVE_PRIVADA = "AGE-"


# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------


class ErroDeConfiguracao(Exception):
    """Uma variável falta ou tem formato inválido; a mensagem nunca traz o valor."""


@dataclass(frozen=True)
class Conexao:
    """
    A ``DATABASE_URL`` decomposta.

    Attributes:
        host (str): o host do servidor.
        porta (int | None): a porta, ou ``None`` para a padrão da libpq.
        usuario (str): o usuário, decodificado; vazio quando a URL não traz.
        senha (str): a senha, decodificada; vazia quando a URL não traz.
        banco (str): o nome do banco, decodificado.
        parametros (dict[str, str]): os parâmetros da URL, como ``sslmode``.
    """

    host: str
    porta: int | None
    usuario: str
    senha: str
    banco: str
    parametros: dict[str, str]


@dataclass(frozen=True)
class Armazenamento:
    """
    O destino do envio.

    Attributes:
        endpoint (str): a URL do serviço compatível com S3.
        bucket (str): o bucket.
        chave_id (str): a chave de acesso.
        chave_secreta (str): a chave secreta.
        prefixo (str): o começo do nome de cada objeto; vazio por padrão.
        regiao (str): a região; ``auto`` por padrão.
        provedor (str): ``Cloudflare`` para o R2, ``Other`` para os demais.
    """

    endpoint: str
    bucket: str
    chave_id: str
    chave_secreta: str
    prefixo: str
    regiao: str
    provedor: str


@dataclass(frozen=True)
class Configuracao:
    """
    O que as variáveis dizem, já validado, e o ambiente de cada processo filho.

    Attributes:
        conexao (Conexao): o banco de origem.
        destinatarios (tuple[str, ...]): as chaves públicas do age.
        armazenamento (Armazenamento): o destino do envio.
        ambiente_base (dict[str, str]): as variáveis de ``AMBIENTE_MINIMO`` presentes no
            ambiente do programa, a base do ambiente de todo processo filho.
    """

    conexao: Conexao
    destinatarios: tuple[str, ...]
    armazenamento: Armazenamento
    ambiente_base: dict[str, str]

    def segredos(self) -> tuple[str, ...]:
        """
        Os valores que o log nunca mostra.

        Returns:
            tuple[str, ...]: a senha do banco e as duas chaves do armazenamento, sem os vazios.
        """
        valores = (
            self.conexao.senha,
            self.armazenamento.chave_id,
            self.armazenamento.chave_secreta,
        )
        return tuple(valor for valor in valores if valor)

    def ambiente_origem(self) -> dict[str, str]:
        """
        O ambiente do ``psql`` e do ``pg_dump`` que falam com a origem.

        Returns:
            dict[str, str]: a base, a conexão em variáveis da libpq e os parâmetros da URL.
        """
        conexao = self.conexao
        ambiente = dict(self.ambiente_base)
        ambiente["PGHOST"] = conexao.host
        if conexao.porta is not None:
            ambiente["PGPORT"] = str(conexao.porta)
        if conexao.usuario:
            ambiente["PGUSER"] = conexao.usuario
        if conexao.senha:
            ambiente["PGPASSWORD"] = conexao.senha
        ambiente["PGDATABASE"] = conexao.banco
        for nome, valor in conexao.parametros.items():
            ambiente[PARAMETROS_DA_URL[nome]] = valor
        return ambiente

    def ambiente_temporario(self, diretorio_do_socket: str) -> dict[str, str]:
        """
        O ambiente do ``initdb``, do ``pg_ctl``, do ``psql`` e do ``pg_restore`` do temporário.

        Args:
            diretorio_do_socket (str): o diretório onde o Postgres temporário abre o socket.

        Returns:
            dict[str, str]: a base e a conexão por socket, sem nenhum segredo.
        """
        ambiente = dict(self.ambiente_base)
        ambiente["PGHOST"] = diretorio_do_socket
        ambiente["PGUSER"] = USUARIO_TEMPORARIO
        ambiente["PGDATABASE"] = BANCO_DA_PROVA
        return ambiente

    def ambiente_age(self) -> dict[str, str]:
        """
        O ambiente do ``age``: as chaves públicas vão nos argumentos, e nada mais é preciso.

        Returns:
            dict[str, str]: só a base.
        """
        return dict(self.ambiente_base)

    def ambiente_rclone(self) -> dict[str, str]:
        """
        O ambiente do ``rclone``, com o remote ``destino`` definido só por variáveis.

        Returns:
            dict[str, str]: a base e o tipo, o provedor, as chaves, o endpoint e a região.
        """
        armazenamento = self.armazenamento
        ambiente = dict(self.ambiente_base)
        ambiente["RCLONE_CONFIG_DESTINO_TYPE"] = "s3"
        ambiente["RCLONE_CONFIG_DESTINO_PROVIDER"] = armazenamento.provedor
        ambiente["RCLONE_CONFIG_DESTINO_ACCESS_KEY_ID"] = armazenamento.chave_id
        ambiente["RCLONE_CONFIG_DESTINO_SECRET_ACCESS_KEY"] = armazenamento.chave_secreta
        ambiente["RCLONE_CONFIG_DESTINO_ENDPOINT"] = armazenamento.endpoint
        ambiente["RCLONE_CONFIG_DESTINO_REGION"] = armazenamento.regiao
        return ambiente


# ---------------------------------------------------------------------------
# Leitura
# ---------------------------------------------------------------------------


def ler(ambiente: Mapping[str, str]) -> Configuracao:
    """
    Lê e valida a configuração.

    Args:
        ambiente (Mapping[str, str]): as variáveis de ambiente do programa.

    Returns:
        Configuracao: a configuração validada.

    Raises:
        ErroDeConfiguracao: alguma variável obrigatória falta ou está vazia (a mensagem lista
            todas), ou uma delas tem formato inválido. A mensagem nunca traz um valor.
    """
    valores = {nome: ambiente.get(nome, "").strip() for nome in OBRIGATORIAS}
    faltam = [nome for nome, valor in valores.items() if not valor]
    if len(faltam) == 1:
        raise ErroDeConfiguracao(f"falta a variável de ambiente {faltam[0]}")
    if faltam:
        raise ErroDeConfiguracao(f"faltam as variáveis de ambiente {', '.join(faltam)}")

    destinatarios = tuple(filter(None, _SEPARADOR_DE_CHAVES.split(valores["AGE_RECIPIENTS"])))
    if not destinatarios:
        raise ErroDeConfiguracao("AGE_RECIPIENTS não traz nenhuma chave")
    for posicao, chave in enumerate(destinatarios, start=1):
        # O ``age`` repete na mensagem de erro o valor que recusa, e a máscara do log não conhece
        # a chave privada: ela é recusada aqui, e a mensagem diz só a posição.
        if chave.upper().startswith(_PREFIXO_DE_CHAVE_PRIVADA):
            raise ErroDeConfiguracao(
                f"a chave {posicao} de AGE_RECIPIENTS é uma chave privada do age; o backup só "
                "precisa da pública (age1...)"
            )

    endpoint = valores["S3_ENDPOINT"]
    armazenamento = Armazenamento(
        endpoint=endpoint,
        bucket=valores["S3_BUCKET"],
        chave_id=valores["S3_ACCESS_KEY_ID"],
        chave_secreta=valores["S3_SECRET_ACCESS_KEY"],
        prefixo=ambiente.get("S3_PREFIX", "").strip(),
        regiao=ambiente.get("S3_REGION", "").strip() or REGIAO_PADRAO,
        provedor=_provedor(endpoint),
    )
    return Configuracao(
        conexao=_decompor_url(valores["DATABASE_URL"]),
        destinatarios=destinatarios,
        armazenamento=armazenamento,
        ambiente_base={nome: ambiente[nome] for nome in AMBIENTE_MINIMO if nome in ambiente},
    )


def _decompor_url(url: str) -> Conexao:
    """
    Decompõe a ``DATABASE_URL``, decodificando usuário, senha e banco.

    Args:
        url (str): a URL, sem espaços nas pontas.

    Returns:
        Conexao: a conexão decomposta.

    Raises:
        ErroDeConfiguracao: a URL não tem a forma ``postgresql://usuario:senha@host:porta/banco``.
    """
    try:
        partes = urlsplit(url)
    except ValueError:
        # Um colchete de IPv6 aberto e não fechado: o erro do urllib não diz mais do que isso.
        raise ErroDeConfiguracao(
            "DATABASE_URL malformada: o host entre colchetes não fecha"
        ) from None
    if partes.scheme not in _ESQUEMAS:
        raise ErroDeConfiguracao("DATABASE_URL malformada: o esquema não é postgresql://")
    try:
        porta = partes.port
    except ValueError:
        raise ErroDeConfiguracao("DATABASE_URL malformada: a porta não é um número") from None
    if not partes.hostname:
        raise ErroDeConfiguracao("DATABASE_URL malformada: falta o host")
    banco = unquote(partes.path.removeprefix("/"))
    if not banco:
        raise ErroDeConfiguracao("DATABASE_URL malformada: falta o nome do banco")

    parametros: dict[str, str] = {}
    for trecho in filter(None, partes.query.split("&")):
        nome, _, valor = trecho.partition("=")
        nome = unquote(nome)
        if nome not in PARAMETROS_DA_URL:
            # O nome só aparece quando tem a forma de um nome: um trecho torto pode trazer valor.
            citado = repr(nome) if _NOME_DE_PARAMETRO.fullmatch(nome) else "da URL"
            raise ErroDeConfiguracao(
                f"DATABASE_URL malformada: o parâmetro {citado} não é aceito; os aceitos são "
                f"{', '.join(PARAMETROS_DA_URL)}"
            )
        parametros[nome] = unquote(valor)

    return Conexao(
        host=partes.hostname,
        porta=porta,
        usuario=unquote(partes.username or ""),
        senha=unquote(partes.password or ""),
        banco=banco,
        parametros=parametros,
    )


def _provedor(endpoint: str) -> str:
    """
    Deduz o provedor do rclone pelo host do endpoint.

    Args:
        endpoint (str): a URL do serviço.

    Returns:
        str: ``Cloudflare`` quando o host é do R2, ``Other`` nos demais casos.

    Raises:
        ErroDeConfiguracao: o endpoint não é uma URL ``http://`` ou ``https://`` com host.
    """
    try:
        partes = urlsplit(endpoint)
    except ValueError:
        partes = None
    if partes is None or partes.scheme not in ("http", "https") or not partes.hostname:
        raise ErroDeConfiguracao("S3_ENDPOINT malformado: não é uma URL https:// com host")
    host = partes.hostname
    if host == _SUFIXO_R2 or host.endswith("." + _SUFIXO_R2):
        return "Cloudflare"
    return "Other"
