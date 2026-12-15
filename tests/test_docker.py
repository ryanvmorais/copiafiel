"""
Testes que mantêm as quatro imagens iguais, cada uma presa à própria major.

Os Dockerfiles de ``docker/pgNN/`` só podem diferir na linha ``FROM`` (ADR-3): o resto mora no
``docker/instalar.sh``. Uma mudança feita num só deles, ou um ``FROM`` copiado de outra pasta,
faria uma imagem rodar o ``pg_dump`` de outra major ou sem o que as outras têm. O Dependabot
precisa de um bloco por pasta para subir o digest de cada uma.
Isolamento: os arquivos são lidos como texto; nada é construído nem fala com a rede.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A raiz do repositório, um nível acima da pasta de testes.
_RAIZ = Path(__file__).resolve().parents[1]

# As majors suportadas (RF-12), escritas aqui e não lidas das pastas: uma pasta apagada falha.
_MAJORS = [16, 17, 18, 19]

# O FROM esperado: a imagem oficial da major, no Debian 13, fixada por digest.
_FROM = re.compile(r"^FROM postgres:(\d+)-trixie@sha256:[0-9a-f]{64}$")


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _dockerfile(major: int) -> list[str]:
    """
    Lê as linhas do Dockerfile de uma major.

    Args:
        major (int): A major da pasta.

    Returns:
        list[str]: As linhas do arquivo.
    """
    return (_RAIZ / "docker" / f"pg{major}" / "Dockerfile").read_text(encoding="utf-8").splitlines()


def _fora_do_from(linhas: list[str]) -> list[str]:
    """
    Tira as linhas ``FROM`` de um Dockerfile.

    Args:
        linhas (list[str]): As linhas do arquivo.

    Returns:
        list[str]: O resto, na ordem.
    """
    return [x for x in linhas if not x.startswith("FROM ")]


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("major", _MAJORS[1:])
def test_os_dockerfiles_sao_iguais_fora_do_from(major: int) -> None:
    referencia = _fora_do_from(_dockerfile(_MAJORS[0]))

    # Controle positivo: sobra o bastante para a comparação querer dizer algo.
    assert any(x.startswith("RUN ") for x in referencia)
    assert _fora_do_from(_dockerfile(major)) == referencia


@pytest.mark.parametrize("major", _MAJORS)
def test_cada_dockerfile_parte_da_propria_major_fixada_por_digest(major: int) -> None:
    linhas_from = [x for x in _dockerfile(major) if x.startswith("FROM ")]

    assert len(linhas_from) == 1
    achado = _FROM.match(linhas_from[0])
    assert achado is not None, linhas_from[0]
    assert int(achado.group(1)) == major


def test_o_dependabot_tem_um_bloco_docker_por_major() -> None:
    texto = (_RAIZ / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    blocos = re.findall(r'package-ecosystem: "docker"\n\s+directory: "([^"]+)"', texto)

    assert blocos == [f"/docker/pg{major}" for major in _MAJORS]
