---
feature: Publicação das imagens no GHCR com proveniência e SBOM atestados
status: concluído
date: 2026-12-15
related:
  - 003-publicacao/requirements.md
  - 003-publicacao/design.md
origin: concepção
---

# 003 — Publicação das imagens no GHCR — Tarefas

Cada etapa é um pull request. Todo teste novo é visto falhando uma vez pela sabotagem da linha que ele guarda, e o pull request registra a sabotagem. O portão de qualidade de cada etapa é:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
GH_TOKEN=$(gh auth token) uvx --exclude-newer "7 days" zizmor .github/workflows
```

As etapas que mudam um workflow só fecham com o CI do pull request verde, inclusive os jobs de imagem.

## Etapa 0 — A imagem como arquivo OCI no CI

Bloqueada por: nenhuma.

Entrega de ponta a ponta: em todo pull request, cada major é construída uma vez como arquivo OCI com os rótulos, o teste de ponta a ponta roda sobre o digest desse arquivo, o Trivy varre o arquivo e gera o SBOM, e o arquivo e o SBOM ficam guardados como artefato do run.

- [x] `scripts/publicacao.py`: linha de comando com subcomandos e a função de execução injetada; `rotulos` (os cinco `org.opencontainers.image.*`, lidos do `pyproject.toml`) e `digest` (o manifesto do `index.json` do arquivo OCI, recusando mais de um). — RF-07, RNF-03, ADR-2, ADR-6
- [x] `tests/test_publicacao.py`: os rótulos de uma versão e de uma major; o digest de um arquivo OCI montado com o `tarfile`; a recusa do índice com dois manifestos (controle positivo: o de um manifesto passa). — RF-07, RF-09, RNF-03
- [x] `.github/workflows/imagem.yml`: `workflow_call` com a retenção como entrada; matriz das quatro majors com `fail-fast: false` e só `contents: read`; `buildx` com `--provenance=false --sbom=false` e saída OCI; carga no Docker e conferência do digest; ponta a ponta; Trivy da varredura e Trivy do SBOM (`spdx-json`) sobre o arquivo; artefato `imagem-pgNN`. — RF-03, RF-06, RNF-03, ADR-1, ADR-2, ADR-5
- [x] `.github/workflows/ci.yml`: o job `ponta-a-ponta` vira a chamada do `imagem.yml`, com retenção de 1 dia. — ADR-1
- [x] `tests/test_workflows.py`: o `imagem.yml` sem permissão de escrita, com o `buildx` sem as atestações próprias e com o Trivy do SBOM sobre o arquivo OCI. — RF-03, RNF-01, RNF-03, ADR-11
- [x] Medida: a duração do CI de um pull request antes e depois, para as notas de implementação. — ADR-1
- [x] Portão de qualidade. — 253 passed; ruff, mypy e zizmor verdes; CI verde nas quatro majors

## Etapa 1 — Ensaio da publicação num registro local

Bloqueada por: Etapa 0.

Entrega de ponta a ponta: em todo pull request, o job `ensaio` publica as quatro imagens num registro local com as tags da versão do `pyproject.toml`, roda a publicação de novo sem regravar nada e move as tags `pgNN`, e o log mostra o que seria publicado no GHCR.

- [x] `scripts/publicacao.py`: `enviar` (lê as quatro tags `X.Y.Z-pgNN`; com um digest diferente falha antes de enviar qualquer uma; envia as ausentes com `skopeo copy --preserve-digests`; confere o digest no registro; grava os quatro digests na saída do passo) e `mover` (aponta as `pgNN` para os digests de `X.Y.Z-pgNN` e confere), os dois com `--sem-tls` para o registro local. — RF-02, RF-03, RF-05, ADR-3, ADR-7
- [x] `tests/test_publicacao.py`: as tags calculadas; o envio das quatro ausentes, na ordem enviar e conferir; a tag existente com o mesmo digest não é regravada (controle positivo: a ausente de outra major recebe o `copy`, e o `inspect` da existente aconteceu); a tag com digest diferente faz o run falhar sem nenhum envio (controle positivo: o `inspect` das quatro aconteceu, e o cenário sem divergência envia as quatro); o digest que não confere depois do envio; o `mover`. — RF-02, RF-05, RF-09
- [x] `.github/workflows/ci.yml`: o job `ensaio`, que depende do `imagem`, só com `contents: read`, o `registry:3` fixado por digest como serviço, o `enviar` duas vezes e o `mover`. — RF-08, ADR-9
- [x] `tests/test_workflows.py`: o `ensaio` sem permissão de escrita (controle positivo na Etapa 2, com o `publicar`), o `registry` fixado por digest e o `--preserve-digests` em todo `skopeo copy`. — RF-08, RF-09, ADR-3, ADR-9
- [x] Portão de qualidade. — 276 passed; ruff, mypy e zizmor verdes; CI verde, com o `ensaio` depois das quatro majors

## Etapa 2 — Publicação na tag de versão

Bloqueada por: Etapa 1.

Entrega de ponta a ponta: uma tag `vX.Y.Z` de um commit da `main`, com a mesma versão no código, dispara o `publicacao.yml`, que confere a tag, constrói e testa as quatro majors, envia ao GHCR, atesta a proveniência e o SBOM de cada digest e só então move as tags `pgNN`; uma tag fora do formato, uma versão divergente ou um commit fora da `main` param antes da construção.

- [x] `scripts/publicacao.py`: `conferir` (a ref `refs/tags/vX.Y.Z`, as versões do `pyproject.toml` e do `copiafiel/__init__.py`, nomeadas na recusa, e o commit na `main` com `git merge-base --is-ancestor`). — RF-01, RF-05, ADR-6
- [x] `tests/test_publicacao.py`: as refs recusadas (`v1.0`, `v1.0.0-rc.1`, `teste`, uma branch) com o controle positivo da `v1.0.0`; a versão divergente em cada um dos dois arquivos; o commit fora da `main`. — RF-01, RF-05, RF-09
- [x] `.github/workflows/publicacao.yml`: gatilho só por `push` de tags `v*.*.*`; concorrência sem cancelamento; `conferir`; o `imagem.yml` com retenção de 7 dias; `publicar` com as quatro permissões, o login do `skopeo` com o `GITHUB_TOKEN`, o `enviar`, a `actions/attest` (proveniência e SBOM, `push-to-registry: true`) para cada major e o `mover` por último. — RF-01, RF-04, RF-06, RNF-01, RNF-02, ADR-4, ADR-8
- [x] `tests/test_workflows.py`: o gatilho só por tag; as permissões de escrita só no `publicar` (com o controle positivo do `ensaio` e do `conferir`); os oito passos de atestação antes do `mover`; nenhum segredo além do `GITHUB_TOKEN`. — RF-01, RF-04, RNF-01, RF-09, ADR-8, ADR-11
- [x] Portão de qualidade. — 299 passed; ruff, mypy e zizmor verdes; CI verde, com o `ensaio` depois das quatro majors (o `publicacao.yml` só roda numa tag `v*.*.*`)

## Etapa 3 — Documentação da publicação

Bloqueada por: Etapa 2.

Entrega de ponta a ponta: quem contribui entende, pelo repositório, como uma versão vira imagem publicada, o que o ensaio confere em cada pull request e o que não pode regredir.

- [x] `CLAUDE.md`: a arquitetura e os comandos com o `imagem.yml`, o ensaio e a publicação; no "Não regredir", a tag de versão que nunca muda de conteúdo, a escrita só no `publicar` e as atestações antes do movimento das `pgNN`. — RF-05, RNF-01, ADR-8
- [x] `docs/stack.md`: o `skopeo`, a `actions/attest` e o `registry:3`, com o que cada um faz e por que foi escolhido. — ADR-3, ADR-4, ADR-9
- [x] `CONTRIBUTING.md`: o ensaio da publicação em todo pull request e o que muda num pull request que toca os workflows de imagem. — RF-08
- [x] `specs/README.md` e os três arquivos desta spec com `status: concluído`, e o `## Desvios` e as `## Notas de implementação` do `design.md` se houver o que pôr. — sem desvio nem nota novos na Etapa 3
- [x] Portão de qualidade. — 299 passed; ruff e mypy verdes; os workflows não mudaram na Etapa 3
