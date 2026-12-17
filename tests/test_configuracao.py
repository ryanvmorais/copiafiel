"""
Testes da configuração (``copiafiel/configuracao.py``).

``ler`` recebe o ambiente como dicionário: nenhum teste muda o ambiente do processo. Cada caso
parte de uma configuração completa e válida e muda só o que o nome diz.
"""

from __future__ import annotations

import pytest

from copiafiel.configuracao import Conexao, Configuracao, ErroDeConfiguracao, ler

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

SENHA = "s3nh4-da-origem"
CHAVE_ID = "id-do-armazenamento"
CHAVE_SECRETA = "segredo-do-armazenamento"

# As seis obrigatórias, escritas aqui (e não importadas): tirar uma do código derruba o teste.
OBRIGATORIAS = [
    "DATABASE_URL",
    "AGE_RECIPIENTS",
    "S3_ENDPOINT",
    "S3_BUCKET",
    "S3_ACCESS_KEY_ID",
    "S3_SECRET_ACCESS_KEY",
]


# ---------------------------------------------------------------------------
# Construtores
# ---------------------------------------------------------------------------


def _ambiente(**trocas: str) -> dict[str, str]:
    """
    Monta um ambiente completo e válido, com variáveis do programa que os filhos não herdam.

    Args:
        **trocas (str): as variáveis a trocar ou acrescentar.

    Returns:
        dict[str, str]: o ambiente.
    """
    ambiente = {
        "DATABASE_URL": f"postgresql://app:{SENHA}@db.exemplo:5432/railway?sslmode=require",
        "AGE_RECIPIENTS": "age1primeira",
        "S3_ENDPOINT": "https://conta.r2.cloudflarestorage.com",
        "S3_BUCKET": "backups",
        "S3_ACCESS_KEY_ID": CHAVE_ID,
        "S3_SECRET_ACCESS_KEY": CHAVE_SECRETA,
        "PATH": "/usr/bin",
        "HOME": "/var/lib/postgresql",
        "LANG": "en_US.utf8",
        "TMPDIR": "/execucao/tmp",
        "AWS_SECRET_ACCESS_KEY": "do-ambiente-do-programa",
        "PGPASSWORD": "do-ambiente-do-programa",
    }
    ambiente.update(trocas)
    return ambiente


def _sem(*nomes: str) -> dict[str, str]:
    """
    Monta o ambiente completo sem as variáveis dadas.

    Args:
        *nomes (str): as variáveis a tirar.

    Returns:
        dict[str, str]: o ambiente.
    """
    return {nome: valor for nome, valor in _ambiente().items() if nome not in nomes}


def _erro(ambiente: dict[str, str]) -> str:
    """
    Lê a configuração esperando a falha.

    Args:
        ambiente (dict[str, str]): o ambiente.

    Returns:
        str: a mensagem do erro.
    """
    with pytest.raises(ErroDeConfiguracao) as erro:
        ler(ambiente)
    return str(erro.value)


# ---------------------------------------------------------------------------
# Variáveis que faltam
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nome", OBRIGATORIAS)
def test_cada_variavel_ausente_e_nomeada(nome: str) -> None:
    assert _erro(_sem(nome)) == f"falta a variável de ambiente {nome}"


@pytest.mark.parametrize("nome", OBRIGATORIAS)
def test_cada_variavel_vazia_conta_como_ausente(nome: str) -> None:
    assert _erro(_ambiente(**{nome: "  \n"})) == f"falta a variável de ambiente {nome}"


def test_todas_as_ausentes_saem_juntas_na_ordem() -> None:
    assert _erro({"PATH": "/usr/bin"}) == (
        "faltam as variáveis de ambiente DATABASE_URL, AGE_RECIPIENTS, S3_ENDPOINT, S3_BUCKET, "
        "S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY"
    )


def test_as_opcionais_nao_sao_cobradas() -> None:
    configuracao = ler(_ambiente())

    assert configuracao.armazenamento.prefixo == ""
    assert configuracao.armazenamento.regiao == "auto"


def test_as_opcionais_dadas_sao_usadas() -> None:
    configuracao = ler(_ambiente(S3_PREFIX="producao/", S3_REGION="us-east-1"))

    assert configuracao.armazenamento.prefixo == "producao/"
    assert configuracao.armazenamento.regiao == "us-east-1"


# ---------------------------------------------------------------------------
# DATABASE_URL
# ---------------------------------------------------------------------------


def test_a_url_e_decomposta_com_tudo_decodificado() -> None:
    url = (
        "postgresql://usu%C3%A1rio:p%40ss%3Aw%2Fo%25rd@DB.Exemplo:6543/meu%20banco"
        "?sslmode=verify-full&application_name=c%C3%B3pia"
    )

    configuracao = ler(_ambiente(DATABASE_URL=url))

    assert configuracao.conexao == Conexao(
        host="db.exemplo",
        porta=6543,
        usuario="usuário",
        senha="p@ss:w/o%rd",
        banco="meu banco",
        parametros={"sslmode": "verify-full", "application_name": "cópia"},
    )


def test_a_url_sem_porta_usuario_nem_senha() -> None:
    configuracao = ler(_ambiente(DATABASE_URL="postgres://db.exemplo/railway"))

    assert configuracao.conexao == Conexao(
        host="db.exemplo", porta=None, usuario="", senha="", banco="railway", parametros={}
    )


@pytest.mark.parametrize(
    ("url", "motivo"),
    [
        (f"mysql://app:{SENHA}@db/railway", "o esquema não é postgresql://"),
        (f"postgresql://app:{SENHA}@[::1/railway", "o host entre colchetes não fecha"),
        (f"postgresql://app:{SENHA}@db:porta/railway", "a porta não é um número"),
        (f"postgresql://app:{SENHA}@/railway", "falta o host"),
        (f"postgresql://app:{SENHA}@db", "falta o nome do banco"),
        (f"postgresql://app:{SENHA}@db/", "falta o nome do banco"),
    ],
)
def test_a_url_malformada_diz_o_motivo_sem_o_valor(url: str, motivo: str) -> None:
    assert _erro(_ambiente(DATABASE_URL=url)) == f"DATABASE_URL malformada: {motivo}"


def test_o_parametro_fora_da_lista_e_recusado_pelo_nome() -> None:
    url = f"postgresql://app@db/railway?sslmode=require&password={SENHA}"

    assert _erro(_ambiente(DATABASE_URL=url)) == (
        "DATABASE_URL malformada: o parâmetro 'password' não é aceito; os aceitos são "
        "application_name, channel_binding, connect_timeout, gssencmode, options, require_auth, "
        "sslcert, sslkey, sslmode, sslnegotiation, sslrootcert, target_session_attrs"
    )


def test_o_parametro_torto_nao_e_citado() -> None:
    # O nome decodificado traria o valor: ``password=...`` codificado como um nome só.
    url = f"postgresql://app@db/railway?password%3D{SENHA}"

    mensagem = _erro(_ambiente(DATABASE_URL=url))

    assert mensagem.startswith("DATABASE_URL malformada: o parâmetro da URL não é aceito; ")
    assert SENHA not in mensagem


# ---------------------------------------------------------------------------
# Chaves do age e endpoint
# ---------------------------------------------------------------------------


def test_as_chaves_do_age_se_separam_por_espaco_virgula_e_linha() -> None:
    configuracao = ler(_ambiente(AGE_RECIPIENTS=" age1a, age1b\nage1c  age1d,\n"))

    assert configuracao.destinatarios == ("age1a", "age1b", "age1c", "age1d")


def test_as_chaves_do_age_so_com_separadores_sao_recusadas() -> None:
    assert _erro(_ambiente(AGE_RECIPIENTS=", ,")) == "AGE_RECIPIENTS não traz nenhuma chave"


@pytest.mark.parametrize(
    "privada",
    [
        "AGE-SECRET-KEY-1CHAVEFALSA",
        "AGE-SECRET-KEY-PQ-1CHAVEFALSA",
        "AGE-PLUGIN-YUBIKEY-1CHAVEFALSA",
        "age-secret-key-1chavefalsa",
    ],
)
def test_uma_chave_privada_do_age_e_recusada_sem_aparecer_na_mensagem(privada: str) -> None:
    # O ``age`` repete na mensagem de erro o valor que recusa, e a máscara do log não conhece a
    # chave privada: a recusa vem antes dele, e a mensagem diz só a posição. O controle positivo
    # é a primeira chave, pública, que passa.
    mensagem = _erro(_ambiente(AGE_RECIPIENTS=f"age1primeira {privada}"))

    assert mensagem == (
        "a chave 2 de AGE_RECIPIENTS é uma chave privada do age; o backup só precisa da "
        "pública (age1...)"
    )
    assert privada.lower() not in mensagem.lower()


@pytest.mark.parametrize(
    ("endpoint", "provedor"),
    [
        ("https://conta.r2.cloudflarestorage.com", "Cloudflare"),
        ("https://conta.eu.r2.cloudflarestorage.com", "Cloudflare"),
        ("https://CONTA.R2.CloudflareStorage.com/", "Cloudflare"),
        ("https://s3.us-west-004.backblazeb2.com", "Other"),
        ("https://s3.us-east-1.amazonaws.com", "Other"),
        ("http://versitygw:7070", "Other"),
        # Quase acertos: o sufixo do R2 sem o ponto, ou no meio do host.
        ("https://contar2.cloudflarestorage.com", "Other"),
        ("https://conta.r2.cloudflarestorage.com.exemplo.com", "Other"),
    ],
)
def test_o_provedor_sai_do_host_do_endpoint(endpoint: str, provedor: str) -> None:
    assert ler(_ambiente(S3_ENDPOINT=endpoint)).armazenamento.provedor == provedor


@pytest.mark.parametrize(
    "endpoint", ["conta.r2.cloudflarestorage.com", "ftp://servidor", "https://", "https://[conta"]
)
def test_o_endpoint_malformado_e_recusado(endpoint: str) -> None:
    assert _erro(_ambiente(S3_ENDPOINT=endpoint)) == (
        "S3_ENDPOINT malformado: não é uma URL https:// com host"
    )


# ---------------------------------------------------------------------------
# Segredos e ambiente de cada processo
# ---------------------------------------------------------------------------


def test_os_segredos_sao_a_senha_e_as_duas_chaves() -> None:
    assert ler(_ambiente()).segredos() == (SENHA, CHAVE_ID, CHAVE_SECRETA)


def test_os_segredos_deixam_de_fora_a_senha_ausente() -> None:
    configuracao = ler(_ambiente(DATABASE_URL="postgresql://app@db/railway"))

    assert configuracao.segredos() == (CHAVE_ID, CHAVE_SECRETA)


def _ambientes(configuracao: Configuracao) -> dict[str, dict[str, str]]:
    """
    Monta o ambiente de cada processo.

    Args:
        configuracao (Configuracao): a configuração lida.

    Returns:
        dict[str, dict[str, str]]: o ambiente, pelo nome do processo.
    """
    return {
        "origem": configuracao.ambiente_origem(),
        "temporario": configuracao.ambiente_temporario("/execucao/socket"),
        "age": configuracao.ambiente_age(),
        "rclone": configuracao.ambiente_rclone(),
    }


@pytest.mark.parametrize(
    ("processo", "segredos_esperados"),
    [
        ("origem", {SENHA}),
        ("temporario", set()),
        ("age", set()),
        ("rclone", {CHAVE_ID, CHAVE_SECRETA}),
    ],
)
def test_cada_processo_recebe_so_os_seus_segredos(
    processo: str, segredos_esperados: set[str]
) -> None:
    configuracao = ler(_ambiente())
    ambiente = _ambientes(configuracao)[processo]

    recebidos = {valor for valor in ambiente.values() if valor in configuracao.segredos()}

    assert recebidos == segredos_esperados
    assert "do-ambiente-do-programa" not in ambiente.values()


def test_o_ambiente_de_cada_processo_e_exato() -> None:
    base = {
        "PATH": "/usr/bin",
        "HOME": "/var/lib/postgresql",
        "LANG": "en_US.utf8",
        "TMPDIR": "/execucao/tmp",
    }

    ambientes = _ambientes(ler(_ambiente(S3_REGION="weur")))

    assert ambientes == {
        "origem": {
            **base,
            "PGHOST": "db.exemplo",
            "PGPORT": "5432",
            "PGUSER": "app",
            "PGPASSWORD": SENHA,
            "PGDATABASE": "railway",
            "PGSSLMODE": "require",
        },
        "temporario": {
            **base,
            "PGHOST": "/execucao/socket",
            "PGUSER": "copiafiel",
            "PGDATABASE": "prova",
        },
        "age": base,
        "rclone": {
            **base,
            "RCLONE_CONFIG_DESTINO_TYPE": "s3",
            "RCLONE_CONFIG_DESTINO_PROVIDER": "Cloudflare",
            "RCLONE_CONFIG_DESTINO_ACCESS_KEY_ID": CHAVE_ID,
            "RCLONE_CONFIG_DESTINO_SECRET_ACCESS_KEY": CHAVE_SECRETA,
            "RCLONE_CONFIG_DESTINO_ENDPOINT": "https://conta.r2.cloudflarestorage.com",
            "RCLONE_CONFIG_DESTINO_REGION": "weur",
        },
    }


def test_cada_parametro_da_url_vai_para_a_variavel_dele_na_libpq() -> None:
    # Escrita aqui, e não importada: um ``sslrootcert`` ou um ``channel_binding`` na variável
    # errada seria ignorado pela libpq, e a conexão perderia a proteção sem aviso.
    variaveis = {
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
    consulta = "&".join(f"{nome}=valor-de-{nome}" for nome in variaveis)
    url = f"postgresql://db.exemplo/railway?{consulta}"

    origem = ler(_ambiente(DATABASE_URL=url)).ambiente_origem()

    assert {nome: valor for nome, valor in origem.items() if nome.startswith("PG")} == {
        "PGHOST": "db.exemplo",
        "PGDATABASE": "railway",
        **{variavel: f"valor-de-{nome}" for nome, variavel in variaveis.items()},
    }


def test_o_ambiente_da_origem_sem_porta_usuario_nem_senha() -> None:
    configuracao = ler(_ambiente(DATABASE_URL="postgresql://db.exemplo/railway"))

    origem = configuracao.ambiente_origem()

    assert sorted(nome for nome in origem if nome.startswith("PG")) == ["PGDATABASE", "PGHOST"]
