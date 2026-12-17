"""
Testes do filtro de severidade da auditoria (``scripts/auditoria_severidade.py``).

A promessa: só alta, crítica ou desconhecida reprovam; baixa e moderada passam, e o relatório
ausente ou fora do formato do pip-audit é erro, nunca aprovação.
Isolamento: o OSV é um dicionário passado no lugar da consulta, e o relatório é um arquivo em
``tmp_path``. A consulta real só é exercitada com o ``urlopen`` trocado, e o teste do código de
saída roda o script com relatórios que não a pedem; nada fala com a rede.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

import auditoria_severidade
from auditoria_severidade import Aviso, consultar_osv, main, severidade

# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _osv(registros: dict[str, dict[str, Any]]) -> auditoria_severidade.Consulta:
    """
    Monta um OSV falso a partir dos registros conhecidos.

    Args:
        registros (dict[str, dict[str, Any]]): O registro de cada identificador.

    Returns:
        auditoria_severidade.Consulta: Devolve o registro, ou ``None`` para o que não conhece.
    """
    return registros.get


def _ghsa(severidade_ghsa: str, *aliases: str) -> dict[str, Any]:
    """
    Monta um registro GHSA com a severidade do GitHub Advisory Database.

    Args:
        severidade_ghsa (str): O rótulo (``LOW``, ``MODERATE``, ``HIGH``, ``CRITICAL``).
        *aliases (str): Os aliases do registro.

    Returns:
        dict[str, Any]: O registro, no formato da API do OSV.
    """
    return {"aliases": list(aliases), "database_specific": {"severity": severidade_ghsa}}


def _relatorio(tmp_path: Path, *vulns: dict[str, Any], pulada: bool = False) -> Path:
    """
    Grava um relatório do pip-audit com uma dependência e os avisos dela.

    Args:
        tmp_path (Path): A pasta temporária do teste.
        *vulns (dict[str, Any]): Os avisos da dependência, como o pip-audit os escreve.
        pulada (bool): Acrescenta uma dependência que o pip-audit pulou (sem ``vulns``).

    Returns:
        Path: O caminho do arquivo.
    """
    dependencias: list[dict[str, Any]] = [
        {"name": "pacote", "version": "1.0", "vulns": list(vulns)}
    ]
    if pulada:
        dependencias.append({"name": "local", "skip_reason": "não está no PyPI"})
    caminho = tmp_path / "auditoria.json"
    caminho.write_text(json.dumps({"dependencies": dependencias, "fixes": []}), encoding="utf-8")
    return caminho


def _vuln(ident: str, *aliases: str) -> dict[str, Any]:
    """
    Monta um aviso no formato do pip-audit.

    Args:
        ident (str): O identificador principal.
        *aliases (str): Os outros identificadores.

    Returns:
        dict[str, Any]: O aviso, com uma versão corrigida.
    """
    return {"id": ident, "aliases": list(aliases), "fix_versions": ["1.1"], "description": "..."}


# ---------------------------------------------------------------------------
# A régua: o que reprova e o que passa
# ---------------------------------------------------------------------------


def test_relatorio_sem_aviso_passa(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    caminho = _relatorio(tmp_path, pulada=True)

    assert main([str(caminho)], consultar=_osv({})) == 0
    assert "Nenhuma vulnerabilidade" in capsys.readouterr().out


def test_baixa_e_moderada_passam_e_aparecem_no_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    caminho = _relatorio(tmp_path, _vuln("GHSA-baixa"), _vuln("GHSA-moderada"))
    osv = _osv({"GHSA-baixa": _ghsa("LOW"), "GHSA-moderada": _ghsa("MODERATE")})

    assert main([str(caminho)], consultar=osv) == 0
    saida = capsys.readouterr().out
    assert "GHSA-baixa  severidade baixa" in saida
    assert "GHSA-moderada  severidade moderada" in saida
    assert "REPROVA" not in saida


@pytest.mark.parametrize(("rotulo", "nome"), [("HIGH", "alta"), ("CRITICAL", "crítica")])
def test_alta_e_critica_reprovam(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], rotulo: str, nome: str
) -> None:
    # Controle: uma baixa junto não esconde a grave.
    caminho = _relatorio(tmp_path, _vuln("GHSA-baixa"), _vuln("GHSA-grave"))
    osv = _osv({"GHSA-baixa": _ghsa("LOW"), "GHSA-grave": _ghsa(rotulo)})

    assert main([str(caminho)], consultar=osv) == 1
    assert f"REPROVA pacote 1.0  GHSA-grave  severidade {nome}" in capsys.readouterr().out


def test_aviso_pysec_usa_a_severidade_do_alias_ghsa(tmp_path: Path) -> None:
    caminho = _relatorio(tmp_path, _vuln("PYSEC-2026-1", "CVE-2026-1", "GHSA-alias"))
    consultados: list[str] = []

    def osv(ident: str) -> dict[str, Any] | None:
        consultados.append(ident)
        return {"GHSA-alias": _ghsa("HIGH")}.get(ident)

    assert main([str(caminho)], consultar=osv) == 1
    # O GHSA vai primeiro: é o único que traz a severidade.
    assert consultados == ["GHSA-alias"]


def test_registro_pysec_leva_ao_ghsa_que_o_pip_audit_nao_listou() -> None:
    aviso = Aviso("pacote", "1.0", "PYSEC-2026-2", (), ("1.1",))
    osv = _osv(
        {
            "PYSEC-2026-2": {"aliases": ["CVE-2026-2", "GHSA-escondido"], "database_specific": {}},
            "GHSA-escondido": _ghsa("CRITICAL"),
        }
    )

    assert severidade(aviso, osv) == "CRITICAL"


def test_sem_severidade_em_nenhum_registro_reprova(tmp_path: Path) -> None:
    caminho = _relatorio(tmp_path, _vuln("PYSEC-2026-3", "CVE-2026-3"))
    osv = _osv({"PYSEC-2026-3": {"aliases": ["CVE-2026-3"], "database_specific": {}}})

    assert main([str(caminho)], consultar=osv) == 1


def test_consulta_que_falha_vira_desconhecida_e_reprova(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    caminho = _relatorio(tmp_path, _vuln("GHSA-rede"))

    def osv(ident: str) -> dict[str, Any] | None:
        raise OSError("sem rede")

    assert main([str(caminho)], consultar=osv) == 1
    assert "severidade desconhecida" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Relatório ausente ou inválido
# ---------------------------------------------------------------------------


def test_relatorio_ausente_e_erro(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(tmp_path / "nao-existe.json")], consultar=_osv({})) == 2
    assert "ausente ou inválido" in capsys.readouterr().err


@pytest.mark.parametrize("texto", ["não é json", "[]", '{"fixes": []}'])
def test_relatorio_fora_do_formato_e_erro(tmp_path: Path, texto: str) -> None:
    caminho = tmp_path / "auditoria.json"
    caminho.write_text(texto, encoding="utf-8")

    assert main([str(caminho)], consultar=_osv({})) == 2


def test_o_script_rodado_pelo_workflow_sai_com_o_codigo_da_auditoria(tmp_path: Path) -> None:
    # O workflow só vê o código do processo: um script que saísse sempre com 0 deixaria passar
    # qualquer aviso. Sem aviso no relatório, nenhum dos dois casos consulta o OSV.
    def rodar(relatorio: Path) -> int:
        return subprocess.run(  # noqa: S603
            [sys.executable, str(auditoria_severidade.__file__), str(relatorio)],
            capture_output=True,
            check=False,
        ).returncode

    assert rodar(tmp_path / "nao-existe.json") == 2
    assert rodar(_relatorio(tmp_path)) == 0


# ---------------------------------------------------------------------------
# A consulta ao OSV, com o urlopen trocado
# ---------------------------------------------------------------------------


def test_consulta_monta_a_url_e_le_o_registro(monkeypatch: pytest.MonkeyPatch) -> None:
    pedidos: list[str] = []

    def urlopen(url: str, timeout: int) -> io.BytesIO:
        pedidos.append(url)
        return io.BytesIO(json.dumps(_ghsa("HIGH")).encode())

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    assert consultar_osv("GHSA-a/b") == _ghsa("HIGH")
    assert pedidos == ["https://api.osv.dev/v1/vulns/GHSA-a%2Fb"]


@pytest.mark.parametrize(("codigo", "esperado"), [(404, None), (500, OSError)])
def test_consulta_trata_404_como_desconhecido_e_propaga_o_resto(
    monkeypatch: pytest.MonkeyPatch, codigo: int, esperado: type[Exception] | None
) -> None:
    def urlopen(url: str, timeout: int) -> io.BytesIO:
        raise urllib.error.HTTPError(url, codigo, "erro", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    if esperado is None:
        assert consultar_osv("GHSA-x") is None
    else:
        with pytest.raises(esperado):
            consultar_osv("GHSA-x")
