---
feature: Fundação do repositório
status: concluído
date: 2026-12-15
related:
  - 001-fundacao/requirements.md
origin: engenharia reversa
---

# 001 — Fundação do repositório — Design

## Visão geral da abordagem

O centro da fundação é um **portão único** (`ruff check`, `ruff format --check`, `mypy`, `pytest --cov`) que roda igual em três lugares: no hook de pre-commit, no job de qualidade do CI e na mão de quem desenvolve, sempre por `uv run`. Em volta dele, a **trilha de segurança** são workflows independentes, cada um com uma responsabilidade: as dependências travadas (`pip-audit`, com um filtro de severidade próprio), as dependências novas do pull request (`dependency-review`), o código (CodeQL) e os próprios workflows (zizmor). O Dependabot mantém as ferramentas e as Actions em dia, sempre depois da mesma espera de 7 dias que vale para o lock.

O pacote `copiafiel/` roda sem ser instalado, como vai rodar na imagem do backup, e tem só a linha de comando mínima. As guardas do Claude Code em `.claude/hooks/` repetem, na sessão do assistente, o que o hook de pre-commit faz no commit. A configuração que não mora em arquivo (ruleset, relato privado, secret scanning, SHA obrigatório) foi feita pela API e é conferida por ela.

## Layout de módulos e componentes

```text
copiafiel/
  __init__.py            # __version__, igual à do pyproject.toml
  __main__.py            # linha de comando: --version; sem argumento, uso e código 2
scripts/
  auditoria_severidade.py  # filtro do relatório do pip-audit (CI e pip-audit.yml)
tests/                   # suíte offline (93 testes)
.githooks/pre-commit     # o portão, em modo de conferência
.claude/
  settings.json          # liga os hooks por $CLAUDE_PROJECT_DIR
  hooks/                 # projeto.py, session_start.py, guard_generated.py,
                         # project_format.py, validate.py
.github/
  workflows/             # ci.yml, pip-audit.yml, codeql.yml, dependency-review.yml
  dependabot.yml
  ISSUE_TEMPLATE/        # bug_report.yml, feature_request.yml, config.yml
  pull_request_template.md
docs/stack.md
specs/README.md
README.md, README.en.md, CLAUDE.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md, SECURITY.md, LICENSE
pyproject.toml, uv.lock, .python-version, .gitignore, .gitattributes
```

## Modelo de dados

A fundação não guarda dados. Dois formatos passam entre peças:

| Dado | Formato | Produzido por | Lido por |
| --- | --- | --- | --- |
| Relatório do `pip-audit` | JSON (`--format json`), com `dependencies[].vulns[].id` e `aliases` | `pip-audit` no CI | `scripts/auditoria_severidade.py` |
| Saída `publico` do job `visibilidade` | `"true"` ou `"false"` | consulta `visibility` da API | jobs de análise do `codeql.yml` e do `dependency-review.yml` |

## Componentes

### Linha de comando

`copiafiel/__main__.py` monta o parser com `argparse` (`prog="copiafiel"`) e só aceita `--version`. Sem argumento, mostra o uso na saída de erro e devolve 2, o código que o `argparse` usa no argumento errado (RF-03, RF-04). A versão mora em `copiafiel/__init__.py` porque o pacote não é instalado, e o `tests/test_versao.py` a compara com a do `pyproject.toml` (ADR-2).

### `pyproject.toml` e `uv.lock`

Sem dependência de runtime; ruff, mypy, pytest e pytest-cov no grupo `dev`, só com piso. Configura o ruff (`E F I UP B SIM C4 RUF D S`, docstrings Google com `D213`, 100 colunas, alvo `py313`), o mypy (`strict`, `warn_unreachable` e quatro códigos de erro extras, nas quatro pastas de código), o pytest (`strict`, `filterwarnings = ["error"]`, `pythonpath` com a raiz e `scripts/`) e a cobertura (com ramos, sobre `copiafiel` e `scripts`). O `[tool.uv]` traz `package = false`, `exclude-newer = "7 days"` e `required-version = ">=0.13"` (RF-02, RNF-02 a RNF-05, ADR-2, ADR-3).

### Hook de pre-commit

`.githooks/pre-commit` é Bash com `set -euo pipefail` e uma função `passo` que anuncia e roda cada verificação; o primeiro erro aborta o commit. Só confere, nunca altera arquivo, e é versionado com o bit de execução. O `.gitattributes` força LF, para o hook não quebrar com CR num clone do Windows (RF-01, ADR-8).

### `ci.yml`

Três jobs: `Qualidade (Python X)`, com a matriz 3.13, 3.14 e 3.15 (`fail-fast: false`) rodando a sequência do hook depois de `uv sync --locked`; `Segurança (pip-audit)`, que exporta o lock com `uv export`, roda o `pip-audit` por `uvx` com `--no-deps` e passa o relatório ao filtro; e `Workflows (zizmor)`, que roda o zizmor por `uvx` com o token do run. Gatilhos: pull request, push na `main` e manual (RF-05 a RF-07, ADR-4, ADR-7, ADR-10, ADR-11).

### `scripts/auditoria_severidade.py`

Lê o relatório do `pip-audit` e, para cada aviso, busca a severidade no OSV, consultando primeiro o registro GHSA (o próprio aviso ou o alias dele). Alta e crítica reprovam; sem severidade em nenhum registro, ou com a consulta falhando, o aviso conta como desconhecido e reprova; baixa e moderada saem no log. Sai com 0 (nada grave), 1 (algo grave) ou 2 (relatório ausente ou fora do formato). Usa só a biblioteca padrão (`urllib`, com timeout) (RF-06, ADR-4).

### `pip-audit.yml`

A mesma auditoria do lock, toda segunda-feira e manual, para pegar a vulnerabilidade publicada depois do último pull request (RF-06).

### `codeql.yml` e `dependency-review.yml`

Os dois abrem com o job `visibilidade`, que consulta a API do repositório e publica `publico=true` ou `publico=false`; a análise só roda em repositório público e falha numa visibilidade inesperada. O CodeQL analisa `actions` e `python` com `build-mode: none` e categoria por linguagem, em pull request, push na `main` e todo domingo. A revisão de dependências falha em severidade `high` nos escopos `runtime`, `development` e `unknown` (RF-08, RF-09, ADR-5, ADR-6).

### `dependabot.yml`

Blocos `uv` e `github-actions`, todo domingo às 09:00 (America/Sao_Paulo), `cooldown` de 7 dias, minor e patch agrupados por ecossistema, até 5 pull requests abertos, prefixos `chore(deps)`, `chore(deps-dev)` e `chore(ci)` (RF-10, RNF-02).

### Guardas do Claude Code

`settings.json` liga cinco scripts, todos por `$CLAUDE_PROJECT_DIR`. `projeto.py` decide se um caminho é do projeto (recusa o de fora, a raiz, a pasta vizinha de nome parecido e a outra unidade de disco). `session_start.py` avisa do `.venv` ausente e do pre-commit desligado. `guard_generated.py` recusa a edição do `uv.lock` do projeto com o código 2. `project_format.py` roda `ruff check --fix` e `ruff format` no `.py` editado. `validate.py`, no fim do turno, roda o ruff e o mypy se algum `.py` mudou, e só avisa quando o fim do turno já está repetindo (RF-12, RNF-06, ADR-9).

### Configuração do repositório

Feita pela API, fora dos arquivos: o ruleset `proteger-main` (sem apagar, sem push forçado, histórico linear, pull request, os checks `Qualidade (Python 3.13)` e `Qualidade (Python 3.14)`); relato privado de vulnerabilidade; secret scanning com a proteção de push; correções de segurança do Dependabot; `sha_pinning_required`; token do Actions só de leitura e sem aprovar pull request (RF-11, ADR-7).

### Comunidade e documentação

`README.md` e `README.en.md` (tradução fiel, um aponta o outro na terceira linha), `CLAUDE.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` (Contributor Covenant 3.0), `SECURITY.md`, os modelos de issue com `blank_issues_enabled: false`, o modelo de pull request, `docs/stack.md` e `specs/README.md` (RF-13, RF-14).

## Interfaces

| Interface | Entrada | Saída |
| --- | --- | --- |
| `python -m copiafiel --version` | nenhuma | `copiafiel <versão>`, código 0 |
| `python -m copiafiel` | nenhum argumento | o uso na saída de erro, código 2 |
| `python scripts/auditoria_severidade.py <relatório>` | o JSON do `pip-audit` | um aviso por linha; código 0, 1 ou 2 |
| Hooks do Claude Code | o JSON do evento na entrada padrão | código 0 (segue) ou 2 (bloqueia, com o motivo na saída de erro) |
| Checks obrigatórios da `main` | um pull request | `Qualidade (Python 3.13)` e `Qualidade (Python 3.14)` verdes |

## ADRs

### ADR-1 — Python só com a biblioteca padrão

**Decisão.** O programa é Python sem dependência de runtime; as ferramentas externas do backup serão chamadas por `subprocess`.
**Alternativas.** (a) um script em Bash; (b) Python com bibliotecas de terceiros (cliente S3, driver do Postgres).
**Porquê.** A estimativa do programa passava de 300 linhas, acima do que um script de shell sustenta com testes; sem dependência de runtime, a imagem não ganha um grafo de pacotes para auditar e atualizar.
**Trade-off.** O que uma biblioteca daria pronto (cliente S3, conexão ao banco) fica com as ferramentas de linha de comando, e o programa as orquestra.

### ADR-2 — O pacote roda sem ser instalado

**Decisão.** `[tool.uv] package = false`: o uv não empacota nem instala o projeto, e o pacote roda com `python -m copiafiel` a partir do diretório.
**Alternativas.** (a) empacotar com um backend de build e instalar no ambiente; (b) ler a versão dos metadados instalados.
**Porquê.** É assim que o pacote vai rodar na imagem, com o `python3` do Debian e sem pip; o ambiente de desenvolvimento repete a produção.
**Trade-off.** A versão fica escrita em dois lugares (`copiafiel/__init__.py` e `pyproject.toml`), e um teste confere que são iguais; o pytest precisa de `pythonpath` com a raiz e `scripts/`.

### ADR-3 — Espera de 7 dias para versão nova, em quatro lugares

**Decisão.** `exclude-newer = "7 days"` no `[tool.uv]`, `--exclude-newer "7 days"` em todo `uvx` do CI, `cooldown` de 7 dias no Dependabot e `version: latest-known` no `setup-uv`; `required-version = ">=0.13"`.
**Alternativas.** (a) nenhuma espera, com a versão do dia; (b) espera só no Dependabot.
**Porquê.** Uma versão sequestrada costuma ser retirada em poucos dias; a espera em todo caminho de entrada impede que ela chegue ao lock, ao CI ou a um pull request. Um uv antigo, que não conhece a opção, falha com mensagem clara em vez de resolver sem o corte.
**Trade-off.** Correção de segurança também espera, a menos que entre pelo Dependabot ou por `exclude-newer-package`; os quatro lugares precisam andar juntos (a lista está nas notas de manutenção do `specs/README.md`).

### ADR-4 — O pip-audit reprova só no que justifica furar a espera

**Decisão.** O `pip-audit` roda com `|| true`, e o `scripts/auditoria_severidade.py` decide: reprova em severidade alta, crítica ou desconhecida. O lock é exportado e auditado com `--no-deps`.
**Alternativas.** (a) o código de saída do próprio `pip-audit`, que reprova em qualquer aviso; (b) ignorar a auditoria até haver dependência de runtime.
**Porquê.** O `pip-audit` não informa a severidade e reprova em tudo; um aviso baixo travaria o CI por 7 dias sem que a correção possa entrar. A severidade vem do registro GHSA no OSV. Sem o dado, o script não presume que é leve. Sem `--no-deps`, o `pip-audit` resolveria de novo e auditaria outro conjunto.
**Trade-off.** Mais um script para manter e testar; a consulta ao OSV depende de rede no CI (os testes a simulam).

### ADR-5 — Revisão de dependências fora dos checks obrigatórios

**Decisão.** O `dependency-review` roda em todo pull request, mas não é check obrigatório da `main`; os escopos incluem `development`.
**Alternativas.** (a) check obrigatório; (b) só o escopo `runtime`, o padrão da Action.
**Porquê.** Uma CVE publicada depois de o pull request abrir não pode travar o pull request que a corrige. As ferramentas de desenvolvimento rodam no CI, então o escopo `development` importa.
**Trade-off.** Um pull request vermelho na revisão ainda pode ser mergeado; a decisão fica com quem revisa.

### ADR-6 — CodeQL como workflow, com a guarda de visibilidade

**Decisão.** O CodeQL roda num workflow versionado, e um job `visibilidade` consulta a API antes da análise.
**Alternativas.** (a) o "default setup" do GitHub; (b) ler `github.event.repository.visibility`.
**Porquê.** O default setup roda num runner fora do controle do repositório e seus runs não podem ser reexecutados. O plano gratuito não oferece code scanning em repositório privado, e a guarda pula a análise em vez de falhar; a API responde em qualquer gatilho, ao contrário do evento no `schedule`.
**Trade-off.** Um job a mais por run e um workflow para manter.

### ADR-7 — Matriz da 3.13 à 3.15, com dois checks obrigatórios

**Decisão.** O CI testa a 3.13 (o piso, o `python3` do Debian 13), a 3.14 (o `python3` do Debian 14, a próxima base das imagens do Postgres) e a 3.15 (a estável mais nova); os checks obrigatórios são os da 3.13 e da 3.14.
**Alternativas.** (a) só o piso; (b) as três obrigatórias.
**Porquê.** As duas obrigatórias são as versões que rodam nas imagens, hoje e na próxima base; a 3.15 avisa cedo de uma quebra sem travar o merge.
**Trade-off.** Uma quebra só na 3.15 pode entrar na `main`; ela aparece no CI e é corrigida antes de virar a versão de uma imagem.

### ADR-8 — Hook de pre-commit em Bash versionado, sem o framework `pre-commit`

**Decisão.** `.githooks/pre-commit` em Bash, ligado por `git config core.hooksPath .githooks`.
**Alternativas.** (a) o framework `pre-commit`, com o próprio arquivo de configuração e ambientes.
**Porquê.** O hook roda a mesma sequência do CI pelo `uv run`, com as versões do lock; o framework traria outra fonte de versões e mais uma ferramenta.
**Trade-off.** Cada clone liga o hook com um comando; sem ele, o CI é a única barreira.

### ADR-9 — Guardas do Claude Code no projeto, só para o que é do projeto

**Decisão.** Os hooks do Claude Code são versionados em `.claude/`, chamados por `$CLAUDE_PROJECT_DIR`, rodam com o `python3` do sistema e agem só sobre arquivos do projeto; o fim do turno roda ruff e mypy, sem o pytest.
**Alternativas.** (a) nenhum hook, confiando no pre-commit; (b) caminhos relativos no `settings.json`; (c) o portão inteiro no fim do turno.
**Porquê.** Com caminho relativo, numa subpasta, a edição que devia ser bloqueada passa. O assistente também edita arquivos de fora do projeto, que não são da conta destas guardas. O pytest pode estar vermelho no meio de uma mudança, e travar o turno por isso atrapalha mais do que protege. O `uv.lock` editado à mão corrompe o grafo.
**Trade-off.** Mais código para testar (`tests/test_hooks_claude.py`) e mensagens em ASCII, por causa da página de código do terminal do Windows.

### ADR-10 — O `setup-uv` instala o uv mais novo que a Action fixada conhece

**Decisão.** `version: latest-known` em todo `setup-uv`.
**Alternativas.** (a) uma versão do uv escrita no workflow; (b) `latest`, consultado na hora.
**Porquê.** A versão conhecida pela Action vem com o checksum dela e só muda quando o SHA da Action muda, o que acontece pelo Dependabot, depois da espera de 7 dias.
**Trade-off.** O uv do CI anda no passo das versões da Action, não no do uv.

### ADR-11 — Cancelar só o run obsoleto de pull request

**Decisão.** No `ci.yml` e no `codeql.yml`, um push novo no mesmo pull request cancela o run anterior; fora de pull request, cada run tem grupo próprio.
**Alternativas.** (a) nunca cancelar; (b) cancelar por branch, inclusive na `main`.
**Porquê.** O run obsoleto de um pull request gasta minutos sem informar nada; na `main`, nenhum commit pode ficar sem conferência.
**Trade-off.** Um bloco `concurrency` a mais em cada workflow, conferido por teste.

## Impacto no código existente

Repositório novo: não há código anterior nem migração. Os dois checks obrigatórios do ruleset estão presos ao app do GitHub Actions, para que outro app não os satisfaça com o mesmo nome.

## Estratégia de testes

Tudo offline, com `pytest`. Os pontos de encaixe e o que cada arquivo guarda:

- **`test_comando.py`** (RF-03, RF-04): `main(["--version"])` sai com 0 e o nome com a versão; `main([])` devolve 2 com o uso na saída de erro.
- **`test_versao.py`** (RF-03, ADR-2): a versão do pacote igual à do `pyproject.toml`.
- **`test_auditoria_severidade.py`** (RF-06, ADR-4): com o OSV simulado (o `urlopen` trocado), sem aviso, só baixa e moderada, alta e crítica, uma baixa junto de uma grave, o alias GHSA consultado primeiro, sem severidade, a consulta que falha, o 404 e o relatório fora do formato. Pega um filtro que deixa passar o grave ou reprova o leve; deixa passar um formato novo do OSV, que só a rede real mostraria.
- **`test_hooks_claude.py`** (RF-12, RNF-06, ADR-9): os comandos do `settings.json` partem de `$CLAUDE_PROJECT_DIR` e apontam scripts que existem; o `projeto.py` com os caminhos de dentro e de fora; a guarda do `uv.lock` com os casos que passam; a formatação só no `.py` do projeto; a validação só com `.py` mudado; o aviso da abertura. Deixa passar o comportamento do Claude Code em si, que só a sessão real mostra.
- **`test_readmes.py`** (RF-14): os dois READMEs, os títulos na mesma ordem, o link de troca e os links relativos, com controle positivo (há links relativos).
- **`test_impessoalidade.py`** (RF-15): o nome do mantenedor fora da licença e dos metadados, as ferramentas pessoais, os caminhos da máquina, os rastros de sessão e os links de memória, cada padrão com o controle positivo e os casos poupados. Pulado fora de um clone.
- **`test_workflows.py`** (RF-05, RF-06, RF-09, RNF-02, ADR-10, ADR-11): a concorrência, o `latest-known` em todo `setup-uv`, a chamada do `pip-audit` com o filtro e a revisão de dependências. Lê os workflows como texto, sem biblioteca de YAML (RNF-04).
- **Os próprios workflows** (RF-07, RNF-01): conferidos pelo job do zizmor no CI.
- **Configuração do repositório** (RF-11): conferida pela API, só leitura.

## Notas de implementação

- **Suíte:** 93 testes em cerca de 1,8 s (40 de impessoalidade, 26 dos hooks, 15 do filtro, 5 dos READMEs, 4 dos workflows, 2 da linha de comando, 1 da versão); cobertura de ramos de 93% sobre `copiafiel/` e `scripts/`.
- **Squash único:** o pull request #1 entrou como um commit (`e3c6faf`, 40 arquivos); o histórico de construção por etapa não ficou registrado, e as etapas do `tasks.md` agrupam o trabalho por tema.
- **Configuração conferida pela API em 2026-12-15:** ruleset `proteger-main` ativo com as cinco regras e os dois checks; secret scanning e proteção de push ligados; correções de segurança do Dependabot ligadas; relato privado ligado; `sha_pinning_required` ligado; token do Actions só de leitura e sem aprovar pull request.
