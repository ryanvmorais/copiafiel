"""
Testes do backup pela linha de comando (``main(["backup"])``), com os processos falsos.

Cada teste define as variáveis por ``monkeypatch``, aponta o diretório temporário do ``tempfile``
para o ``tmp_path`` e programa as ferramentas: o ``age`` falso grava o arquivo cifrado, o
``initdb`` e o ``pg_ctl`` falsos criam e apagam os arquivos do Postgres temporário, e o ``rclone``
falso olha o disco na hora do envio. Nenhum processo de verdade é criado, e nada toca a rede.
"""

from __future__ import annotations

import json
import re
import shutil
import signal
import stat
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from falsos import ExecutorFalso, ProcessoFalso, Programa

from copiafiel import __version__, envio, origem
from copiafiel.__main__ import main

# ---------------------------------------------------------------------------
# Cenário
# ---------------------------------------------------------------------------

SENHA = "s3nh4-da-origem"
CHAVE_ID = "id-do-armazenamento"
CHAVE_SECRETA = "segredo-do-armazenamento"
SEGREDOS = (SENHA, CHAVE_ID, CHAVE_SECRETA)

VARIAVEIS = {
    "DATABASE_URL": f"postgresql://app:{SENHA}@db.exemplo:5432/railway?sslmode=require",
    "AGE_RECIPIENTS": "age1primeira",
    "S3_ENDPOINT": "https://conta.r2.cloudflarestorage.com",
    "S3_BUCKET": "backups",
    "S3_ACCESS_KEY_ID": CHAVE_ID,
    "S3_SECRET_ACCESS_KEY": CHAVE_SECRETA,
}

# Um dump de mais de um bloco de cópia, com bytes de todos os valores.
DUMP = b"PGDMP" + bytes(range(256)) * 9_000

# O começo de todo arquivo do age, que o falso escreve antes do que recebeu.
CABECALHO_DO_AGE = b"age-encryption.org/v1\n"

VERSAO_DO_SERVIDOR = b"170006\n"
VERSAO_DO_PG_DUMP = b"pg_dump (PostgreSQL) 17.6 (Debian 17.6-1.pgdg13+1)\n"

# ``railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age``
NOME_DO_OBJETO = re.compile(
    r"railway/(\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}Z)-[0-9a-f]{6}\.pg17\.dump\.age"
)

# O que a sessão do snapshot responde: o identificador, a codificação e o locale da origem e as
# extensões do schema public (uma que só o superusuário cria e uma confiável).
SNAPSHOT = "00000003-0000001B-1"
LOCALE = ("UTF8", "C.UTF-8", "en_US.utf8")
EXTENSOES = ("pg_stat_statements", "pgcrypto")

# As linhas de cada tabela da origem, no snapshot do dump: 2 tabelas, 35.767 linhas.
TABELAS = {("public", "clientes"): 1_200, ("vendas", "pedidos"): 34_567}

MARCADOR = origem.MARCADOR.encode()


def contagem(tabelas: dict[tuple[str, str], int]) -> bytes:
    """
    As linhas que a consulta da contagem escreve, uma por tabela.

    Args:
        tabelas (dict[tuple[str, str], int]): as linhas, por ``(schema, tabela)``.

    Returns:
        bytes: uma linha ``["schema", "tabela", N]`` por tabela.
    """
    return b"".join(
        json.dumps([schema, tabela, linhas]).encode() + b"\n"
        for (schema, tabela), linhas in tabelas.items()
    )


def sessao(
    tabelas: dict[tuple[str, str], int] = TABELAS, extensoes: tuple[str, ...] = EXTENSOES
) -> bytes:
    """
    A saída inteira da sessão do snapshot: a abertura e, depois do dump, a contagem.

    Args:
        tabelas (dict[tuple[str, str], int]): a contagem da origem.
        extensoes (tuple[str, ...]): as extensões do schema public da origem.

    Returns:
        bytes: as duas respostas, cada uma terminada pelo marcador.
    """
    abertura = (
        f"{SNAPSHOT}\n{json.dumps(list(LOCALE))}\n{json.dumps(list(extensoes))}\n".encode()
        + MARCADOR
        + b"\n"
    )
    return abertura + contagem(tabelas) + MARCADOR + b"\n"


@dataclass
class Visto:
    """
    O que os processos falsos viram no disco.

    Attributes:
        conteudo (bytes | None): o arquivo enviado pelo ``rclone``, ou ``None`` se não existia.
        permissao (int | None): os bits de permissão do diretório do arquivo enviado.
        configuracao (str | None): o ``postgresql.conf`` do temporário, quando o servidor subiu.
        arquivos (tuple[str, ...]): tudo o que havia no diretório da execução na hora do envio.
    """

    conteudo: bytes | None = None
    permissao: int | None = None
    configuracao: str | None = None
    arquivos: tuple[str, ...] = ()


def _opcao(processo: ProcessoFalso, opcao: str) -> Path:
    """
    O valor de uma opção na forma ``--opcao=valor``, como caminho.

    Args:
        processo (ProcessoFalso): o processo.
        opcao (str): a opção, como ``--pgdata``.

    Returns:
        Path: o caminho.
    """
    (valor,) = [a.removeprefix(f"{opcao}=") for a in processo.argumentos if a.startswith(opcao)]
    return Path(valor)


def initdb_que_cria(processo: ProcessoFalso) -> None:
    """
    Cria o diretório de dados com um ``postgresql.conf``, como o ``initdb``.

    Args:
        processo (ProcessoFalso): o ``initdb``.
    """
    dados = _opcao(processo, "--pgdata")
    dados.mkdir()
    (dados / "postgresql.conf").write_text("# do initdb\n", encoding="utf-8")


def pg_ctl_que_sobe(visto: Visto) -> Callable[[ProcessoFalso], None]:
    """
    Monta o efeito do ``pg_ctl start`` falso: anota a configuração e cria o ``postmaster.pid``.

    Args:
        visto (Visto): onde anotar.

    Returns:
        Callable[[ProcessoFalso], None]: o efeito.
    """

    def subir(processo: ProcessoFalso) -> None:
        dados = _opcao(processo, "--pgdata")
        visto.configuracao = (dados / "postgresql.conf").read_text(encoding="utf-8")
        (dados / "postmaster.pid").write_text("4242\n", encoding="utf-8")

    return subir


def pg_ctl_que_falha_com_log(processo: ProcessoFalso) -> None:
    """
    Grava no log do servidor o motivo de ele não ter subido, como o ``postgres`` faz.

    Args:
        processo (ProcessoFalso): o ``pg_ctl start``.
    """
    _opcao(processo, "--log").write_text("FATAL:  could not create lock file\n", encoding="utf-8")


def pg_ctl_que_para(processo: ProcessoFalso) -> None:
    """
    Apaga o ``postmaster.pid``, como o servidor que para.

    Args:
        processo (ProcessoFalso): o ``pg_ctl stop``.
    """
    (_opcao(processo, "--pgdata") / "postmaster.pid").unlink()


def _caminho_depois(processo: ProcessoFalso, opcao: str) -> Path:
    """
    O argumento que vem depois de uma opção, como caminho.

    Args:
        processo (ProcessoFalso): o processo.
        opcao (str): a opção, como ``--output``.

    Returns:
        Path: o caminho.
    """
    argumentos = processo.argumentos
    return Path(argumentos[argumentos.index(opcao) + 1])


def age_que_grava(processo: ProcessoFalso) -> None:
    """
    Grava o arquivo cifrado falso: o cabeçalho do age e o que o processo recebeu.

    Args:
        processo (ProcessoFalso): o ``age`` que cifrou.
    """
    _caminho_depois(processo, "--output").write_bytes(CABECALHO_DO_AGE + processo.recebido)


def rclone_que_olha(visto: Visto) -> Callable[[ProcessoFalso], None]:
    """
    Monta o efeito do ``rclone`` falso, que anota o arquivo de origem na hora do envio.

    Args:
        visto (Visto): onde anotar.

    Returns:
        Callable[[ProcessoFalso], None]: o efeito.
    """

    def olhar(processo: ProcessoFalso) -> None:
        origem = Path(processo.argumentos[2])
        if origem.exists():
            visto.conteudo = origem.read_bytes()
            visto.permissao = stat.S_IMODE(origem.parent.stat().st_mode)
            visto.arquivos = tuple(
                sorted(p.relative_to(origem.parent).as_posix() for p in origem.parent.rglob("*"))
            )

    return olhar


@dataclass
class Cenario:
    """
    O ambiente de um teste do backup.

    Attributes:
        executor (ExecutorFalso): os processos falsos.
        temporario (Path): o diretório temporário do ``tempfile``.
        visto (Visto): o que os processos falsos viram.
        monkeypatch (pytest.MonkeyPatch): para o teste mudar uma variável.
    """

    executor: ExecutorFalso
    temporario: Path
    visto: Visto
    monkeypatch: pytest.MonkeyPatch

    def programar(self, **trocas: Programa) -> None:
        """
        Programa as ferramentas do caminho feliz, com as trocas que o teste pedir.

        Args:
            **trocas (Programa): por etapa (``validacao``, ``psql``, ``versao``, ``sessao``,
                ``initdb``, ``inicio``, ``criacao``, ``restauracao``, ``dump``, ``cifra``,
                ``contagem``, ``rclone``, ``parada``), o programa no lugar do feliz.
        """
        felizes = {
            "validacao": Programa(saida=CABECALHO_DO_AGE),
            "psql": Programa(saida=VERSAO_DO_SERVIDOR),
            "versao": Programa(saida=VERSAO_DO_PG_DUMP),
            "sessao": Programa(saida=sessao()),
            "initdb": Programa(ao_terminar=initdb_que_cria),
            "inicio": Programa(ao_terminar=pg_ctl_que_sobe(self.visto)),
            "criacao": Programa(),
            "restauracao": Programa(),
            "dump": Programa(saida=DUMP),
            "cifra": Programa(ao_terminar=age_que_grava),
            "contagem": Programa(saida=contagem(TABELAS)),
            "rclone": Programa(ao_terminar=rclone_que_olha(self.visto)),
            "parada": Programa(ao_terminar=pg_ctl_que_para),
        }
        programas = {**felizes, **trocas}
        self.executor.programar("age", programas["validacao"], programas["cifra"])
        self.executor.programar(
            "psql",
            programas["psql"],
            programas["sessao"],
            programas["criacao"],
            programas["contagem"],
        )
        self.executor.programar("pg_dump", programas["versao"], programas["dump"])
        self.executor.programar("initdb", programas["initdb"])
        self.executor.programar("pg_ctl", programas["inicio"], programas["parada"])
        self.executor.programar("pg_restore", programas["restauracao"])
        self.executor.programar("rclone", programas["rclone"])


@pytest.fixture
def cenario(
    executor_falso: ExecutorFalso, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Cenario:
    """
    Define as variáveis do backup e aponta o diretório temporário para o ``tmp_path``.

    Args:
        executor_falso (ExecutorFalso): os processos falsos.
        monkeypatch (pytest.MonkeyPatch): desfaz as mudanças no fim do teste.
        tmp_path (Path): o diretório do teste.

    Returns:
        Cenario: o ambiente, ainda sem as ferramentas programadas.
    """
    for nome in [*VARIAVEIS, "S3_PREFIX", "S3_REGION"]:
        monkeypatch.delenv(nome, raising=False)
    for nome, valor in VARIAVEIS.items():
        monkeypatch.setenv(nome, valor)
    temporario = tmp_path / "tmp"
    temporario.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporario))
    return Cenario(executor_falso, temporario, Visto(), monkeypatch)


def _rclone(cenario: Cenario) -> ProcessoFalso:
    """
    O único ``rclone`` aberto.

    Args:
        cenario (Cenario): o ambiente.

    Returns:
        ProcessoFalso: o processo.
    """
    (rclone,) = cenario.executor.de("rclone")
    return rclone


def _cifra(cenario: Cenario) -> ProcessoFalso:
    """
    O ``age`` que cifrou o dump (o que grava com ``--output``).

    Args:
        cenario (Cenario): o ambiente.

    Returns:
        ProcessoFalso: o processo.
    """
    (cifra,) = [p for p in cenario.executor.de("age") if "--output" in p.argumentos]
    return cifra


def _restauracao(cenario: Cenario) -> ProcessoFalso:
    """
    O único ``pg_restore`` aberto.

    Args:
        cenario (Cenario): o ambiente.

    Returns:
        ProcessoFalso: o processo.
    """
    (restauracao,) = cenario.executor.de("pg_restore")
    return restauracao


# ---------------------------------------------------------------------------
# Caminho feliz
# ---------------------------------------------------------------------------


def test_o_backup_confere_faz_o_dump_cifra_envia_e_sai_com_0(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar()

    antes = datetime.now(UTC).replace(microsecond=0)
    assert main(["backup"]) == 0
    depois = datetime.now(UTC)

    # A ordem: as chaves antes de conectar, a major antes do snapshot, o temporário e o
    # ``pg_restore`` prontos antes do dump, a contagem depois dele, o envio e a parada no fim.
    abertos = [p.argumentos[:2] for p in cenario.executor.abertos]
    assert abertos == [
        ("age", "--encrypt"),
        ("psql", "--no-psqlrc"),
        ("pg_dump", "--version"),
        ("psql", "--no-psqlrc"),
        ("initdb", abertos[4][1]),
        ("pg_ctl", "start"),
        ("psql", "--no-psqlrc"),
        ("pg_restore", "--exit-on-error"),
        ("pg_dump", "--format=custom"),
        ("age", "--encrypt"),
        ("psql", "--no-psqlrc"),
        ("rclone", "copyto"),
        ("pg_ctl", "stop"),
    ]
    assert _cifra(cenario).recebido == DUMP
    assert _cifra(cenario).argumentos[:4] == ("age", "--encrypt", "--recipient", "age1primeira")

    rclone = _rclone(cenario)
    destino = rclone.argumentos[3]
    assert destino.startswith("destino:backups/")
    casado = NOME_DO_OBJETO.fullmatch(destino.removeprefix("destino:backups/"))
    assert casado is not None
    momento = datetime.strptime(casado.group(1), "%Y-%m-%dT%H-%M-%SZ").replace(tzinfo=UTC)
    assert antes <= momento <= depois
    assert rclone.argumentos[4:] == ("--s3-no-check-bucket", "--no-check-dest", "--s3-no-head")

    objeto = destino.removeprefix("destino:backups/")
    tamanho = len(CABECALHO_DO_AGE + DUMP)
    capturado = capsys.readouterr()
    assert capturado.err == ""
    linhas = capturado.out.splitlines()
    assert linhas[0] == f"[versão] copiafiel {__version__}"
    assert linhas[1] == "[origem] servidor 17.6, imagem pg17, banco railway"
    assert re.fullmatch(r"\[dump\] 2\.304\.005 bytes em \d+ s", linhas[2])
    assert linhas[3] == "[prova] 2 tabelas, 35.767 linhas, contagens iguais à origem"
    assert linhas[4] == f"[envio] {objeto}, " + f"{tamanho:,} bytes".replace(",", ".")
    assert re.fullmatch(r"\[resumo\] backup concluído em \d+ s", linhas[5])
    assert len(linhas) == 6


def test_o_arquivo_cifrado_existe_no_envio_e_nada_sobra_depois(cenario: Cenario) -> None:
    cenario.programar()

    assert main(["backup"]) == 0

    # Controle positivo do "nada sobra": o arquivo cifrado estava lá na hora do envio.
    assert cenario.visto.conteudo == CABECALHO_DO_AGE + DUMP
    # O dump nunca toca o disco em claro (ADR-6): além do cifrado, só o Postgres temporário.
    assert cenario.visto.arquivos == (
        "dados",
        "dados/postgresql.conf",
        "dados/postmaster.pid",
        "dump.age",
    )
    assert list(cenario.temporario.iterdir()) == []
    assert cenario.executor.vivos == []


@pytest.mark.skipif(sys.platform == "win32", reason="o Windows não tem os bits de permissão")
def test_o_diretorio_da_execucao_so_abre_para_o_proprio_usuario(cenario: Cenario) -> None:
    cenario.programar()

    assert main(["backup"]) == 0
    assert cenario.visto.permissao == 0o700


def test_o_rclone_so_copia_e_nunca_apaga(cenario: Cenario) -> None:
    cenario.programar()

    assert main(["backup"]) == 0

    argumentos = _rclone(cenario).argumentos
    # Controle positivo: houve um envio, e ele é um ``copyto``.
    assert argumentos[1] == "copyto"
    proibidos = {"delete", "deletefile", "purge", "sync", "move", "moveto", "rmdir", "rmdirs"}
    assert proibidos.isdisjoint(argumentos)


def test_o_nome_do_objeto_leva_o_prefixo_e_o_banco_filtrado(cenario: Cenario) -> None:
    cenario.monkeypatch.setenv("S3_PREFIX", "producao/")
    cenario.monkeypatch.setenv(
        "DATABASE_URL", f"postgresql://app:{SENHA}@db.exemplo:5432/meu%20banco%2F%C3%A9"
    )
    cenario.programar()

    assert main(["backup"]) == 0

    objeto = _rclone(cenario).argumentos[3].removeprefix("destino:backups/")
    assert re.fullmatch(r"producao/meu_banco__/[^/]+\.pg17\.dump\.age", objeto)


def test_dois_nomes_do_mesmo_instante_sao_diferentes() -> None:
    momento = datetime(2026, 12, 15, 3, 0, 7, tzinfo=UTC)

    nomes = {envio.nome_do_objeto("", "railway", 17, momento) for _ in range(20)}

    assert len(nomes) == 20
    assert all(nome.startswith("railway/2026-12-15T03-00-07Z-") for nome in nomes)


def test_cada_chave_e_validada_sozinha_e_todas_cifram(cenario: Cenario) -> None:
    cenario.monkeypatch.setenv("AGE_RECIPIENTS", "age1primeira, age1segunda")
    cenario.executor.programar("age", Programa())
    cenario.programar()

    assert main(["backup"]) == 0

    validacoes = [p.argumentos for p in cenario.executor.de("age")[:2]]
    assert validacoes == [
        ("age", "--encrypt", "--recipient", "age1primeira"),
        ("age", "--encrypt", "--recipient", "age1segunda"),
    ]
    assert _cifra(cenario).argumentos[2:6] == (
        "--recipient",
        "age1primeira",
        "--recipient",
        "age1segunda",
    )


# ---------------------------------------------------------------------------
# Prova de restauração
# ---------------------------------------------------------------------------


def test_a_prova_restaura_o_dump_do_snapshot_num_temporario_so_por_socket(
    cenario: Cenario,
) -> None:
    cenario.programar()

    assert main(["backup"]) == 0

    # A sessão abre a transação do snapshot e, depois do dump, conta nela.
    sessao_do_snapshot = cenario.executor.de("psql")[1]
    enviado = sessao_do_snapshot.recebido.decode()
    abertura = enviado.index("BEGIN ISOLATION LEVEL REPEATABLE READ")
    assert abertura < enviado.index("pg_export_snapshot()") < enviado.index(r"\gexec")
    (dump,) = [p for p in cenario.executor.de("pg_dump") if "--format=custom" in p.argumentos]
    assert f"--snapshot={SNAPSHOT}" in dump.argumentos
    # A sessão fecha antes do envio, sem esperar a limpeza: o snapshot aberto durante o envio
    # seguraria o vacuum da origem.
    assert not sessao_do_snapshot.encerrado

    # O ``pg_restore`` recebeu o dump inteiro, no banco da prova, parando no primeiro erro, com o
    # papel sem superusuário e sem os comentários e as publicações, que só o superusuário cria.
    restauracao = _restauracao(cenario)
    assert restauracao.recebido == DUMP
    assert restauracao.ambiente["PGUSER"] == "restauracao"
    assert restauracao.argumentos[1:] == (
        "--exit-on-error",
        "--no-owner",
        "--no-privileges",
        "--no-comments",
        "--no-publications",
        "--no-subscriptions",
        "--username=restauracao",
        "--dbname=prova",
    )

    # O temporário nasce com a codificação e o locale da origem, sem porta e sem durabilidade.
    (initdb,) = cenario.executor.de("initdb")
    for argumento in (
        "--auth=trust",
        "--encoding=UTF8",
        "--lc-collate=C.UTF-8",
        "--lc-ctype=en_US.utf8",
    ):
        assert argumento in initdb.argumentos
    # O superusuário do temporário só cria o papel da prova, o banco, que é dele, e as extensões
    # da origem, com os scripts da própria imagem, antes de qualquer conteúdo do dump.
    criacao = cenario.executor.de("psql")[2]
    assert criacao.ambiente["PGUSER"] == "copiafiel"
    assert criacao.argumentos[len(origem.PSQL_DE_UM_VALOR) :] == (
        "--dbname=postgres",
        "--command=CREATE ROLE restauracao LOGIN NOSUPERUSER BYPASSRLS",
        "--command=CREATE DATABASE prova OWNER restauracao TEMPLATE template0",
        r"--command=\connect prova",
        '--command=CREATE EXTENSION IF NOT EXISTS "pg_stat_statements" WITH SCHEMA public CASCADE',
        '--command=CREATE EXTENSION IF NOT EXISTS "pgcrypto" WITH SCHEMA public CASCADE',
    )
    socket = restauracao.ambiente["PGHOST"]
    assert Path(socket).parent == cenario.temporario
    assert cenario.visto.configuracao is not None
    for linha in (
        "listen_addresses = ''",
        f"unix_socket_directories = '{socket}'",
        "fsync = off",
        "full_page_writes = off",
        "synchronous_commit = off",
    ):
        assert linha in cenario.visto.configuracao.splitlines()

    # A contagem do temporário usa a mesma consulta da origem, e o servidor para sem gravar.
    contagem_do_temporario = cenario.executor.de("psql")[3]
    assert contagem_do_temporario.ambiente["PGDATABASE"] == "prova"
    assert contagem_do_temporario.ambiente["PGUSER"] == "restauracao"
    assert "--username=restauracao" in contagem_do_temporario.argumentos
    # O ``search_path`` só com o catálogo: uma função do dump com o mesmo nome não entra na
    # consulta que gera a contagem.
    recebido = contagem_do_temporario.recebido.decode()
    assert recebido.index("SET search_path = pg_catalog, pg_temp;") < recebido.index(r"\gexec")
    # O servidor sobe sem a conexão padrão no ambiente: um cliente que rode dentro dele não tem
    # o socket nem o superusuário por padrão.
    (inicio, _parada) = cenario.executor.de("pg_ctl")
    assert not {"PGHOST", "PGUSER", "PGDATABASE"} & inicio.ambiente.keys()
    assert inicio.ambiente["PATH"] == restauracao.ambiente["PATH"]
    parada = cenario.executor.de("pg_ctl")[1]
    assert parada.argumentos[1] == "stop"
    assert "--mode=immediate" in parada.argumentos
    assert list(cenario.temporario.iterdir()) == []


def test_os_comandos_que_falam_com_os_bancos_sao_exatos(cenario: Cenario) -> None:
    # Escritos aqui, e não importados: sem o ``ON_ERROR_STOP``, um erro na contagem passaria
    # com o código 0; sem o ``--no-password``, o cron pararia pedindo a senha.
    psql = (
        "psql",
        "--no-psqlrc",
        "--no-password",
        "--set=ON_ERROR_STOP=1",
        "--no-align",
        "--tuples-only",
    )
    cenario.programar()

    assert main(["backup"]) == 0

    major, sessao_do_snapshot, _criacao, contagem_da_prova = cenario.executor.de("psql")
    _versao, dump = cenario.executor.de("pg_dump")
    assert major.argumentos == (*psql, "--command=SHOW server_version_num")
    assert sessao_do_snapshot.argumentos == (*psql, "--quiet")
    assert contagem_da_prova.argumentos == (*psql, "--quiet", "--username=restauracao")
    assert dump.argumentos == (
        "pg_dump",
        "--format=custom",
        "--no-password",
        f"--snapshot={SNAPSHOT}",
    )
    # A transação na origem é só de leitura: o backup nunca escreve no banco de quem o roda.
    assert sessao_do_snapshot.recebido.startswith(
        b"SET client_encoding TO 'UTF8';\nBEGIN ISOLATION LEVEL REPEATABLE READ, READ ONLY;\n"
    )


def test_a_sessao_do_snapshot_fecha_antes_do_envio(cenario: Cenario) -> None:
    # Aberta durante o envio, ela seguraria o vacuum da origem pelo tempo do upload.
    codigos: list[int | None] = []

    def anotar(_processo: ProcessoFalso) -> None:
        codigos.append(cenario.executor.de("psql")[1].codigo)

    cenario.programar(
        contagem=Programa(saida=contagem(TABELAS), ao_terminar=anotar),
        rclone=Programa(ao_terminar=anotar),
    )

    assert main(["backup"]) == 0
    # Controle positivo: na contagem da prova, um passo antes, ela ainda estava aberta.
    assert codigos == [None, 0]


def test_sem_extensoes_o_superusuario_so_cria_o_papel_e_o_banco(cenario: Cenario) -> None:
    cenario.programar(sessao=Programa(saida=sessao(extensoes=())))

    assert main(["backup"]) == 0
    criacao = cenario.executor.de("psql")[2]
    assert criacao.argumentos[len(origem.PSQL_DE_UM_VALOR) :] == (
        "--dbname=postgres",
        "--command=CREATE ROLE restauracao LOGIN NOSUPERUSER BYPASSRLS",
        "--command=CREATE DATABASE prova OWNER restauracao TEMPLATE template0",
    )


def test_o_nome_da_extensao_vai_entre_aspas(cenario: Cenario) -> None:
    # Sem as aspas, o hífen do nome seria lido como operador.
    cenario.programar(sessao=Programa(saida=sessao(extensoes=("uuid-ossp",))))

    assert main(["backup"]) == 0
    criacao = cenario.executor.de("psql")[2]
    assert criacao.argumentos[-1] == (
        '--command=CREATE EXTENSION IF NOT EXISTS "uuid-ossp" WITH SCHEMA public CASCADE'
    )


@pytest.mark.parametrize(
    "extensoes",
    [
        "[1]",
        '"pgcrypto"',
        "{}",
        '["uuid-ossp", "a\\u0000b"]',
        '["uma extensao"]',
        # O nome entra entre aspas num comando do superusuário do temporário: o que fecha as
        # aspas ou o comando é recusado.
        '["a\\"b"]',
        '["a;b"]',
        '[""]',
    ],
)
def test_as_extensoes_fora_do_esperado_falham_na_origem(
    cenario: Cenario, capsys: pytest.CaptureFixture[str], extensoes: str
) -> None:
    abertura = f"{SNAPSHOT}\n{json.dumps(list(LOCALE))}\n{extensoes}\n".encode()
    cenario.programar(sessao=Programa(saida=abertura + MARCADOR + b"\n"))

    assert main(["backup"]) == 1
    assert "[origem] a sessão do snapshot respondeu fora do esperado\n" in capsys.readouterr().err
    assert cenario.executor.de("initdb") == []


@dataclass(frozen=True)
class FalhaDaProva:
    """
    Uma prova que falha, e o que o log diz dela.

    Attributes:
        nome (str): o nome do caso no relatório do pytest.
        trocas (dict[str, Programa]): os programas no lugar dos felizes.
        linhas (tuple[str, ...]): as linhas da falha no log, antes do resumo.
        restaurou (bool): se o ``pg_restore`` chegou a abrir.
    """

    nome: str
    trocas: dict[str, Programa]
    linhas: tuple[str, ...]
    restaurou: bool = True


ERRO_DA_EXTENSAO = 'pg_restore: error: extension "postgis" is not available'
ERRO_DO_INDICE = 'pg_restore: error: could not create unique index "cliente_pkey"'

FALHAS_DA_PROVA = [
    FalhaDaProva(
        "erro-na-restauracao",
        {"restauracao": Programa(codigo=1, erros=(ERRO_DA_EXTENSAO,), recusa_entrada=True)},
        ("[prova] o pg_restore saiu com o código 1", f"[prova] {ERRO_DA_EXTENSAO}"),
    ),
    # Os índices e as chaves vêm depois dos dados: o dump inteiro já foi lido, e as contagens
    # são iguais; só o código do ``pg_restore`` diz que a restauração falhou.
    FalhaDaProva(
        "erro-no-fim-da-restauracao",
        {"restauracao": Programa(codigo=1, erros=(ERRO_DO_INDICE,))},
        ("[prova] o pg_restore saiu com o código 1", f"[prova] {ERRO_DO_INDICE}"),
    ),
    FalhaDaProva(
        "restauracao-cortada",
        {"restauracao": Programa(recusa_entrada=True)},
        ("[prova] o pg_restore parou antes de receber o dump inteiro",),
    ),
    FalhaDaProva(
        "contagem-divergente",
        {"contagem": Programa(saida=contagem({**TABELAS, ("vendas", "pedidos"): 34_566}))},
        (
            "[prova] a contagem do banco restaurado difere da origem",
            "[prova] vendas.pedidos: origem 34.567, restaurado 34.566",
        ),
    ),
    FalhaDaProva(
        "tabela-ausente",
        {"contagem": Programa(saida=contagem({("vendas", "pedidos"): 34_567}))},
        (
            "[prova] a contagem do banco restaurado difere da origem",
            "[prova] public.clientes: origem 1.200, restaurado ausente",
        ),
    ),
    FalhaDaProva(
        "contagem-do-temporario-falha",
        {"contagem": Programa(codigo=2, erros=("psql: error: connection refused",))},
        ("[prova] o psql saiu com o código 2", "[prova] psql: error: connection refused"),
    ),
    FalhaDaProva(
        "contagem-da-origem-falha",
        {
            "sessao": Programa(
                saida=sessao().split(MARCADOR)[0] + MARCADOR + b"\n",
                codigo=3,
                erros=("ERROR: permission denied for table pedidos",),
            )
        },
        (
            "[origem] o psql saiu com o código 3",
            "[origem] ERROR: permission denied for table pedidos",
        ),
    ),
    FalhaDaProva(
        "contagem-fora-do-formato",
        {"contagem": Programa(saida=b"SET\n")},
        ("[prova] a contagem das tabelas respondeu fora do esperado",),
    ),
    FalhaDaProva(
        "locale-que-a-imagem-nao-tem",
        {"initdb": Programa(codigo=1, erros=('initdb: error: invalid locale name "pt_BR.UTF-8"',))},
        (
            "[prova] o initdb saiu com o código 1",
            '[prova] initdb: error: invalid locale name "pt_BR.UTF-8"',
        ),
        restaurou=False,
    ),
    FalhaDaProva(
        "servidor-sem-log",
        {"inicio": Programa(codigo=1, erros=("pg_ctl: could not start server",))},
        ("[prova] o pg_ctl saiu com o código 1", "[prova] pg_ctl: could not start server"),
        restaurou=False,
    ),
    FalhaDaProva(
        "psql-da-contagem-ausente",
        {"contagem": Programa(ausente=True)},
        ("[prova] [Errno 2] No such file or directory: 'psql'",),
    ),
    FalhaDaProva(
        "servidor-que-nao-sobe",
        {
            "inicio": Programa(
                codigo=1,
                erros=("pg_ctl: could not start server",),
                ao_terminar=pg_ctl_que_falha_com_log,
            )
        },
        (
            "[prova] o pg_ctl saiu com o código 1",
            "[prova] pg_ctl: could not start server",
            "[prova] FATAL:  could not create lock file",
        ),
        restaurou=False,
    ),
    FalhaDaProva(
        "pg_restore-ausente",
        {"restauracao": Programa(ausente=True)},
        ("[prova] [Errno 2] No such file or directory: 'pg_restore'",),
        restaurou=False,
    ),
]


@pytest.mark.parametrize("falha", FALHAS_DA_PROVA, ids=lambda f: f.nome)
def test_a_prova_que_falha_envia_o_arquivo_inteiro_e_sai_com_3(
    falha: FalhaDaProva, cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar(**falha.trocas)

    assert main(["backup"]) == 3

    # O arquivo cifrado saiu inteiro e foi enviado, mesmo com a prova falhando.
    assert _cifra(cenario).recebido == DUMP
    assert cenario.visto.conteudo == CABECALHO_DO_AGE + DUMP
    assert len(cenario.executor.de("pg_restore")) == (1 if falha.restaurou else 0)

    capturado = capsys.readouterr()
    assert capturado.err.splitlines() == [
        *falha.linhas,
        "[resumo] a prova de restauração falhou; o arquivo cifrado foi enviado ao bucket",
    ]
    assert "[envio] railway/" in capturado.out
    assert "contagens iguais" not in capturado.out
    assert "[resumo]" not in capturado.out
    assert list(cenario.temporario.iterdir()) == []
    assert cenario.executor.vivos == []


def test_o_log_nomeia_cada_tabela_divergente_e_so_elas(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    muitas = {("public", f"t{numero:02}"): numero for numero in range(1, 26)}
    # Duas tabelas iguais dos dois lados, que não entram na lista.
    iguais = {("public", "iguais_a"): 7, ("public", "iguais_b"): 0}
    cenario.programar(
        sessao=Programa(saida=sessao({**muitas, **iguais})),
        contagem=Programa(saida=contagem({**dict.fromkeys(muitas, 0), **iguais})),
    )

    assert main(["backup"]) == 3

    linhas = capsys.readouterr().err.splitlines()
    assert linhas == [
        "[prova] a contagem do banco restaurado difere da origem",
        *(f"[prova] public.t{numero:02}: origem {numero}, restaurado 0" for numero in range(1, 26)),
        "[resumo] a prova de restauração falhou; o arquivo cifrado foi enviado ao bucket",
    ]


def test_o_postgres_temporario_que_nao_para_aparece_no_log(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar(parada=Programa(codigo=1, erros=("pg_ctl: server does not shut down",)))

    assert main(["backup"]) == 0

    assert capsys.readouterr().err == (
        "[limpeza] o Postgres temporário não parou: o pg_ctl saiu com o código 1\n"
        "[limpeza] pg_ctl: server does not shut down\n"
    )
    assert list(cenario.temporario.iterdir()) == []


# ---------------------------------------------------------------------------
# Interrupção
# ---------------------------------------------------------------------------


def _sinal(sinal: signal.Signals) -> Callable[[], None]:
    """
    Monta o efeito que manda um sinal ao próprio processo, como o agendador faria.

    Args:
        sinal (signal.Signals): o sinal.

    Returns:
        Callable[[], None]: o efeito.
    """
    return lambda: signal.raise_signal(sinal)


@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGINT], ids=lambda s: s.name)
def test_o_sinal_no_meio_do_dump_encerra_tudo_limpa_e_sai_com_1(
    sinal: signal.Signals, cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    antes = signal.getsignal(sinal)
    cenario.programar(dump=Programa(saida=DUMP, ao_ler=_sinal(sinal)))

    assert main(["backup"]) == 1

    assert capsys.readouterr().err == (
        f"[dump] interrompido pelo sinal {sinal.name}\n"
        "[resumo] o backup falhou na etapa dump; nada foi enviado ao bucket\n"
    )
    # Os processos do meio do dump foram encerrados, e o temporário parou.
    encerrados = {
        p.argumentos[0] for p in cenario.executor.abertos if getattr(p, "encerrado", False)
    }
    assert encerrados == {"pg_dump", "age", "pg_restore", "psql"}
    assert cenario.executor.de("pg_ctl")[-1].argumentos[1] == "stop"
    assert cenario.executor.de("rclone") == []
    assert list(cenario.temporario.iterdir()) == []
    assert cenario.executor.vivos == []
    # O tratador do programa sai com a execução.
    assert signal.getsignal(sinal) == antes


def test_o_sinal_no_envio_avisa_que_o_objeto_pode_ter_chegado(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar(rclone=Programa(ao_terminar=lambda _: signal.raise_signal(signal.SIGTERM)))

    assert main(["backup"]) == 1

    assert capsys.readouterr().err == (
        "[envio] interrompido pelo sinal SIGTERM\n"
        "[resumo] o backup foi interrompido durante o envio; o arquivo pode ter chegado ao "
        "bucket\n"
    )


def test_o_sinal_durante_a_limpeza_nao_a_interrompe(cenario: Cenario) -> None:
    antes = signal.getsignal(signal.SIGTERM)
    tratadores = []

    def parar_e_receber_o_sinal(processo: ProcessoFalso) -> None:
        tratadores.append(signal.getsignal(signal.SIGTERM))
        signal.raise_signal(signal.SIGTERM)
        pg_ctl_que_para(processo)

    cenario.programar(parada=Programa(ao_terminar=parar_e_receber_o_sinal))

    assert main(["backup"]) == 0

    # Controle positivo: o sinal chegou ao tratador do programa durante a parada, que terminou.
    assert len(tratadores) == 1
    assert tratadores[0] != antes
    assert cenario.executor.de("pg_ctl")[-1].argumentos[1] == "stop"
    assert list(cenario.temporario.iterdir()) == []


# ---------------------------------------------------------------------------
# Falhas antes do dump
# ---------------------------------------------------------------------------


def test_a_chave_invalida_falha_antes_de_conectar_e_aponta_a_posicao(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.monkeypatch.setenv("AGE_RECIPIENTS", "age1primeira age1torta")
    recusada = Programa(codigo=1, erros=('age: error: malformed recipient "age1torta"',))
    cenario.executor.programar("age", Programa(), recusada)

    assert main(["backup"]) == 1

    # O controle positivo é o caminho feliz, que abre o ``psql``.
    assert cenario.executor.de("psql") == []
    assert capsys.readouterr().err == (
        "[configuração] a chave 2 de AGE_RECIPIENTS não é uma chave pública válida do age\n"
        "[configuração] o age saiu com o código 1\n"
        '[configuração] age: error: malformed recipient "age1torta"\n'
        "[resumo] o backup falhou na etapa configuração; nada foi enviado ao bucket\n"
    )


@pytest.mark.parametrize("major", [16, 18], ids=["mais-antiga", "mais-nova"])
def test_a_major_diferente_falha_antes_do_dump_e_nomeia_a_imagem(
    major: int, cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar(psql=Programa(saida=f"{major}0004\n".encode()))

    assert main(["backup"]) == 1

    # Só o ``pg_dump --version`` abriu: o dump não começou, e nada foi enviado.
    assert [p.argumentos for p in cenario.executor.de("pg_dump")] == [("pg_dump", "--version")]
    assert cenario.executor.de("rclone") == []
    assert capsys.readouterr().err == (
        f"[origem] o servidor é do PostgreSQL {major} e esta imagem é a pg17; use a imagem "
        f"ghcr.io/ryanvmorais/copiafiel:pg{major}, da major do servidor\n"
        "[resumo] o backup falhou na etapa origem; nada foi enviado ao bucket\n"
    )


# ---------------------------------------------------------------------------
# Falha de cada processo
# ---------------------------------------------------------------------------


# A saída de erro de uma ferramenta pode repetir um segredo; o log o mascara.
ERRO_COM_SEGREDO = f"erro: senha {SENHA} recusada; chave {CHAVE_SECRETA}"


@dataclass(frozen=True)
class Falha:
    """
    Uma falha programada e o que o log diz dela.

    Attributes:
        troca (str): a etapa do ``Cenario.programar`` que falha.
        programa (Programa): o programa no lugar do feliz.
        etapa (str): a etapa que o log nomeia.
        mensagem (str): a primeira linha da falha no log.
    """

    troca: str
    programa: Programa
    etapa: str
    mensagem: str


FALHAS = [
    Falha(
        "psql",
        Programa(codigo=2, erros=(ERRO_COM_SEGREDO,)),
        "origem",
        "o psql saiu com o código 2",
    ),
    Falha(
        "psql",
        Programa(saida=b"nao sei\n"),
        "origem",
        "o servidor não respondeu a versão (server_version_num)",
    ),
    Falha(
        "versao",
        Programa(codigo=127, erros=(ERRO_COM_SEGREDO,)),
        "origem",
        "o pg_dump saiu com o código 127",
    ),
    Falha(
        "versao",
        Programa(saida=b"pg_dump 17\n"),
        "origem",
        "o pg_dump --version não trouxe a versão do PostgreSQL",
    ),
    Falha(
        "sessao",
        Programa(codigo=2, erros=(ERRO_COM_SEGREDO,)),
        "origem",
        "o psql saiu com o código 2",
    ),
    Falha(
        "sessao",
        Programa(recusa_entrada=True, codigo=2, erros=(ERRO_COM_SEGREDO,)),
        "origem",
        "o psql saiu com o código 2",
    ),
    Falha(
        "sessao",
        Programa(saida=b"nao sei\n" + MARCADOR + b"\n"),
        "origem",
        "a sessão do snapshot respondeu fora do esperado",
    ),
    Falha(
        "dump",
        Programa(saida=DUMP[:1000], codigo=1, erros=(ERRO_COM_SEGREDO,)),
        "dump",
        "o pg_dump saiu com o código 1",
    ),
    Falha(
        "cifra",
        Programa(codigo=1, erros=(ERRO_COM_SEGREDO,), ao_terminar=age_que_grava),
        "cifra",
        "o age saiu com o código 1",
    ),
    Falha(
        "cifra",
        Programa(recusa_entrada=True),
        "cifra",
        "o age parou antes de receber o dump inteiro",
    ),
    Falha(
        "rclone",
        Programa(codigo=1, erros=(ERRO_COM_SEGREDO,)),
        "envio",
        "o rclone saiu com o código 1",
    ),
    Falha("validacao", Programa(ausente=True), "configuração", "[Errno 2]"),
    Falha("rclone", Programa(ausente=True), "envio", "[Errno 2]"),
]


def _id(falha: Falha) -> str:
    """
    O nome do caso no relatório do pytest.

    Args:
        falha (Falha): o caso.

    Returns:
        str: a etapa trocada, o começo da mensagem e, se for o caso, o pipe fechado.
    """
    pipe = "-pipe-fechado" if falha.programa.recusa_entrada else ""
    return f"{falha.troca}-{falha.mensagem[:20]}{pipe}"


@pytest.mark.parametrize("falha", FALHAS, ids=_id)
def test_a_falha_de_cada_processo_sai_com_1_nomeia_a_etapa_e_limpa(
    falha: Falha, cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar(**{falha.troca: falha.programa})

    assert main(["backup"]) == 1

    capturado = capsys.readouterr()
    linhas = capturado.err.splitlines()
    assert linhas[0].startswith(f"[{falha.etapa}] {falha.mensagem}")
    assert linhas[-1] == (
        f"[resumo] o backup falhou na etapa {falha.etapa}; nada foi enviado ao bucket"
    )
    assert "[envio]" not in capturado.out
    assert "[resumo]" not in capturado.out
    for segredo in SEGREDOS:
        assert segredo not in capturado.out + capturado.err
    assert list(cenario.temporario.iterdir()) == []
    assert cenario.executor.vivos == []


def test_o_age_que_para_e_a_falha_nomeada_mesmo_com_o_pg_dump_falhando_junto(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    # Sem o ``age`` lendo, o ``pg_dump`` real fica preso na escrita: esperar por ele primeiro
    # travaria o backup, e o erro dele é só consequência.
    cenario.programar(
        cifra=Programa(codigo=1, erros=("age: error: no space",), recusa_entrada=True),
        dump=Programa(saida=DUMP, codigo=1, erros=("pg_dump: error: broken pipe",)),
    )

    assert main(["backup"]) == 1
    assert capsys.readouterr().err == (
        "[cifra] o age saiu com o código 1\n"
        "[cifra] age: error: no space\n"
        "[resumo] o backup falhou na etapa cifra; nada foi enviado ao bucket\n"
    )


def test_a_saida_de_erro_da_ferramenta_entra_no_log_mascarada(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    # Controle do teste acima: a linha da ferramenta chega ao log, com os segredos trocados.
    cenario.programar(dump=Programa(codigo=1, erros=(ERRO_COM_SEGREDO,)))

    assert main(["backup"]) == 1

    assert "[dump] erro: senha *** recusada; chave ***\n" in capsys.readouterr().err


def test_o_diretorio_que_nao_sai_aparece_no_log(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar()

    def recusar(caminho: str) -> None:
        raise PermissionError(13, "Permission denied", caminho)

    cenario.monkeypatch.setattr(shutil, "rmtree", recusar)

    assert main(["backup"]) == 0
    assert "[limpeza] o diretório da execução não foi apagado: [Errno 13]" in (
        capsys.readouterr().err
    )


# ---------------------------------------------------------------------------
# Segredos
# ---------------------------------------------------------------------------


def test_cada_segredo_vai_so_para_o_ambiente_de_quem_o_usa(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar()

    assert main(["backup"]) == 0

    capturado = capsys.readouterr()
    assert capturado.out != ""
    for segredo in SEGREDOS:
        assert segredo not in capturado.out + capturado.err

    for processo in cenario.executor.abertos:
        for segredo in SEGREDOS:
            assert all(segredo not in argumento for argumento in processo.argumentos)

    major, sessao_do_snapshot, *do_temporario = cenario.executor.de("psql")
    versao, dump = cenario.executor.de("pg_dump")
    rclone = _rclone(cenario)
    for processo in cenario.executor.abertos:
        # Todos os valores juntos: o segredo dentro de um valor maior, como a URL, também conta.
        ambiente = "\n".join(processo.ambiente.values())
        com_senha = processo in (major, sessao_do_snapshot, dump)
        com_chaves = processo is rclone
        assert (SENHA in ambiente) == com_senha, processo.argumentos
        assert (CHAVE_ID in ambiente) == com_chaves, processo.argumentos
        assert (CHAVE_SECRETA in ambiente) == com_chaves, processo.argumentos

    # Controle positivo: cada segredo chegou à variável de quem o usa.
    assert dump.ambiente["PGPASSWORD"] == SENHA
    assert sessao_do_snapshot.ambiente["PGPASSWORD"] == SENHA
    assert dump.ambiente["PGSSLMODE"] == "require"
    assert rclone.ambiente["RCLONE_CONFIG_DESTINO_SECRET_ACCESS_KEY"] == CHAVE_SECRETA
    assert "PGPASSWORD" not in versao.ambiente

    # O Postgres temporário fala só pelo socket do diretório da execução, sem segredo nenhum.
    temporarios = [
        *do_temporario,
        *cenario.executor.de("initdb"),
        *cenario.executor.de("pg_ctl"),
        _restauracao(cenario),
    ]
    assert len(temporarios) == 6
    for processo in temporarios:
        assert "PGPASSWORD" not in processo.ambiente
        if processo.argumentos[:2] == ("pg_ctl", "start"):
            # O servidor sobe sem a conexão padrão, que só os clientes usam.
            assert "PGHOST" not in processo.ambiente
        else:
            assert Path(processo.ambiente["PGHOST"]).parent == cenario.temporario
