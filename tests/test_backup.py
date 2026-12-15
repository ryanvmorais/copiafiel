"""
Testes do backup pela linha de comando (``main(["backup"])``), com os processos falsos.

Cada teste define as variáveis por ``monkeypatch``, aponta o diretório temporário do ``tempfile``
para o ``tmp_path`` e programa as ferramentas: o ``age`` falso grava o arquivo cifrado, e o
``rclone`` falso olha o disco na hora do envio. Nenhum processo de verdade é criado, e nada toca a
rede.
"""

from __future__ import annotations

import re
import shutil
import stat
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from falsos import ExecutorFalso, ProcessoFalso, Programa

from copiafiel import envio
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


@dataclass
class Envio:
    """
    O que o ``rclone`` falso viu no disco, na hora do envio.

    Attributes:
        conteudo (bytes | None): o arquivo enviado, ou ``None`` se ele não existia.
        permissao (int | None): os bits de permissão do diretório do arquivo.
    """

    conteudo: bytes | None = None
    permissao: int | None = None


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


def rclone_que_olha(visto: Envio) -> Callable[[ProcessoFalso], None]:
    """
    Monta o efeito do ``rclone`` falso, que anota o arquivo de origem na hora do envio.

    Args:
        visto (Envio): onde anotar.

    Returns:
        Callable[[ProcessoFalso], None]: o efeito.
    """

    def olhar(processo: ProcessoFalso) -> None:
        origem = Path(processo.argumentos[2])
        if origem.exists():
            visto.conteudo = origem.read_bytes()
            visto.permissao = stat.S_IMODE(origem.parent.stat().st_mode)

    return olhar


@dataclass
class Cenario:
    """
    O ambiente de um teste do backup.

    Attributes:
        executor (ExecutorFalso): os processos falsos.
        temporario (Path): o diretório temporário do ``tempfile``.
        visto (Envio): o que o ``rclone`` falso viu.
        monkeypatch (pytest.MonkeyPatch): para o teste mudar uma variável.
    """

    executor: ExecutorFalso
    temporario: Path
    visto: Envio
    monkeypatch: pytest.MonkeyPatch

    def programar(self, **trocas: Programa) -> None:
        """
        Programa as ferramentas do caminho feliz, com as trocas que o teste pedir.

        Args:
            **trocas (Programa): por etapa (``validacao``, ``psql``, ``versao``, ``dump``,
                ``cifra``, ``rclone``), o programa no lugar do feliz.
        """
        felizes = {
            "validacao": Programa(saida=CABECALHO_DO_AGE),
            "psql": Programa(saida=VERSAO_DO_SERVIDOR),
            "versao": Programa(saida=VERSAO_DO_PG_DUMP),
            "dump": Programa(saida=DUMP),
            "cifra": Programa(ao_terminar=age_que_grava),
            "rclone": Programa(ao_terminar=rclone_que_olha(self.visto)),
        }
        programas = {**felizes, **trocas}
        self.executor.programar("age", programas["validacao"], programas["cifra"])
        self.executor.programar("psql", programas["psql"])
        self.executor.programar("pg_dump", programas["versao"], programas["dump"])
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
    return Cenario(executor_falso, temporario, Envio(), monkeypatch)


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

    # A ordem: as chaves antes de conectar, a major antes do dump, o envio no fim.
    abertos = [p.argumentos[:2] for p in cenario.executor.abertos]
    assert abertos == [
        ("age", "--encrypt"),
        ("psql", "--no-psqlrc"),
        ("pg_dump", "--version"),
        ("pg_dump", "--format=custom"),
        ("age", "--encrypt"),
        ("rclone", "copyto"),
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
    assert linhas[0] == "[origem] servidor 17.6, imagem pg17, banco railway"
    assert re.fullmatch(r"\[dump\] 2\.304\.005 bytes em \d+ s", linhas[1])
    assert linhas[2] == f"[envio] {objeto}, " + f"{tamanho:,} bytes".replace(",", ".")
    assert re.fullmatch(r"\[resumo\] backup concluído em \d+ s", linhas[3])
    assert len(linhas) == 4


def test_o_arquivo_cifrado_existe_no_envio_e_nada_sobra_depois(cenario: Cenario) -> None:
    cenario.programar()

    assert main(["backup"]) == 0

    # Controle positivo do "nada sobra": o arquivo cifrado estava lá na hora do envio.
    assert cenario.visto.conteudo == CABECALHO_DO_AGE + DUMP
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


def test_a_major_diferente_falha_antes_do_dump_e_nomeia_a_imagem(
    cenario: Cenario, capsys: pytest.CaptureFixture[str]
) -> None:
    cenario.programar(psql=Programa(saida=b"160004\n"))

    assert main(["backup"]) == 1

    # Só o ``pg_dump --version`` abriu: o dump não começou, e nada foi enviado.
    assert [p.argumentos for p in cenario.executor.de("pg_dump")] == [("pg_dump", "--version")]
    assert cenario.executor.de("rclone") == []
    assert capsys.readouterr().err == (
        "[origem] o servidor é do PostgreSQL 16 e esta imagem é a pg17; use a imagem "
        "copiafiel:pg16, da major do servidor\n"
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


@pytest.mark.parametrize("falha", FALHAS, ids=lambda f: f"{f.troca}-{f.mensagem[:20]}")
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

    psql, versao, dump = (
        cenario.executor.de("psql")[0],
        *cenario.executor.de("pg_dump"),
    )
    rclone = _rclone(cenario)
    for processo in cenario.executor.abertos:
        ambiente = processo.ambiente.values()
        com_senha = processo in (psql, dump)
        com_chaves = processo is rclone
        assert (SENHA in ambiente) == com_senha, processo.argumentos
        assert (CHAVE_ID in ambiente) == com_chaves, processo.argumentos
        assert (CHAVE_SECRETA in ambiente) == com_chaves, processo.argumentos

    # Controle positivo: cada segredo chegou à variável de quem o usa.
    assert dump.ambiente["PGPASSWORD"] == SENHA
    assert dump.ambiente["PGSSLMODE"] == "require"
    assert rclone.ambiente["RCLONE_CONFIG_DESTINO_SECRET_ACCESS_KEY"] == CHAVE_SECRETA
    assert "PGPASSWORD" not in versao.ambiente
