"""
Testes do que os workflows prometem e que o zizmor não confere.

As promessas: o uv do CI é uma versão que a Action fixada por SHA já conhece, com checksum, e
não a mais nova do dia; a revisão de dependências barra a vulnerabilidade em qualquer escopo do
grafo; a auditoria do lock passa pelo filtro que só reprova em severidade alta, crítica ou
desconhecida; e um run só é cancelado por outro do mesmo pull request, para nenhum commit da
``main`` ficar sem conferência. E as da imagem: o ``imagem.yml`` só lê, constrói o arquivo OCI uma
vez, sem as atestações do ``buildx``, e o Trivy varre e descreve esse arquivo, não outra imagem.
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


def _permissoes(workflow: Path) -> dict[str, set[str]]:
    """
    Lê as permissões do topo e de cada job de um workflow.

    Args:
        workflow (Path): O arquivo.

    Returns:
        dict[str, set[str]]: As linhas ``escopo: nível`` de cada bloco ``permissions:``, com a
            chave ``(topo)`` para o do workflow e o id do job para os dos jobs.
    """
    permissoes: dict[str, set[str]] = {}
    job = ""
    bloco: set[str] | None = None
    limite = 0
    em_jobs = False
    for linha in _linhas(workflow):
        recuo = len(linha) - len(linha.lstrip())
        em_jobs = em_jobs or linha == "jobs:"
        # Um job abre por uma chave de dois espaços abaixo de `jobs:`.
        if em_jobs and (achado := re.fullmatch(r"  ([\w-]+):", linha)):
            job = achado[1]
        if linha.strip() == "permissions:" and recuo in (0, 4):
            bloco = permissoes.setdefault("(topo)" if recuo == 0 else job, set())
            limite = recuo
        elif bloco is not None and recuo > limite:
            bloco.add(linha.strip())
        else:
            bloco = None
    return permissoes


def _comandos(workflow: Path, comando: str) -> list[str]:
    """
    Acha as chamadas de um comando nos ``run:`` de um workflow, com as linhas quebradas juntas.

    Args:
        workflow (Path): O arquivo.
        comando (str): O começo do comando, como ``docker buildx build``.

    Returns:
        list[str]: Cada chamada, numa linha só.
    """
    # Um comando longo vem quebrado com `\` no fim da linha; junta antes de procurar.
    texto = re.sub(r" \\\n\s+", " ", workflow.read_text(encoding="utf-8"))
    return [linha.strip() for linha in texto.splitlines() if linha.strip().startswith(comando)]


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


def test_o_workflow_de_imagem_so_le() -> None:
    imagem = _WORKFLOWS / "imagem.yml"

    # A igualdade é também o controle positivo: os dois blocos foram achados e lidos.
    assert _permissoes(imagem) == {"(topo)": {"contents: read"}, "imagem": {"contents: read"}}
    assert [linha for linha in _linhas(imagem) if re.search(r":\s*write\b", linha)] == []


def test_o_ci_constroi_a_imagem_pelo_workflow_reutilizavel() -> None:
    linhas = [x.strip() for x in _linhas(_WORKFLOWS / "ci.yml")]

    assert "uses: $/.github/workflows/imagem.yml" in linhas
    # Nenhuma construção fora dele: a imagem testada é a do arquivo OCI.
    assert _comandos(_WORKFLOWS / "ci.yml", "docker build") == []


def test_o_buildx_grava_o_arquivo_oci_sem_as_atestacoes_proprias() -> None:
    construcoes = _comandos(_WORKFLOWS / "imagem.yml", "docker buildx build")

    assert len(construcoes) == 1
    for opcao in ("--provenance=false", "--sbom=false", "--platform linux/amd64", "type=oci"):
        assert opcao in construcoes[0], opcao


def test_o_trivy_varre_e_gera_o_sbom_do_arquivo_oci() -> None:
    imagem = _WORKFLOWS / "imagem.yml"
    passos = _passos_que_usam(imagem, "aquasecurity/trivy-action")

    # Os dois leem a pasta aberta do arquivo OCI construído, nunca uma imagem do Docker.
    aberturas = _comandos(imagem, "tar -xf")
    assert aberturas == ['tar -xf "copiafiel-pg${MAJOR}.tar" -C "oci-pg${MAJOR}"']
    assert len(passos) == 2
    for passo in passos:
        assert "input: oci-pg${{ matrix.major }}" in passo
        assert not any(linha.startswith("image-ref:") for linha in passo)
    sbom = [passo for passo in passos if "format: spdx-json" in passo]
    assert len(sbom) == 1
    assert "output: sbom-pg${{ matrix.major }}.spdx.json" in sbom[0]
