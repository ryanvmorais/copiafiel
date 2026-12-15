---
feature: Fundação do repositório
status: concluído
date: 2026-12-15
related:
  - 001-fundacao/requirements.md
  - 001-fundacao/design.md
origin: engenharia reversa
---

# 001 — Fundação do repositório — Tarefas

O pull request #1 entrou como um commit só (`e3c6faf`). As etapas abaixo agrupam o trabalho por tema, na ordem em que cada parte depende da anterior; o portão foi registrado no estado final, porque o histórico por etapa não ficou no repositório.

## Etapa 0 — Esqueleto, linha de comando e portão local

Bloqueada por: nenhuma.

- [x] `pyproject.toml`: metadados, `requires-python = ">=3.13"`, `dependencies = []`, grupo `dev` com ruff, mypy, pytest e pytest-cov só com piso, e a configuração de ruff, mypy, pytest e cobertura do design. — RF-02, RNF-03, RNF-04, RNF-05
- [x] `pyproject.toml` (`[tool.uv]`): `package = false`, `exclude-newer = "7 days"` e `required-version`; gerar o `uv.lock`. — RF-02, RNF-02, ADR-2, ADR-3
- [x] `.python-version` (3.13), `.gitattributes` (LF) e `.gitignore` com dump, arquivo cifrado, chave e `.env`. — RF-02, RF-16
- [x] `copiafiel/__init__.py` com `__version__` e `copiafiel/__main__.py` com `--version` e o código 2 sem argumento. — RF-03, RF-04, ADR-1
- [x] `tests/test_comando.py` e `tests/test_versao.py`. — RF-03, RF-04, RF-17
- [x] `.githooks/pre-commit`: o portão em modo de conferência, versionado com o bit de execução. — RF-01, ADR-8
- [x] Portão de qualidade: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`, `uv run pytest --cov`. — registrado no estado final (Etapa 4)

## Etapa 1 — CI e trilha de segurança

Bloqueada por: Etapa 0.

- [x] `.github/workflows/ci.yml`: jobs `Qualidade (Python X)` (matriz 3.13 a 3.15, `uv sync --locked` e a sequência do hook), `Segurança (pip-audit)` (`uv export`, `pip-audit` por `uvx` com `--no-deps` e o filtro) e `Workflows (zizmor)`. — RF-05, RF-06, RF-07, ADR-4, ADR-7, ADR-10, ADR-11
- [x] `scripts/auditoria_severidade.py`: severidade pelo OSV, GHSA primeiro; alta, crítica e desconhecida reprovam; códigos 0, 1 e 2. — RF-06, ADR-4
- [x] `tests/test_auditoria_severidade.py`, com o OSV simulado. — RF-06, RF-17
- [x] `.github/workflows/pip-audit.yml`: a auditoria do lock, semanal e manual. — RF-06
- [x] `.github/workflows/codeql.yml` e `.github/workflows/dependency-review.yml`, com o job `visibilidade`. — RF-08, RF-09, ADR-5, ADR-6
- [x] `.github/dependabot.yml`: blocos `uv` e `github-actions`, semanais, `cooldown` de 7 dias, minor e patch agrupados. — RF-10, RNF-02
- [x] Todos os workflows: `uses:` por SHA com a versão no comentário, `permissions:` mínimo, `persist-credentials: false`, `timeout-minutes:`, runner `ubuntu-26.04`. — RNF-01
- [x] `tests/test_workflows.py`: concorrência, `latest-known`, chamada do `pip-audit` e revisão de dependências. — RF-05, RF-17, RNF-02, ADR-10, ADR-11
- [x] Portão de qualidade e zizmor (`GH_TOKEN=$(gh auth token) uvx --exclude-newer "7 days" zizmor .github/workflows`). — registrado no estado final (Etapa 4)

## Etapa 2 — Guardas do Claude Code

Bloqueada por: Etapa 0.

- [x] `.claude/settings.json` e `.claude/hooks/`: `projeto.py`, `session_start.py`, `guard_generated.py`, `project_format.py` e `validate.py`. — RF-12, RNF-06, ADR-9
- [x] `tests/test_hooks_claude.py`. — RF-12, RF-17
- [x] Portão de qualidade. — registrado no estado final (Etapa 4)

## Etapa 3 — Comunidade e documentação

Bloqueada por: Etapa 1.

- [x] `README.md` e `README.en.md`, `CLAUDE.md`, `docs/stack.md` e `specs/README.md`. — RF-14
- [x] `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, modelos de issue (sem issue em branco) e de pull request. — RF-13
- [x] `tests/test_readmes.py` e `tests/test_impessoalidade.py`, com controle positivo. — RF-14, RF-15, RF-17
- [x] Portão de qualidade. — registrado no estado final (Etapa 4)

## Etapa 4 — Configuração e aceite no GitHub

Bloqueada por: Etapas 1, 2 e 3.

- [x] Repositório público com o ruleset `proteger-main`, o relato privado, o secret scanning com a proteção de push, as correções do Dependabot, o `sha_pinning_required` e o token do Actions só de leitura. — RF-11
- [x] Os checks `Qualidade (Python 3.13)` e `Qualidade (Python 3.14)` no ruleset, presos ao app do GitHub Actions. — RF-11, ADR-7
- [x] Aceite na `main` depois do merge: `CI` e `CodeQL` verdes no `e3c6faf`; Dependabot rodou. — RF-05, RF-07, RF-08, RF-10
- [x] Portão de qualidade no estado final. — 93 passed em cerca de 1,8 s; ruff check, ruff format e mypy verdes; cobertura de ramos de 93%
