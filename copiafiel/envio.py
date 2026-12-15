"""
O envio do arquivo cifrado: o nome do objeto e o ``rclone``.

O programa nunca lê o bucket (ADR-8): o nome de cada objeto traz a data, a hora e 6 hexadecimais
aleatórios, e o ``rclone`` envia sem conferir o bucket nem o destino. Assim a credencial só
precisa gravar, e nenhum objeto que já existia é sobrescrito.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime

from copiafiel.configuracao import Configuracao
from copiafiel.processos import Executor, rodar

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A etapa que as falhas daqui nomeiam no log.
ETAPA = "envio"

# O executável, achado pelo ``PATH`` do ambiente do processo.
RCLONE = "rclone"

# O remote que o ``Configuracao.ambiente_rclone`` define pelas ``RCLONE_CONFIG_DESTINO_*``.
REMOTE = "destino"

# Sem conferir nem criar o bucket, sem ler o destino antes e sem o HEAD depois: a credencial que
# só grava basta (ADR-8).
_SEM_LEITURA = ("--s3-no-check-bucket", "--no-check-dest", "--s3-no-head")

# O que o nome do banco pode trazer para o nome do objeto; o resto vira ``_``.
_FORA_DO_NOME = re.compile(r"[^A-Za-z0-9_.-]")


# ---------------------------------------------------------------------------
# Nome
# ---------------------------------------------------------------------------


def nome_do_objeto(prefixo: str, banco: str, major: int, momento: datetime) -> str:
    """
    Monta o nome único do objeto.

    Args:
        prefixo (str): o ``S3_PREFIX``, usado como veio.
        banco (str): o nome do banco de origem.
        major (int): a major do PostgreSQL do dump.
        momento (datetime): a data e a hora da execução, em UTC.

    Returns:
        str: ``<prefixo><banco>/<AAAA-MM-DDTHH-MM-SSZ>-<6 hex>.pg<NN>.dump.age``.
    """
    pasta = _FORA_DO_NOME.sub("_", banco)
    carimbo = momento.strftime("%Y-%m-%dT%H-%M-%SZ")
    return f"{prefixo}{pasta}/{carimbo}-{secrets.token_hex(3)}.pg{major}.dump.age"


# ---------------------------------------------------------------------------
# Envio
# ---------------------------------------------------------------------------


def enviar(executor: Executor, configuracao: Configuracao, arquivo: str, objeto: str) -> None:
    """
    Envia o arquivo cifrado ao bucket com o ``rclone copyto``.

    Args:
        executor (Executor): quem abre o processo.
        configuracao (Configuracao): o destino e as chaves, que vão só no ambiente.
        arquivo (str): o caminho do arquivo cifrado.
        objeto (str): o nome do objeto no bucket.

    Raises:
        FalhaNaEtapa: o ``rclone`` saiu com código diferente de 0.
    """
    destino = f"{REMOTE}:{configuracao.armazenamento.bucket}/{objeto}"
    rodar(
        executor,
        [RCLONE, "copyto", arquivo, destino, *_SEM_LEITURA],
        configuracao.ambiente_rclone(),
        etapa=ETAPA,
    )
