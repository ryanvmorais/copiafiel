# CLAUDE.md

Orientação para o Claude Code (claude.ai/code) ao trabalhar neste repositório.

## Visão geral

O Cópia Fiel é um backup de banco PostgreSQL para armazenamento compatível com S3 (Cloudflare R2, Backblaze B2, AWS S3), pensado para rodar como cron no Railway, com o dump cifrado pelo [age](https://age-encryption.org/) e a restauração provada a cada execução. Está em construção: hoje o pacote `copiafiel/`, só com a biblioteca padrão, tem a linha de comando mínima, sobre a fundação de qualidade e CI. Funcionalidade nova nasce como spec, em [specs/](specs/).

## Comandos

```bash
# Cria ou atualiza o ambiente a partir do pyproject.toml + uv.lock (inclui o grupo dev)
uv sync

# Liga o hook de pre-commit versionado (uma vez por clone)
git config core.hooksPath .githooks

# O portão de qualidade, na mesma ordem do hook e do CI
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov

# Formata o que você mudou (o portão só confere)
uv run ruff format .

# Um arquivo de teste, depois um teste só
uv run pytest tests/test_comando.py
uv run pytest tests/test_comando.py::test_sem_argumento_mostra_o_uso_e_falha

# Roda a linha de comando a partir do código, sem instalar o pacote
uv run python -m copiafiel --version

# Auditoria dos workflows, como o job `workflows` do CI
GH_TOKEN=$(gh auth token) uvx --exclude-newer "7 days" zizmor .github/workflows

# Sobe um pacote no lock (o cooldown de 7 dias do [tool.uv] vale aqui também)
uv lock --upgrade-package ruff
```

## Arquitetura

- **`copiafiel/`:** o pacote. Roda sem ser instalado (`[tool.uv] package = false`); por isso a versão mora em `copiafiel/__init__.py` e um teste a compara com a do `pyproject.toml`.
- **`scripts/auditoria_severidade.py`:** o filtro do pip-audit, usado pelo CI e pelo `pip-audit.yml` semanal.
- **`.claude/hooks/`:** hooks do Claude Code deste repositório (diagnóstico na abertura da sessão, bloqueio da edição do `uv.lock`, formatação do `.py` editado, ruff e mypy no fim do turno). Rodam com o `python3` do sistema e são testados por `tests/test_hooks_claude.py`.

### Não regredir

- ⚠️ Sem argumento, a linha de comando sai com código 2: num cron, uma chamada incompleta aparece como falha, nunca como backup feito.
- ⚠️ Toda Action é fixada por SHA completo, com a versão no comentário; o repositório exige isso nas configurações do Actions, e um `uses:` por tag faz o workflow falhar.
- ⚠️ O `dependency-review` **não** é check obrigatório, de propósito: uma CVE publicada depois de o PR abrir não pode travar o PR que a corrige.
- ⚠️ O `[tool.uv] exclude-newer = "7 days"` e o `--exclude-newer "7 days"` dos `uvx` são o cooldown contra versão sequestrada; não os tire para "pegar a versão de hoje" (correção de segurança entra por `exclude-newer-package`).

## Convenções

- **Idioma:** projeto educativo em português. Código, identificadores, comentários, docstrings, commits, branches, mensagens do programa e documentação em **português**. Exceções: keywords, nomes impostos por ferramenta (`test_` do pytest, dunders), termos técnicos sem tradução natural (API, CI, SHA, lock, dump) e as seções das docstrings no padrão Google (`Args:`, `Returns:`, `Raises:`), que o ruff confere.
- **README bilíngue:** `README.md` em português e `README.en.md`, a tradução fiel, mudam no mesmo commit.
- **Formatação:** `ruff format`, 100 colunas. O hook e o CI só conferem.
- **Docstrings:** estilo Google, resumo na linha seguinte ao `"""` (D213).
- **Tipos:** mypy strict em `copiafiel/`, `tests/`, `scripts/` e `.claude/hooks/`; um `# type: ignore` só com o código do erro.
- **Commits:** Conventional Commits; os PRs entram por squash.
- **Versão:** o primeiro lançamento é a `1.0.0`; antes dele, as specs entregam marcos `v0.x`, sem tag nem imagem publicada.
- **Python:** o piso é a 3.13, o `python3` do Debian 13 (`.python-version`, `requires-python`, ruff e mypy andam juntos). O CI testa da 3.13 até a 3.15; a 3.14 é o `python3` do Debian 14, a próxima base das imagens oficiais do Postgres.

## Testes

- Todo teste novo ou mudado é **visto falhando uma vez** antes do commit: quebre a linha que ele protege, rode, desfaça. O PR diz o que foi quebrado.
- Teste negativo ("não acontece X") vem com o controle positivo e confere que o caminho rodou.
- Nenhum teste fala com a rede real, e nenhum espera de verdade (sleep, backoff, timeout).
- `filterwarnings = ["error"]`: um aviso vira falha; uma exceção pontual vem com o motivo.
- Cobertura é medida (com ramos), sem meta numérica.

## Specs

Funcionalidade nova nasce como spec em [specs/](specs/) (requirements → design → tasks) antes do código; as convenções estão em [specs/README.md](specs/README.md).

**Issue, PR ou spec, conforme o tamanho da mudança:**

- **Simples** (escopo evidente pelo diff, sem decisão a discutir: texto, docs, dependência, CI, correção pontual): direto num PR.
- **Complexa** (pede contexto, tem mais de uma solução, muda comportamento visível ou cabe em mais de um PR): uma issue antes, e o PR a fecha com `Closes #N`.
- **Grande** (funcionalidade nova, arquitetura, contrato público, migração): uma spec em `specs/` (requirements → design → tasks, cada fase aprovada antes da seguinte), acompanhada por uma issue.

Na dúvida, o nível de cima.

## Dependências

- Nenhuma dependência de runtime: só a biblioteca padrão.
- As ferramentas ficam em `[dependency-groups] dev` só com piso (`>=`); o `uv.lock` trava o grafo.
- As ferramentas de linha de comando do CI (pip-audit, zizmor) rodam por `uvx`, fora do lock, com o mesmo cooldown. O relatório do pip-audit passa por `scripts/auditoria_severidade.py`, que só reprova em severidade alta, crítica ou desconhecida (a que justifica furar a espera de 7 dias); baixa e moderada saem no log.
