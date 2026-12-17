"""
Testes do que os workflows prometem e que o zizmor não confere.

As promessas: o uv do CI é uma versão que a Action fixada por SHA já conhece, com checksum, e
não a mais nova do dia; a revisão de dependências barra a vulnerabilidade em qualquer escopo do
grafo; a auditoria do lock passa pelo filtro que só reprova em severidade alta, crítica ou
desconhecida; e um run só é cancelado por outro do mesmo pull request, para nenhum commit da
``main`` ficar sem conferência. E as da imagem: o ``imagem.yml`` só lê, constrói o arquivo OCI uma
vez, sem as atestações do ``buildx``, e o Trivy varre e descreve esse arquivo, não outra imagem; e o
``varredura-semanal.yml`` aplica o mesmo portão às ``pgNN`` publicadas. E as do ensaio: ele só lê,
só roda com as quatro majors verdes, usa um registro fixado por digest e envia, retoma e move só
pelo ``scripts/publicacao.py``. E as da publicação: só uma tag ``v*.*.*`` a dispara, a
tag é conferida antes da construção, a escrita no registro e a atestação existem só no job
``publicar``, as oito atestações vêm entre o envio e o movimento das ``pgNN``, e nenhum workflow
usa segredo cadastrado. E as de todos: nenhuma falha é tolerada, fora a do pip-audit, que o filtro
decide, e toda ferramenta do ``uvx`` espera 7 dias.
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

# O arquivo de credenciais do Docker, o único que o actions/attest lê para gravar no registro.
_ARQUIVO_DO_DOCKER = '--authfile "$HOME/.docker/config.json"'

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
            # O comentário no fim da linha explica a permissão; não faz parte dela.
            bloco.add(linha.split(" #", 1)[0].strip())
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
    # Um comando longo vem quebrado com `\` no fim da linha; junta antes de procurar. Um comando
    # curto vem na própria linha do `run:`.
    texto = re.sub(r" \\\n\s+", " ", workflow.read_text(encoding="utf-8"))
    linhas = (linha.strip().removeprefix("run: ") for linha in texto.splitlines())
    return [linha for linha in linhas if linha.startswith(comando)]


def _linhas_juntas(workflow: Path) -> list[str]:
    """
    Lê as linhas de um workflow, sem comentários, com os comandos quebrados numa linha só.

    Args:
        workflow (Path): O arquivo.

    Returns:
        list[str]: As linhas, sem o recuo.
    """
    texto = re.sub(r" \\\n\s+", " ", "\n".join(_linhas(workflow)))
    return [linha.strip() for linha in texto.splitlines()]


def _job(workflow: Path, job: str) -> list[str]:
    """
    Separa as linhas de um job, da chave dele até a do job seguinte.

    Args:
        workflow (Path): O arquivo.
        job (str): O id do job.

    Returns:
        list[str]: As linhas do job, com o recuo, sem a chave.
    """
    linhas = _linhas(workflow)
    inicio = linhas.index(f"  {job}:") + 1
    fim = next(
        (i for i in range(inicio, len(linhas)) if re.fullmatch(r"  [\w-]+:", linhas[i])),
        len(linhas),
    )
    return linhas[inicio:fim]


def _passos(job: list[str]) -> list[list[str]]:
    """
    Separa os passos de um job, na ordem.

    Args:
        job (list[str]): As linhas do job, como o ``_job`` as devolve.

    Returns:
        list[list[str]]: As linhas de cada passo, sem o recuo.
    """
    passos: list[list[str]] = []
    em_passos = False
    for linha in job:
        em_passos = em_passos or linha == "    steps:"
        if not em_passos or linha == "    steps:":
            continue
        if linha.startswith("      - "):
            passos.append([])
        passos[-1].append(linha.strip().removeprefix("- "))
    return passos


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


def test_o_trivy_reprova_a_falha_alta_ou_critica_com_correcao() -> None:
    passos = _passos(_job(_WORKFLOWS / "imagem.yml", "imagem"))
    (varredura,) = [p for p in passos if "name: Varre o arquivo OCI (Trivy)" in p]

    # O passo inteiro, fora o nome e a Action, que o Dependabot sobe.
    assert varredura[1].startswith("uses: aquasecurity/trivy-action@")
    assert varredura[2:] == [
        "with:",
        "input: oci-pg${{ matrix.major }}",
        "severity: CRITICAL,HIGH",
        "ignore-unfixed: true",
        'exit-code: "1"',
        "trivyignores: .trivyignore.yaml",
    ]


def test_a_varredura_semanal_aplica_o_mesmo_portao_as_imagens_publicadas() -> None:
    semanal = _WORKFLOWS / "varredura-semanal.yml"
    imagem = _WORKFLOWS / "imagem.yml"
    (construida, _) = _passos_que_usam(imagem, "aquasecurity/trivy-action")
    (publicada,) = _passos_que_usam(semanal, "aquasecurity/trivy-action")

    assert _gatilhos(semanal) == {"schedule", "workflow_dispatch"}
    assert _permissoes(semanal) == {"(topo)": {"contents: read"}}
    # Só o alvo muda, do arquivo OCI para a pgNN do registro: a Action, a severidade e as exceções
    # são as do imagem.yml, e as majors também.
    alvo = "input: oci-pg${{ matrix.major }}"
    assert alvo in construida
    assert publicada[1:] == [
        "image-ref: ghcr.io/ryanvmorais/copiafiel:pg${{ matrix.major }}" if x == alvo else x
        for x in construida[1:]
    ]
    majors = [
        [x for x in _linhas(w) if x.strip().startswith("major: [")] for w in (imagem, semanal)
    ]
    assert len(majors[0]) == 1
    assert majors[0] == majors[1]


def test_o_ponta_a_ponta_roda_e_nao_e_pulado() -> None:
    passos = _passos(_job(_WORKFLOWS / "imagem.yml", "imagem"))

    # Sem a variável, o pytest pula os testes e sai com 0: a imagem passaria sem ser testada.
    assert [p for p in passos if any("tests/ponta_a_ponta" in x for x in p)] == [
        [
            "name: Teste de ponta a ponta",
            "env:",
            'COPIAFIEL_PONTA_A_PONTA: "1"',
            "COPIAFIEL_MAJOR: ${{ matrix.major }}",
            "run: uv run pytest tests/ponta_a_ponta",
        ]
    ]


def test_a_imagem_testada_tem_o_digest_do_arquivo_que_sera_publicado() -> None:
    passos = _passos(_job(_WORKFLOWS / "imagem.yml", "imagem"))
    nomes = [p[0] for p in passos]
    posicao = nomes.index("name: Carrega a imagem e confere o digest")

    assert passos[posicao][1:] == [
        "env:",
        "MAJOR: ${{ matrix.major }}",
        "run: |",
        "digest=$(uv run --no-project scripts/publicacao.py digest \\",
        '--arquivo "copiafiel-pg${MAJOR}.tar")',
        'docker load --input "copiafiel-pg${MAJOR}.tar"',
        "carregada=$(docker image inspect --format '{{.Id}}' \"copiafiel:pg${MAJOR}\")",
        'echo "Arquivo: ${digest}"',
        'echo "Carregada: ${carregada}"',
        'if [ "$carregada" != "$digest" ]; then',
        'echo "::error::A imagem carregada no Docker não tem o digest do arquivo OCI."',
        "exit 1",
        "fi",
    ]
    # A conferência vem antes do teste: ele roda sobre a imagem já conferida.
    assert posicao < nomes.index("name: Teste de ponta a ponta")


def test_nenhuma_falha_e_tolerada_fora_a_do_pip_audit() -> None:
    # O `||` de uma expressão do Actions escolhe um valor; só o do shell esconde uma falha.
    toleradas = [
        (arquivo.name, linha)
        for arquivo in sorted(_WORKFLOWS.glob("*.yml"))
        for linha in _linhas_juntas(arquivo)
        if re.search(r"\|\||\bcontinue-on-error\b|\bset \+e", re.sub(r"\$\{\{.*?\}\}", "", linha))
    ]

    # O pip-audit sai com erro em qualquer aviso, e o filtro de severidade decide. A igualdade
    # é também o controle positivo: as duas chamadas dele foram achadas.
    auditoria = (
        'uvx --exclude-newer "7 days" pip-audit --requirement requirements-audit.txt '
        "--no-deps --disable-pip --format json --output auditoria.json || true"
    )
    assert toleradas == [("ci.yml", auditoria), ("pip-audit.yml", auditoria)]


def test_so_a_saida_do_registro_roda_depois_de_uma_falha() -> None:
    # Um `if: always()` no job que publica o faria rodar com a construção ou o teste vermelho.
    condicoes = [
        (arquivo.name, linha)
        for arquivo in sorted(_WORKFLOWS.glob("*.yml"))
        for linha in _linhas_juntas(arquivo)
        if re.search(r"\b(always|failure|cancelled)\(", linha)
    ]
    assert condicoes == [("publicacao.yml", "if: always()")]

    publicar = _passos(_job(_WORKFLOWS / "publicacao.yml", "publicar"))
    (passo,) = [p for p in publicar if "if: always()" in p]
    assert passo[0] == "name: Sai do GHCR"


def test_toda_ferramenta_do_uvx_espera_7_dias() -> None:
    chamadas = [
        achado
        for arquivo in sorted(_WORKFLOWS.glob("*.yml"))
        for linha in _linhas_juntas(arquivo)
        for achado in re.findall(r"\buvx (.*)", linha)
    ]

    # Controle positivo: as três chamadas foram achadas, duas do pip-audit e uma do zizmor.
    espera = re.compile(r'--exclude-newer "7 days" ([\w-]+) .*')
    achadas = [espera.fullmatch(chamada) for chamada in chamadas]
    assert [achada and achada[1] for achada in achadas] == ["pip-audit", "zizmor", "pip-audit"]


def test_o_ensaio_so_le_e_so_roda_depois_das_quatro_majors() -> None:
    ci = _WORKFLOWS / "ci.yml"
    linhas = _linhas(ci)
    ensaio = linhas[linhas.index("  ensaio:") :]

    # A igualdade é também o controle positivo: o bloco do job foi achado e lido. O controle de
    # uma permissão de escrita achada pelo mesmo leitor é o publicar, no teste da publicação.
    assert _permissoes(ci)["ensaio"] == {"contents: read"}
    assert [linha for linha in linhas if re.search(r":\s*write\b", linha)] == []
    assert "    needs: imagem" in ensaio


def test_toda_imagem_de_servico_e_fixada_por_digest() -> None:
    imagens = [
        linha.strip()
        for arquivo in sorted(_WORKFLOWS.glob("*.yml"))
        for linha in _linhas(arquivo)
        if linha.strip().startswith("image:")
    ]

    # Controle positivo: o registro do ensaio está entre as imagens achadas.
    assert any(imagem.startswith("image: registry:3.") for imagem in imagens)
    fixada = re.compile(r"image: [\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}")
    assert [imagem for imagem in imagens if not fixada.fullmatch(imagem)] == []


def test_o_ensaio_envia_duas_vezes_e_move_pelo_script() -> None:
    ci = _WORKFLOWS / "ci.yml"
    # Junta as linhas quebradas e acha cada chamada do script, mesmo dentro de um `$(...)`.
    texto = re.sub(r" \\\n\s+", " ", ci.read_text(encoding="utf-8"))
    chamadas = re.findall(r"uv run --no-project scripts/publicacao\.py (\w+)([^\n)]*)", texto)

    # A segunda chamada do enviar é a retomada; o mover vem por último.
    assert [subcomando for subcomando, _ in chamadas] == ["enviar", "enviar", "mover"]
    for _, argumentos in chamadas:
        assert '--registro "$REGISTRO"' in argumentos
        assert "--sem-tls" in argumentos.split()
    # A retomada falha se o script disser que enviou uma tag: ela já estava lá.
    retomada = texto[texto.index("name: Envia de novo") : texto.index("name: Move as tags")]
    assert "grep -q ' enviada$' <<< \"$retomada\"" in retomada
    assert "exit 1" in retomada


def test_nenhum_workflow_envia_imagem_fora_do_script() -> None:
    # O `--preserve-digests` mora no script, que o test_publicacao confere em toda cópia; uma
    # cópia ou um push direto no YAML pularia essa guarda.
    arquivos = sorted(_WORKFLOWS.glob("*.yml"))
    diretos = [
        chamada
        for arquivo in arquivos
        for comando in ("skopeo copy", "docker push", "crane", "oras")
        for chamada in _comandos(arquivo, comando)
    ]

    # Controle positivo: uma chamada do skopeo no YAML é achada, com a linha quebrada junta.
    leituras = _comandos(_WORKFLOWS / "ci.yml", "skopeo inspect")
    assert len(leituras) == 1
    assert "| jq" in leituras[0]
    assert diretos == []


def test_a_publicacao_so_dispara_por_uma_tag_de_versao() -> None:
    publicacao = _WORKFLOWS / "publicacao.yml"
    linhas = _linhas(publicacao)
    gatilho = linhas[linhas.index("on:") + 1 : linhas.index("permissions:")]

    # Sem branch, pull request, execução à mão nem chamada de outro workflow.
    assert _gatilhos(publicacao) == {"push"}
    assert gatilho == ["  push:", '    tags: ["v*.*.*"]']
    # Uma publicação por vez, e nenhuma cancelada no meio.
    inicio = linhas.index("concurrency:")
    assert [x.strip() for x in linhas[inicio + 1 : inicio + 3]] == [
        "group: ${{ github.workflow }}",
        "cancel-in-progress: false",
    ]


def test_a_publicacao_confere_a_tag_antes_de_construir() -> None:
    publicacao = _WORKFLOWS / "publicacao.yml"
    conferir = _job(publicacao, "conferir")
    imagem = [x.strip() for x in _job(publicacao, "imagem")]

    # O conferir recebe a ref do evento e o histórico que traz a origin/main.
    assert "fetch-depth: 0" in [x.strip() for x in conferir]
    assert _comandos(publicacao, "uv run --no-project scripts/publicacao.py conferir") == [
        'uv run --no-project scripts/publicacao.py conferir --ref "$REF"'
    ]
    assert "REF: ${{ github.ref }}" in [x.strip() for x in conferir]
    # A construção só roda depois dele, e o artefato fica para uma retomada.
    assert imagem == [
        "needs: conferir",
        "uses: $/.github/workflows/imagem.yml",
        "with:",
        "retencao: 7",
    ]
    assert "    needs: imagem" in _job(publicacao, "publicar")


def test_a_escrita_so_existe_no_job_que_publica() -> None:
    # As escritas da publicação: no registro, no Sigstore e nas atestações. O security-events do
    # CodeQL é de outra coisa e fica de fora.
    publicacao = {"packages: write", "id-token: write", "attestations: write"}
    escritas = {
        (arquivo.name, job): permissoes & publicacao
        for arquivo in sorted(_WORKFLOWS.glob("*.yml"))
        for job, permissoes in _permissoes(arquivo).items()
    }

    # A igualdade é também o controle positivo: as três escritas do publicar foram achadas, e o
    # conferir e o ensaio, lidos pelo mesmo leitor, não têm nenhuma.
    assert {chave: p for chave, p in escritas.items() if p} == {
        ("publicacao.yml", "publicar"): publicacao
    }
    assert _permissoes(_WORKFLOWS / "publicacao.yml") == {
        "(topo)": {"contents: read"},
        "conferir": {"contents: read"},
        "publicar": {
            "contents: read",
            "packages: write",
            "id-token: write",
            "attestations: write",
        },
    }
    assert _permissoes(_WORKFLOWS / "ci.yml")["ensaio"] == {"contents: read"}
    # Nenhuma escrita fora de um bloco permissions:, como um write-all.
    soltas = [
        linha
        for arquivo in sorted(_WORKFLOWS.glob("*.yml"))
        for linha in _linhas(arquivo)
        if re.search(r"\bwrite-all\b", linha)
    ]
    assert soltas == []


def test_as_oito_atestacoes_vem_entre_o_envio_e_o_mover() -> None:
    publicacao = _WORKFLOWS / "publicacao.yml"
    passos = _passos(_job(publicacao, "publicar"))
    majors = sorted(
        dockerfile.parent.name.removeprefix("pg")
        for dockerfile in _WORKFLOWS.parents[1].glob("docker/pg*/Dockerfile")
    )

    def indice(trecho: str) -> list[int]:
        return [i for i, passo in enumerate(passos) if any(trecho in x for x in passo)]

    envio = indice("scripts/publicacao.py enviar")
    atestacoes = indice("uses: actions/attest@")
    movimento = indice("scripts/publicacao.py mover")
    # Controle positivo: os três tipos de passo foram achados, um envio e um movimento.
    assert len(envio) == len(movimento) == 1
    assert len(atestacoes) == 2 * len(majors) == 8
    assert envio[0] < min(atestacoes)
    assert max(atestacoes) < movimento[0]
    # O envio expõe os digests pelo id que as atestações leem.
    assert "id: enviar" in passos[envio[0]]

    # Por major, uma proveniência (sem predicado) e um SBOM, os dois no registro.
    achadas = set()
    for i in atestacoes:
        passo = passos[i]
        digest = next(x for x in passo if x.startswith("subject-digest: "))
        major = re.fullmatch(r"subject-digest: \$\{\{ steps\.enviar\.outputs\.pg(\d+) \}\}", digest)
        assert major is not None, passo
        assert "subject-name: ${{ env.REGISTRO }}" in passo
        assert "push-to-registry: true" in passo
        assert not any(x.startswith(("predicate", "subject-path")) for x in passo), passo
        sbom = f"sbom-path: artefatos/sbom-pg{major[1]}.spdx.json"
        achadas.add((major[1], "sbom" if sbom in passo else "proveniencia"))
        assert not any(x.startswith("sbom-path:") and x != sbom for x in passo), passo
    assert achadas == {(m, tipo) for m in majors for tipo in ("proveniencia", "sbom")}


def test_a_publicacao_envia_ao_ghcr_pelo_script_e_com_o_token_do_run() -> None:
    publicacao = _WORKFLOWS / "publicacao.yml"
    publicar = [x.strip() for x in _job(publicacao, "publicar")]
    texto = re.sub(r" \\\n\s+", " ", publicacao.read_text(encoding="utf-8"))
    chamadas = re.findall(r"uv run --no-project scripts/publicacao\.py (\w+)([^\n)]*)", texto)

    assert "REGISTRO: ghcr.io/ryanvmorais/copiafiel" in publicar
    assert [subcomando for subcomando, _ in chamadas] == ["conferir", "enviar", "mover"]
    for subcomando, argumentos in chamadas[1:]:
        # O GHCR fala HTTPS: o --sem-tls é só do registro local do ensaio.
        assert '--registro "$REGISTRO"' in argumentos, subcomando
        assert "--sem-tls" not in argumentos.split(), subcomando
    assert '--saida "$GITHUB_OUTPUT"' in chamadas[1][1]
    # O login usa o token do próprio run, pela entrada padrão.
    assert _comandos(publicacao, "skopeo login") == [
        f'skopeo login ghcr.io {_ARQUIVO_DO_DOCKER} --username "$USUARIO" '
        '--password-stdin <<< "$TOKEN"'
    ]
    assert "TOKEN: ${{ github.token }}" in publicar


def test_a_credencial_fica_no_arquivo_que_o_attest_le_antes_do_envio() -> None:
    # O actions/attest, com push-to-registry, só lê a credencial do ~/.docker/config.json; sem
    # ela ali, a 1.0.0 chegou ao registro com as imagens e sem as atestações.
    publicacao = _WORKFLOWS / "publicacao.yml"
    passos = _passos(_job(publicacao, "publicar"))

    def indice(trecho: str) -> list[int]:
        return [i for i, passo in enumerate(passos) if any(trecho in x for x in passo)]

    login = indice("skopeo login ")
    conferencia = indice("""jq -e '.auths["ghcr.io"].auth' "$HOME/.docker/config.json\"""")
    envio = indice("scripts/publicacao.py enviar")
    atestacoes = indice("uses: actions/attest@")
    # Controle positivo: cada passo foi achado uma vez, e as atestações existem.
    assert len(login) == len(conferencia) == len(envio) == 1
    assert atestacoes
    assert login[0] < conferencia[0] < envio[0] < min(atestacoes)
    # O login grava e o logout apaga no mesmo arquivo; nenhum fica no padrão do skopeo.
    for comando in ("skopeo login", "skopeo logout"):
        chamadas = _comandos(publicacao, comando)
        assert len(chamadas) == 1, comando
        assert _ARQUIVO_DO_DOCKER in chamadas[0], comando


def test_nenhum_workflow_usa_segredo_cadastrado() -> None:
    arquivos = sorted(_WORKFLOWS.glob("*.yml"))
    segredos = [
        (arquivo.name, achado)
        for arquivo in arquivos
        for achado in re.findall(r"secrets\.\w+|secrets\[", arquivo.read_text(encoding="utf-8"))
    ]

    # Controle positivo: o token do run aparece onde é usado, no login do GHCR.
    assert "${{ github.token }}" in (_WORKFLOWS / "publicacao.yml").read_text(encoding="utf-8")
    assert segredos == []
