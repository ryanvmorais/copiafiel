"""
Testes do que os workflows prometem e que o zizmor não confere.

Quatro promessas: o uv do CI é uma versão que a Action fixada por SHA já conhece, com checksum, e
não a mais nova do dia; a revisão de dependências barra a vulnerabilidade em qualquer escopo do
grafo; a auditoria do lock passa pelo filtro que só reprova em severidade alta, crítica ou
desconhecida; e um run só é cancelado por outro do mesmo pull request, para nenhum commit da
``main`` ficar sem conferência.
Isolamento: os workflows são lidos como texto (sem biblioteca de YAML); nada é executado nem fala
com a rede.
"""

from __future__ import annotations

import re
from pathlib import Path

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# A pasta dos workflows, a partir da raiz do repositório (um nível acima da pasta de testes).
_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"

# Os workflows que rodam em pull request e também na `main`, onde nenhum run pode ser cancelado.
# Um outro com os mesmos gatilhos entra na conferência sozinho.
_EM_PR_E_NA_MAIN = {"ci.yml", "codeql.yml"}

# A concorrência deles: um grupo por pull request e, fora de pull request, um por run.
_CONCORRENCIA = [
    "group: ${{ github.workflow }}-"
    "${{ github.event_name == 'pull_request' && github.ref || github.run_id }}",
    "cancel-in-progress: ${{ github.event_name == 'pull_request' }}",
]


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------


def _linhas(workflow: Path) -> list[str]:
    """
    Lê as linhas de um workflow, sem os comentários e as vazias.

    Args:
        workflow (Path): O arquivo.

    Returns:
        list[str]: As linhas, com o recuo.
    """
    texto = workflow.read_text(encoding="utf-8")
    return [x for x in texto.splitlines() if x.strip() and not x.lstrip().startswith("#")]


def _passos_que_usam(workflow: Path, action: str) -> list[list[str]]:
    """
    Separa os passos de um workflow que usam uma Action.

    Args:
        workflow (Path): O arquivo.
        action (str): A Action, como ``dono/nome``.

    Returns:
        list[list[str]]: As linhas de cada passo que a usa, sem o recuo.
    """
    passos: list[list[str]] = [[]]
    for linha in _linhas(workflow):
        # Um passo abre por `- ` no recuo da lista de passos, e um recuo menor o encerra.
        if linha.startswith("      - ") or not linha.startswith("       "):
            passos.append([])
        passos[-1].append(linha.strip())
    return [passo for passo in passos if any(f"uses: {action}@" in linha for linha in passo)]


def _gatilhos(workflow: Path) -> set[str]:
    """
    Lista os eventos que disparam um workflow.

    Args:
        workflow (Path): O arquivo.

    Returns:
        set[str]: Os nomes das chaves de dois espaços abaixo de ``on:``.
    """
    linhas = _linhas(workflow)
    gatilhos = set()
    for linha in linhas[linhas.index("on:") + 1 :]:
        if not linha.startswith(" "):
            break
        achado = re.match(r"  (\w+):", linha)
        if achado:
            gatilhos.add(achado[1])
    return gatilhos


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------


def test_todo_setup_uv_instala_uma_versao_que_a_action_conhece() -> None:
    arquivos = sorted(_WORKFLOWS.glob("*.yml"))
    usos = {arquivo.name: _passos_que_usam(arquivo, "astral-sh/setup-uv") for arquivo in arquivos}

    # Controle positivo: os usos foram achados, e nenhum se perdeu na separação em passos.
    citacoes = sum(
        "uses: astral-sh/setup-uv@" in linha for arquivo in arquivos for linha in _linhas(arquivo)
    )
    assert citacoes >= 4
    assert sum(len(passos) for passos in usos.values()) == citacoes

    sem_versao = [
        nome
        for nome, passos in usos.items()
        for passo in passos
        if "version: latest-known" not in passo
    ]
    assert sem_versao == []


def test_a_revisao_de_dependencias_barra_em_todos_os_escopos() -> None:
    passos = _passos_que_usam(
        _WORKFLOWS / "dependency-review.yml", "actions/dependency-review-action"
    )

    assert len(passos) == 1
    assert "fail-on-severity: high" in passos[0]
    assert "fail-on-scopes: runtime, development, unknown" in passos[0]


def test_a_auditoria_do_lock_passa_pelo_filtro_de_severidade() -> None:
    for nome in ("ci.yml", "pip-audit.yml"):
        # O comando longo vem quebrado com `\` no fim da linha; junta antes de procurar.
        texto = re.sub(r" \\\n\s+", " ", (_WORKFLOWS / nome).read_text(encoding="utf-8"))
        auditorias = [linha for linha in texto.splitlines() if "pip-audit --requirement" in linha]

        # O pip-audit grava o JSON e o filtro decide; sem o filtro, qualquer aviso reprovaria.
        assert len(auditorias) == 1, nome
        assert "--format json --output auditoria.json" in auditorias[0], nome
        assert "run: uv run --no-project scripts/auditoria_severidade.py auditoria.json" in texto, (
            nome
        )


def test_so_um_push_no_mesmo_pull_request_cancela_um_run() -> None:
    concorrencia = {}
    for arquivo in _WORKFLOWS.glob("*.yml"):
        if {"push", "pull_request"} <= _gatilhos(arquivo):
            linhas = _linhas(arquivo)
            inicio = linhas.index("concurrency:")
            concorrencia[arquivo.name] = [x.strip() for x in linhas[inicio + 1 : inicio + 3]]

    # Controle positivo: os gatilhos foram lidos, e os workflows esperados estão na conferência.
    assert concorrencia.keys() >= _EM_PR_E_NA_MAIN
    assert {nome: c for nome, c in concorrencia.items() if c != _CONCORRENCIA} == {}
