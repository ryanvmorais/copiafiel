"""
Reprova a auditoria de dependências só com severidade alta, crítica ou desconhecida.

O pip-audit sai com erro em qualquer aviso, de qualquer severidade, e não informa a severidade. Este
script lê o relatório JSON dele, consulta a severidade de cada aviso na API do OSV e só reprova com
alta ou crítica: é a severidade que justifica atualizar antes da espera de 7 dias das dependências.
Baixa e moderada saem no log e esperam a atualização normal. Aviso sem severidade conhecida (nenhum
registro GHSA, ou a consulta falhou) também reprova: sem o dado, o script não presume que é leve.

A severidade é a do GitHub Advisory Database, o campo ``database_specific.severity`` do registro
GHSA no OSV; um aviso PYSEC ou CVE é procurado pelos aliases. Usa só a biblioteca-padrão.

Uso::

    uvx pip-audit --requirement requisitos.txt --format json --output auditoria.json || true
    uv run --no-project scripts/auditoria_severidade.py auditoria.json

Saída: 0 sem aviso alto, crítico ou desconhecido; 1 com algum; 2 quando o relatório falta ou não é
o JSON do pip-audit.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# O registro de um aviso na API do OSV, pelo identificador (GHSA, PYSEC ou CVE).
URL_DO_OSV: Final = "https://api.osv.dev/v1/vulns/{}"

# Quanto uma consulta ao OSV pode levar: ele responde em menos de um segundo, e 30 s cobrem uma rede
# ruim sem deixar o job parado. Consulta que estoura vira severidade desconhecida, que reprova.
TEMPO_LIMITE: Final = 30

# A severidade marcada quando nenhum registro informa uma.
DESCONHECIDA: Final = "DESCONHECIDA"

# Os rótulos do GitHub Advisory Database, do mais leve ao mais grave, com o nome que sai no log.
ROTULOS: Final = {
    "LOW": "baixa",
    "MODERATE": "moderada",
    "HIGH": "alta",
    "CRITICAL": "crítica",
    DESCONHECIDA: "desconhecida",
}

# O que reprova: a severidade que justifica furar a espera de 7 dias, e a que não se conhece.
REPROVAM: Final = frozenset({"HIGH", "CRITICAL", DESCONHECIDA})

# Os códigos de saída do script.
SAIDA_OK: Final = 0
SAIDA_REPROVADA: Final = 1
SAIDA_RELATORIO_INVALIDO: Final = 2

# Quem busca o registro de um aviso: devolve o JSON do OSV, ou ``None`` se o aviso não existe lá.
type Consulta = Callable[[str], dict[str, Any] | None]


# ---------------------------------------------------------------------------
# Relatório do pip-audit
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Aviso:
    """
    Um aviso de vulnerabilidade numa dependência, como o pip-audit o relata.

    Attributes:
        pacote (str): O nome da dependência.
        versao (str): A versão travada no lock.
        ident (str): O identificador principal do aviso (PYSEC, GHSA ou CVE).
        aliases (tuple[str, ...]): Os outros identificadores do mesmo aviso.
        correcoes (tuple[str, ...]): As versões que corrigem, vazias se ainda não há correção.
    """

    pacote: str
    versao: str
    ident: str
    aliases: tuple[str, ...]
    correcoes: tuple[str, ...]


def ler_relatorio(texto: str) -> list[Aviso]:
    """
    Lê os avisos do relatório JSON do pip-audit (``--format json``).

    Args:
        texto (str): O conteúdo do arquivo gerado pelo pip-audit.

    Returns:
        list[Aviso]: Um item por aviso, na ordem do relatório; vazia se nada foi achado.

    Raises:
        ValueError: O texto não é JSON, ou não tem a lista ``dependencies`` do pip-audit.
    """
    dados = json.loads(texto)
    if not isinstance(dados, dict) or not isinstance(dados.get("dependencies"), list):
        raise ValueError("o JSON não tem a lista 'dependencies' do pip-audit")
    avisos: list[Aviso] = []
    for dependencia in dados["dependencies"]:
        # Dependência que o pip-audit pulou (``skip_reason``) não traz ``vulns``.
        for vuln in dependencia.get("vulns", []):
            avisos.append(
                Aviso(
                    pacote=str(dependencia["name"]),
                    versao=str(dependencia.get("version", "?")),
                    ident=str(vuln["id"]),
                    aliases=tuple(str(alias) for alias in vuln.get("aliases", [])),
                    correcoes=tuple(str(versao) for versao in vuln.get("fix_versions", [])),
                )
            )
    return avisos


# ---------------------------------------------------------------------------
# Severidade no OSV
# ---------------------------------------------------------------------------


def consultar_osv(ident: str) -> dict[str, Any] | None:
    """
    Busca o registro de um aviso na API do OSV.

    Args:
        ident (str): O identificador do aviso.

    Returns:
        dict[str, Any] | None: O registro, ou ``None`` se o OSV não conhece o aviso.

    Raises:
        OSError: A consulta falhou (rede, tempo esgotado ou resposta de erro que não é 404).
    """
    url = URL_DO_OSV.format(urllib.parse.quote(ident, safe=""))
    try:
        # A URL é fixa em https; só o identificador vem do relatório, e entra escapado.
        with urllib.request.urlopen(url, timeout=TEMPO_LIMITE) as resposta:  # noqa: S310
            registro: dict[str, Any] = json.load(resposta)
    except urllib.error.HTTPError as erro:
        # O erro carrega a resposta aberta; fechar evita deixar a conexão para o coletor de lixo.
        erro.close()
        if erro.code == 404:
            return None
        raise
    return registro


def severidade(aviso: Aviso, consultar: Consulta) -> str:
    """
    Acha a severidade de um aviso pelo registro GHSA dele no OSV.

    Os identificadores GHSA são consultados primeiro, porque só eles trazem a severidade; um
    registro PYSEC ou CVE pode apontar, nos aliases, um GHSA que o pip-audit não listou.

    Args:
        aviso (Aviso): O aviso do relatório.
        consultar (Consulta): Quem busca o registro no OSV; os testes passam um OSV falso.

    Returns:
        str: ``LOW``, ``MODERATE``, ``HIGH``, ``CRITICAL`` ou ``DESCONHECIDA``.
    """
    pendentes = sorted(
        {aviso.ident, *aviso.aliases}, key=lambda ident: not ident.startswith("GHSA-")
    )
    vistos: set[str] = set()
    while pendentes:
        ident = pendentes.pop(0)
        if ident in vistos:
            continue
        vistos.add(ident)
        try:
            registro = consultar(ident)
        except (OSError, ValueError):
            # Rede ou resposta ruim: tenta os outros identificadores; sem nenhum, é desconhecida.
            continue
        if registro is None:
            continue
        rotulo = registro.get("database_specific", {}).get("severity")
        if isinstance(rotulo, str) and rotulo.upper() in ROTULOS:
            return rotulo.upper()
        novos = [alias for alias in registro.get("aliases", []) if isinstance(alias, str)]
        pendentes = [alias for alias in novos if alias.startswith("GHSA-")] + pendentes
    return DESCONHECIDA


# ---------------------------------------------------------------------------
# Linha de comando
# ---------------------------------------------------------------------------


def _analisador() -> argparse.ArgumentParser:
    """
    Monta o analisador da linha de comando.

    Returns:
        argparse.ArgumentParser: Com o argumento posicional do relatório.
    """
    analisador = argparse.ArgumentParser(
        description="Reprova a auditoria só com severidade alta, crítica ou desconhecida."
    )
    analisador.add_argument("relatorio", type=Path, help="o JSON gerado pelo pip-audit")
    return analisador


def main(argv: Sequence[str] | None = None, *, consultar: Consulta = consultar_osv) -> int:
    """
    Roda o script.

    Args:
        argv (Sequence[str] | None): Os argumentos; ``None`` para os da linha de comando.
        consultar (Consulta): Quem busca o registro no OSV; os testes passam um OSV falso.

    Returns:
        int: ``0`` sem aviso que reprova, ``1`` com algum, ``2`` com relatório ausente ou inválido.
    """
    argumentos = _analisador().parse_args(argv)
    caminho: Path = argumentos.relatorio
    try:
        avisos = ler_relatorio(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        print(
            f"erro: relatório do pip-audit ausente ou inválido ({caminho}): {erro}", file=sys.stderr
        )
        return SAIDA_RELATORIO_INVALIDO

    if not avisos:
        print("Nenhuma vulnerabilidade conhecida nas dependências.")
        return SAIDA_OK

    reprovados = 0
    for aviso in avisos:
        nivel = severidade(aviso, consultar)
        correcao = ", ".join(aviso.correcoes) or "sem versão corrigida"
        marca = "REPROVA" if nivel in REPROVAM else "aviso"
        print(
            f"{marca:<8}{aviso.pacote} {aviso.versao}  {aviso.ident}  "
            f"severidade {ROTULOS[nivel]}  (correção: {correcao})"
        )
        reprovados += nivel in REPROVAM

    if reprovados:
        print(f"{reprovados} aviso(s) de severidade alta, crítica ou desconhecida: atualize já.")
        return SAIDA_REPROVADA
    print("Só avisos de severidade baixa ou moderada: esperam a atualização normal.")
    return SAIDA_OK


if __name__ == "__main__":
    # Um console que não represente um acento troca o caractere em vez de derrubar o relatório.
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())
