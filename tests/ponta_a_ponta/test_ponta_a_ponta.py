"""
A imagem de uma major faz o backup de um Postgres real, e o roteiro do README o recupera.

O teste roda a imagem construída como o agendador a roda (RF-12): contra um ``postgres`` de
origem com dados conhecidos, com o versitygw no papel do bucket (ADR-12), as chaves geradas pelo
``age-keygen`` da própria imagem e o bucket criado pelo ``rclone`` dela. Depois executa o bloco
de recuperação do ``README.md``, como está (ADR-15), contra um Postgres novo, e compara as
contagens com as da origem (RF-11). Uma origem de outra major sai com o código 1 e não envia
nada (RF-03).
Pula sem ``COPIAFIEL_PONTA_A_PONTA=1``; com ele, ``COPIAFIEL_MAJOR`` diz a major, e a imagem é
``copiafiel:pg<major>`` (ou a de ``COPIAFIEL_IMAGEM``). O CI roda um job por major.
Isolamento: tudo acontece numa rede Docker própria, sem sair dela. Cada contêiner leva o rótulo da
execução e sai pelo nome no fim, nunca por limpeza em massa. As únicas esperas reais são a dos
servidores subirem, com prazo.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import pytest
from recuperacao import bloco_de_recuperacao

from copiafiel import __version__

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, dois níveis acima desta pasta.
_RAIZ = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    os.environ.get("COPIAFIEL_PONTA_A_PONTA") != "1",
    reason="o ponta a ponta roda com COPIAFIEL_PONTA_A_PONTA=1 e a imagem construída",
)

# O S3 local, fixado por digest. Fica fora do Dependabot (está num .py): ao subir a versão,
# troque a tag e o digest juntos, depois da espera de 7 dias do projeto.
_VERSITYGW = (
    "versity/versitygw:v1.12.0"
    "@sha256:6c597c8e9f7aa4ea25ebc1c414349949d1b385a08eac84705e1ec2a876bb8158"
)

# O diretório temporário de dentro dos contêineres, gravável pelo usuário postgres da imagem.
_TMP = "/tmp"  # noqa: S108 - caminho dentro do contêiner, que nasce e morre com o teste

# O rótulo que marca cada contêiner da execução.
_ROTULO = "copiafiel.ponta-a-ponta"

# A senha da origem e do destino, com caracteres que a URL precisa codificar.
_SENHA = "s3nh@/forte:çã"

# A credencial do versitygw, que o backup e a recuperação recebem como as de um provedor.
_CHAVE_S3 = "copiafiel-teste"
_SEGREDO_S3 = "segredo-do-versitygw-so-para-teste"

# A região do versitygw. Como a AWS, ele recusa a assinatura feita para outra região, e o
# padrão do copiafiel, `auto`, é o do R2: o teste define a S3_REGION como quem usa AWS ou B2.
_REGIAO = "us-east-1"

# O banco de origem; o nome vira a pasta do objeto no bucket.
_BANCO = "loja"

# Os dados conhecidos: dois schemas, chave estrangeira, índice, view materializada e acentos; e
# o que a prova, com o papel sem superusuário, precisa atravessar: uma extensão que só o
# superusuário cria, uma tabela cuja política esconde tudo até do dono e uma publicação de todas
# as tabelas.
_DADOS = """
CREATE EXTENSION pg_stat_statements;
CREATE PUBLICATION todas FOR ALL TABLES;
CREATE SCHEMA cadastro;
CREATE SCHEMA vendas;
CREATE TABLE cadastro.cliente (id integer PRIMARY KEY, nome text NOT NULL);
CREATE TABLE vendas.pedido (
    id integer PRIMARY KEY,
    cliente_id integer NOT NULL REFERENCES cadastro.cliente (id),
    valor numeric(10, 2) NOT NULL
);
CREATE INDEX pedido_por_cliente ON vendas.pedido (cliente_id);
INSERT INTO cadastro.cliente
    SELECT g, 'Cliente ' || g || ': Conceição Ávila, açaí' FROM generate_series(1, 300) AS g;
INSERT INTO vendas.pedido SELECT g, g % 300 + 1, g * 1.5 FROM generate_series(1, 1200) AS g;
CREATE MATERIALIZED VIEW vendas.total_por_cliente AS
    SELECT cliente_id, sum(valor) AS total FROM vendas.pedido GROUP BY cliente_id;
CREATE TABLE cadastro.nota (id integer PRIMARY KEY, texto text NOT NULL);
INSERT INTO cadastro.nota SELECT g, 'nota ' || g FROM generate_series(1, 40) AS g;
ALTER TABLE cadastro.nota ENABLE ROW LEVEL SECURITY;
ALTER TABLE cadastro.nota FORCE ROW LEVEL SECURITY;
CREATE POLICY nenhuma ON cadastro.nota USING (false);
"""

# O retrato de um banco: as contagens e o resumo dos nomes acentuados, uma linha por item.
_RETRATO = """
SELECT 'cadastro.cliente', count(*)::text FROM cadastro.cliente
UNION ALL SELECT 'vendas.pedido', count(*)::text FROM vendas.pedido
UNION ALL SELECT 'vendas.total_por_cliente', count(*)::text FROM vendas.total_por_cliente
UNION ALL SELECT 'cadastro.nota', count(*)::text FROM cadastro.nota
UNION ALL SELECT 'md5 dos nomes', md5(string_agg(nome, ',' ORDER BY id)) FROM cadastro.cliente;
"""

# O retrato esperado, calculado aqui e não lido da origem.
_ESPERADO = {
    "cadastro.cliente": "300",
    "vendas.pedido": "1200",
    "vendas.total_por_cliente": "300",
    "cadastro.nota": "40",
    "md5 dos nomes": hashlib.md5(
        ",".join(f"Cliente {g}: Conceição Ávila, açaí" for g in range(1, 301)).encode(),
        usedforsecurity=False,
    ).hexdigest(),
}

# Quanto um servidor tem para subir, e de quanto em quanto tempo se pergunta.
_PRAZO_PARA_SUBIR = 90.0
_INTERVALO = 0.5

# Quanto um comando do Docker pode levar (o backup inclusive).
_PRAZO_DO_COMANDO = 600


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _docker(
    *argumentos: str, entrada: bytes | None = None, variaveis: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    """
    Roda um comando do Docker, sem conferir o código de saída.

    Args:
        *argumentos (str): O que vem depois de ``docker``.
        entrada (bytes | None): O que vai para a entrada padrão.
        variaveis (dict[str, str] | None): Variáveis que o ``-e NOME`` repassa ao contêiner, sem
            o valor aparecer nos argumentos.

    Returns:
        subprocess.CompletedProcess[bytes]: O código, a saída e a saída de erro.
    """
    ambiente = {**os.environ, **(variaveis or {})}
    return subprocess.run(  # noqa: S603 - os argumentos são montados pelo teste
        ["docker", *argumentos],  # noqa: S607 - o docker do PATH, como no CI
        input=entrada,
        capture_output=True,
        env=ambiente,
        timeout=_PRAZO_DO_COMANDO,
        check=False,
    )


def _saida(resultado: subprocess.CompletedProcess[bytes]) -> str:
    """
    Junta a saída e a saída de erro de um comando, para a mensagem de uma asserção.

    Args:
        resultado (subprocess.CompletedProcess[bytes]): O comando que rodou.

    Returns:
        str: As duas saídas, decodificadas.
    """
    texto = resultado.stdout + resultado.stderr
    return texto.decode("utf-8", errors="replace")


def _sem_erro(resultado: subprocess.CompletedProcess[bytes]) -> str:
    """
    Confere que um comando saiu com 0.

    Args:
        resultado (subprocess.CompletedProcess[bytes]): O comando que rodou.

    Returns:
        str: A saída padrão, decodificada.
    """
    assert resultado.returncode == 0, _saida(resultado)
    return resultado.stdout.decode("utf-8")


def _imagem_do_postgres(major: int) -> str:
    """
    Lê, do Dockerfile da major, a imagem oficial do Postgres, com o digest.

    Args:
        major (int): A major.

    Returns:
        str: A referência do ``FROM``, como ``postgres:17-trixie@sha256:...``.
    """
    dockerfile = _RAIZ / "docker" / f"pg{major}" / "Dockerfile"
    linhas = dockerfile.read_text(encoding="utf-8").splitlines()
    return next(x.removeprefix("FROM ") for x in linhas if x.startswith("FROM "))


def _opcoes(variaveis: dict[str, str]) -> list[str]:
    """
    Monta um ``-e NOME`` por variável.

    Args:
        variaveis (dict[str, str]): As variáveis do contêiner.

    Returns:
        list[str]: Os argumentos do ``docker run``.
    """
    return [x for nome in variaveis for x in ("-e", nome)]


@dataclass
class _Execucao:
    """
    A rede, o S3 local e as chaves de uma execução, com os contêineres a remover no fim.

    Attributes:
        major (int): A major da imagem testada.
        imagem (str): A imagem do copiafiel.
        marca (str): O valor do rótulo e o miolo dos nomes.
        publica (str): A chave pública do age, o destinatário do backup.
        identidade (bytes): O arquivo da chave privada, como o ``age-keygen`` o escreve.
        conteineres (list[str]): Os nomes criados, removidos no fim.
    """

    major: int
    imagem: str
    marca: str = field(default_factory=lambda: secrets.token_hex(4))
    publica: str = ""
    identidade: bytes = b""
    conteineres: list[str] = field(default_factory=list)

    @property
    def rede(self) -> str:
        """
        Dá o nome da rede da execução.

        Returns:
            str: O nome.
        """
        return f"copiafiel-pap-{self.marca}"

    @property
    def s3(self) -> str:
        """
        Dá o nome do contêiner do versitygw, que é também o host do endpoint.

        Returns:
            str: O nome.
        """
        return f"{self.rede}-s3"

    def novo_nome(self, papel: str, nome: str | None = None) -> list[str]:
        """
        Dá nome e rótulo a um contêiner e o registra para a remoção.

        Args:
            papel (str): O que o contêiner faz, como ``origem``.
            nome (str | None): Um nome fixo; sem ele, o nome sai do papel e de um contador.

        Returns:
            list[str]: Os argumentos ``--name``, ``--label`` e ``--network`` do ``docker run``.
        """
        nome = nome or f"{self.rede}-{papel}-{len(self.conteineres)}"
        self.conteineres.append(nome)
        return ["--name", nome, "--label", f"{_ROTULO}={self.marca}", "--network", self.rede]

    def variaveis_do_rclone(self) -> dict[str, str]:
        """
        Monta o remote ``teste``, que aponta o versitygw.

        Returns:
            dict[str, str]: As variáveis ``RCLONE_CONFIG_TESTE_*``.
        """
        return {
            "RCLONE_CONFIG_TESTE_TYPE": "s3",
            "RCLONE_CONFIG_TESTE_PROVIDER": "Other",
            "RCLONE_CONFIG_TESTE_ENDPOINT": f"http://{self.s3}:7070",
            "RCLONE_CONFIG_TESTE_ACCESS_KEY_ID": _CHAVE_S3,
            "RCLONE_CONFIG_TESTE_SECRET_ACCESS_KEY": _SEGREDO_S3,
        }

    def rclone(self, *argumentos: str) -> subprocess.CompletedProcess[bytes]:
        """
        Roda o ``rclone`` da imagem testada contra o remote ``teste``.

        Args:
            *argumentos (str): O subcomando e os argumentos.

        Returns:
            subprocess.CompletedProcess[bytes]: O resultado, sem conferência.
        """
        variaveis = self.variaveis_do_rclone()
        return _docker(
            "run",
            "--rm",
            *self.novo_nome("rclone"),
            *_opcoes(variaveis),
            "--entrypoint",
            "rclone",
            self.imagem,
            *argumentos,
            variaveis=variaveis,
        )

    def criar_bucket(self, bucket: str) -> None:
        """
        Cria um bucket, esperando o versitygw responder.

        Args:
            bucket (str): O nome.
        """
        limite = time.monotonic() + _PRAZO_PARA_SUBIR
        while True:
            resultado = self.rclone("mkdir", f"teste:{bucket}", "--retries", "1")
            if resultado.returncode == 0 or time.monotonic() > limite:
                break
            time.sleep(_INTERVALO)
        _sem_erro(resultado)

    def subir_postgres(self, papel: str, major: int, banco: str) -> str:
        """
        Sobe um Postgres oficial na rede e espera ele aceitar conexão TCP.

        Args:
            papel (str): ``origem`` ou ``destino``.
            major (int): A major do servidor.
            banco (str): O banco criado ao subir.

        Returns:
            str: O nome do contêiner, que é também o host na rede.
        """
        argumentos = self.novo_nome(papel)
        nome = argumentos[1]
        variaveis = {"POSTGRES_PASSWORD": _SENHA, "POSTGRES_DB": banco}
        _sem_erro(
            _docker(
                "run",
                "-d",
                *argumentos,
                *_opcoes(variaveis),
                _imagem_do_postgres(major),
                variaveis=variaveis,
            )
        )
        # O entrypoint da imagem oficial sobe antes um servidor só por socket, para criar o
        # banco; só o servidor definitivo atende por TCP.
        limite = time.monotonic() + _PRAZO_PARA_SUBIR
        while True:
            pronto = _docker("exec", nome, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
            if pronto.returncode == 0 or time.monotonic() > limite:
                break
            time.sleep(_INTERVALO)
        _sem_erro(pronto)
        return nome


def _psql(conteiner: str, banco: str, sql: str) -> str:
    """
    Roda SQL no ``psql`` de dentro de um contêiner do Postgres, parando no primeiro erro.

    Args:
        conteiner (str): O nome do contêiner.
        banco (str): O banco.
        sql (str): Os comandos.

    Returns:
        str: A saída sem alinhamento, um registro por linha.
    """
    return _sem_erro(
        _docker(
            "exec",
            "-i",
            conteiner,
            "psql",
            "-X",
            "-q",
            "-A",
            "-t",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "postgres",
            "-d",
            banco,
            entrada=sql.encode("utf-8"),
        )
    )


def _retrato(conteiner: str, banco: str) -> dict[str, str]:
    """
    Tira o retrato de um banco: as contagens e o resumo dos nomes.

    Args:
        conteiner (str): O contêiner do Postgres.
        banco (str): O banco.

    Returns:
        dict[str, str]: O valor de cada item do retrato.
    """
    linhas = _psql(conteiner, banco, _RETRATO).splitlines()
    return dict(linha.split("|", 1) for linha in linhas)


def _url(host: str, banco: str) -> str:
    """
    Monta a URL de um banco da rede, com a senha codificada.

    Args:
        host (str): O nome do contêiner.
        banco (str): O banco.

    Returns:
        str: A URL ``postgresql://``.
    """
    return f"postgresql://postgres:{quote(_SENHA, safe='')}@{host}:5432/{banco}?sslmode=disable"


def _rodar_backup(
    execucao: _Execucao, origem: str, bucket: str
) -> subprocess.CompletedProcess[bytes]:
    """
    Roda a imagem como o agendador a roda: só as variáveis, sem comando.

    Args:
        execucao (_Execucao): A rede, o S3 local e as chaves.
        origem (str): O contêiner do Postgres de origem.
        bucket (str): O bucket de destino.

    Returns:
        subprocess.CompletedProcess[bytes]: O resultado, sem conferência.
    """
    variaveis = {
        "DATABASE_URL": _url(origem, _BANCO),
        "AGE_RECIPIENTS": execucao.publica,
        "S3_ENDPOINT": f"http://{execucao.s3}:7070",
        "S3_BUCKET": bucket,
        "S3_REGION": _REGIAO,
        "S3_ACCESS_KEY_ID": _CHAVE_S3,
        "S3_SECRET_ACCESS_KEY": _SEGREDO_S3,
    }
    return _docker(
        "run",
        "--rm",
        *execucao.novo_nome("backup"),
        *_opcoes(variaveis),
        execucao.imagem,
        variaveis=variaveis,
    )


# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def execucao() -> Iterator[_Execucao]:
    """
    Cria a rede, sobe o versitygw e gera as chaves; no fim, remove tudo pelo nome.

    Yields:
        _Execucao: O que os testes compartilham.
    """
    major = int(os.environ["COPIAFIEL_MAJOR"])
    imagem = os.environ.get("COPIAFIEL_IMAGEM", f"copiafiel:pg{major}")
    atual = _Execucao(major=major, imagem=imagem)
    _sem_erro(_docker("network", "create", "--label", f"{_ROTULO}={atual.marca}", atual.rede))
    try:
        variaveis = {"ROOT_ACCESS_KEY_ID": _CHAVE_S3, "ROOT_SECRET_ACCESS_KEY": _SEGREDO_S3}
        _sem_erro(
            _docker(
                "run",
                "-d",
                *atual.novo_nome("s3", atual.s3),
                *_opcoes(variaveis),
                _VERSITYGW,
                "posix",
                _TMP,
                variaveis=variaveis,
            )
        )
        chaves = _docker(
            "run", "--rm", *atual.novo_nome("chaves"), "--entrypoint", "age-keygen", imagem
        )
        atual.identidade = chaves.stdout
        publica = re.search(r"^# public key: (age1\w+)$", _sem_erro(chaves), re.MULTILINE)
        assert publica is not None, _saida(chaves)
        atual.publica = publica.group(1)
        yield atual
    finally:
        _docker("rm", "--force", "--volumes", *atual.conteineres)
        _docker("network", "rm", atual.rede)


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------


def test_a_imagem_faz_o_backup_e_o_roteiro_do_readme_o_recupera(execucao: _Execucao) -> None:
    major = execucao.major
    origem = execucao.subir_postgres("origem", major, _BANCO)
    _psql(origem, _BANCO, _DADOS)
    execucao.criar_bucket("backups")

    backup = _rodar_backup(execucao, origem, "backups")
    assert backup.returncode == 0, _saida(backup)
    linhas_do_log = backup.stdout.decode("utf-8").splitlines()
    assert linhas_do_log[0] == f"[versão] copiafiel {__version__}"
    # A prova contou as tabelas de verdade: uma consulta que não achasse nenhuma daria zero dos
    # dois lados, contagens iguais e código 0.
    assert "[prova] 3 tabelas, 1.540 linhas, contagens iguais à origem" in linhas_do_log

    # Um objeto só, com o nome do padrão, cifrado pelo age.
    objetos = _sem_erro(execucao.rclone("lsf", "-R", "--files-only", "teste:backups")).split()
    padrao = rf"{_BANCO}/\d{{4}}-\d\d-\d\dT\d\d-\d\d-\d\dZ-[0-9a-f]{{6}}\.pg{major}\.dump\.age"
    assert len(objetos) == 1, objetos
    assert re.fullmatch(padrao, objetos[0]), objetos[0]
    cabecalho = execucao.rclone("cat", "--count", "22", f"teste:backups/{objetos[0]}")
    assert cabecalho.returncode == 0, _saida(cabecalho)
    assert cabecalho.stdout == b"age-encryption.org/v1\n"

    # O bloco do README, como está, num contêiner com as três ferramentas; a chave privada chega
    # pela entrada padrão e vira o arquivo do AGE_IDENTITY.
    destino = execucao.subir_postgres("destino", major, "restaurado")
    variaveis = {
        "S3_ENDPOINT": f"http://{execucao.s3}:7070",
        "S3_BUCKET": "backups",
        "S3_REGION": _REGIAO,
        "S3_ACCESS_KEY_ID": _CHAVE_S3,
        "S3_SECRET_ACCESS_KEY": _SEGREDO_S3,
        "BACKUP_OBJECT": objetos[0],
        "AGE_IDENTITY": f"{_TMP}/identidade.txt",
        "RESTORE_DATABASE_URL": _url(destino, "restaurado"),
        "BLOCO": bloco_de_recuperacao("README.md"),
    }
    recuperacao = _docker(
        "run",
        "-i",
        "--rm",
        *execucao.novo_nome("recuperacao"),
        "--workdir",
        _TMP,
        *_opcoes(variaveis),
        "--entrypoint",
        "bash",
        execucao.imagem,
        "-c",
        'umask 077 && cat > "$AGE_IDENTITY" && exec bash -euo pipefail -c "$BLOCO"',
        entrada=execucao.identidade,
        variaveis=variaveis,
    )
    assert recuperacao.returncode == 0, _saida(recuperacao)

    assert _retrato(origem, _BANCO) == _ESPERADO
    assert _retrato(destino, "restaurado") == _ESPERADO


def test_a_origem_de_outra_major_sai_com_1_e_nao_envia_nada(execucao: _Execucao) -> None:
    outra = 17 if execucao.major == 16 else 16
    origem = execucao.subir_postgres("outra-major", outra, _BANCO)
    execucao.criar_bucket("outra-major")

    backup = _rodar_backup(execucao, origem, "outra-major")

    assert backup.returncode == 1, _saida(backup)
    assert (
        f"o servidor é do PostgreSQL {outra} e esta imagem é a pg{execucao.major}"
        in backup.stderr.decode("utf-8")
    )
    # Controle positivo: o bucket existe e a listagem funciona (num bucket que não existe, o
    # rclone sai com 3); vazia, ela diz que nada foi enviado.
    listagem = execucao.rclone("lsf", "-R", "teste:outra-major")
    assert listagem.returncode == 0, _saida(listagem)
    assert listagem.stdout == b""
