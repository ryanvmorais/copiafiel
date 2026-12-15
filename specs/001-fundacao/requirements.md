---
feature: Fundação do repositório
status: concluído
date: 2026-12-15
related: []
origin: engenharia reversa
---

# 001 — Fundação do repositório — Requisitos

## Contexto e problema

O Cópia Fiel vai lidar com o que há de mais sensível num projeto: a URL de conexão do banco, as credenciais do armazenamento e o próprio conteúdo do banco. Um projeto assim não pode ganhar o portão de qualidade e a trilha de segurança depois do código: eles precisam estar de pé antes da primeira linha do backup, para que cada mudança no programa já passe por eles.

Esta spec registra, por engenharia reversa, a fundação que o pull request #1 construiu (commit `e3c6faf`): o portão local e no CI, o lock com a espera de 7 dias, a auditoria das dependências, dos workflows e do código, o Dependabot, a proteção da `main`, as guardas do Claude Code, os arquivos de comunidade e a documentação bilíngue. O pacote `copiafiel/` tem só a linha de comando mínima, o bastante para cada verificação do portão ter o que conferir; o backup em si é a spec 002.

## Objetivos

- Um portão único (lint, formatação, tipos e testes) que roda igual no hook de pre-commit, no CI e na mão de quem desenvolve.
- A trilha de segurança nos workflows: dependências travadas, dependências novas no pull request, código e os próprios workflows.
- Cadeia de suprimentos endurecida desde o primeiro commit: Actions por SHA, permissões mínimas e espera de 7 dias para versão nova.
- A `main` protegida, com os checks de qualidade obrigatórios.
- Arquivos de comunidade, a política de segurança e o README em português e em inglês, com testes que guardam a paridade e a impessoalidade.

## Não-objetivos

- O backup, a prova de restauração, a cifra e o envio: são a spec 002.
- Imagem de contêiner e Dockerfiles: nascem com o backup, na spec 002.
- Publicar o pacote ou uma imagem: o primeiro lançamento é a `1.0.0`.
- CI em Windows ou macOS: o programa roda num contêiner Linux.

## Personas

- **Quem contribui:** como pessoa que abre um pull request, quero rodar no meu clone o mesmo portão do CI, para saber antes do push se a mudança passa.
- **Quem revisa a segurança:** como pessoa que avalia se dá para confiar o banco ao Cópia Fiel, quero ver a cadeia de suprimentos e as verificações automáticas declaradas e testadas, para não depender de promessa.

## Requisitos funcionais

### Portão e ambiente

### RF-01 — Rodar o portão de qualidade antes de cada commit

- **Given** um clone com o hook ligado (`git config core.hooksPath .githooks`)
  **When** a pessoa faz um commit
  **Then** rodam, nesta ordem, `ruff check`, `ruff format --check`, `mypy` e `pytest --cov`, e o primeiro passo que falhar aborta o commit.
- **Given** um arquivo fora da formatação
  **When** o hook roda
  **Then** ele aponta o arquivo e não o altera.

### RF-02 — Reproduzir o ambiente a partir do lock

- **Given** um clone novo e o `uv` 0.13 ou mais novo
  **When** a pessoa roda `uv sync`
  **Then** o ambiente sai do `uv.lock`, com as ferramentas do grupo `dev`, e nenhuma versão publicada há menos de 7 dias entra numa resolução nova.
- **Given** o CI
  **When** ele instala as dependências
  **Then** usa `uv sync --locked`, que falha se o lock não bater com o `pyproject.toml`.

### Linha de comando mínima

### RF-03 — Mostrar a versão

- **Given** o pacote no diretório de trabalho, sem instalação
  **When** a pessoa roda `python -m copiafiel --version`
  **Then** a saída é `copiafiel <versão>` e o código é 0.
- **Given** a versão em `copiafiel/__init__.py` e a do `pyproject.toml`
  **When** a suíte roda
  **Then** as duas são iguais.

### RF-04 — Sem argumento, falhar com o código 2

- **Given** nenhum argumento
  **When** a pessoa roda `python -m copiafiel`
  **Then** o uso aparece na saída de erro e o código é 2, o mesmo do argumento errado: num agendador, uma chamada incompleta aparece como falha, nunca como backup feito.

### CI e trilha de segurança

### RF-05 — Rodar o portão no CI em todo Python suportado

- **Given** um pull request, um push na `main` ou um disparo manual
  **When** o workflow `CI` roda
  **Then** o job `Qualidade (Python X)` executa a sequência do hook na 3.13, na 3.14 e na 3.15, sem que a falha de uma versão cancele as outras.
- **Given** um push novo no mesmo pull request
  **When** um run anterior ainda está em andamento
  **Then** o anterior é cancelado; fora de pull request, nenhum run cancela outro.

### RF-06 — Auditar as dependências travadas

- **Given** o lock exportado
  **When** o `pip-audit` roda (no CI e toda segunda-feira, no `pip-audit.yml`)
  **Then** o relatório passa pelo `scripts/auditoria_severidade.py`, que reprova só em severidade alta, crítica ou desconhecida e mostra a baixa e a moderada no log.
- **Given** um aviso sem severidade em nenhum registro, ou uma consulta ao OSV que falha
  **When** o filtro avalia o aviso
  **Then** a severidade conta como desconhecida e reprova.
- **Given** um relatório ausente ou fora do formato
  **When** o filtro roda
  **Then** ele sai com o código 2.

### RF-07 — Auditar os próprios workflows

- **Given** qualquer run do `CI`
  **When** o job `Workflows (zizmor)` roda
  **Then** qualquer achado do zizmor nos workflows reprova o job, com as checagens online ligadas pelo token de leitura do run.

### RF-08 — Analisar o código com o CodeQL

- **Given** um repositório público
  **When** o `codeql.yml` roda (pull request, push na `main` e todo domingo)
  **Then** o código Python e os workflows são analisados.
- **Given** um repositório privado no plano gratuito, que não oferece a análise
  **When** o workflow roda
  **Then** o job `visibilidade` consulta a API e a análise é pulada, sem falhar; uma visibilidade que não seja pública nem privada falha.

### RF-09 — Revisar as dependências que o pull request acrescenta

- **Given** um pull request para a `main` num repositório público
  **When** o `dependency-review.yml` roda
  **Then** ele falha se o pull request acrescentar uma dependência com vulnerabilidade de severidade alta ou maior, nos escopos de runtime, de desenvolvimento e desconhecido.

### RF-10 — Manter dependências e Actions em dia

- **Given** uma versão nova de uma ferramenta do grupo `dev` ou de uma Action
  **When** o Dependabot roda (todo domingo)
  **Then** ele abre o pull request depois da espera de 7 dias, com as atualizações minor e patch de cada ecossistema agrupadas, e a atualização de segurança não espera.

### RF-11 — Proteger a `main`

- **Given** a `main` do repositório
  **When** alguém tenta apagá-la, forçar um push ou mergear sem pull request
  **Then** o ruleset `proteger-main` recusa, exige histórico linear e exige os checks `Qualidade (Python 3.13)` e `Qualidade (Python 3.14)` verdes.
- **Given** a configuração do repositório
  **When** ela é lida pela API
  **Then** o relato privado de vulnerabilidade, o secret scanning com a proteção de push, as correções de segurança do Dependabot e a exigência de Action por SHA estão ligados, e o token do Actions é só de leitura e não aprova pull request.

### Guardas e documentação

### RF-12 — Guardar a sessão do Claude Code

- **Given** uma sessão do Claude Code no repositório
  **When** ela abre, edita um arquivo ou termina um turno
  **Then** os hooks de `.claude/hooks/` avisam do ambiente ou do pre-commit ausente na abertura, recusam a edição direta do `uv.lock` do projeto, formatam o `.py` do projeto editado e, no fim do turno com `.py` mudado, rodam o ruff e o mypy.
- **Given** um arquivo fora do projeto (outra pasta, uma pasta vizinha de nome parecido, um temporário)
  **When** a sessão o edita
  **Then** nenhum hook age sobre ele.

### RF-13 — Oferecer os arquivos de comunidade e a política de segurança

- **Given** quem chega ao repositório
  **When** abre os arquivos da raiz e o seletor de issues
  **Then** encontra o `CONTRIBUTING.md`, o `CODE_OF_CONDUCT.md`, o `SECURITY.md` (relato privado, confirmação em até 7 dias, divulgação coordenada em até 90 dias, escopo), os modelos de issue, sem issue em branco, e o modelo de pull request.

### RF-14 — Documentar nos dois idiomas, com paridade

- **Given** o `README.md` e o `README.en.md`
  **When** a suíte roda
  **Then** os dois existem, têm os mesmos títulos na mesma ordem, cada um aponta o outro nas primeiras linhas e todo link relativo aponta um arquivo que existe.

### RF-15 — Manter o repositório impessoal

- **Given** os arquivos versionados
  **When** a suíte roda num clone
  **Then** o nome do mantenedor aparece só na licença e nos metadados, e `CLAUDE.md`, `.claude/` e `specs/` não citam ferramenta pessoal, caminho da máquina, rastro de sessão nem link para a memória do assistente.

### RF-16 — Não versionar dump, chave nem segredo

- **Given** um dump, um arquivo cifrado, uma chave do age ou um `.env` na pasta do clone
  **When** a pessoa roda `git status`
  **Then** o `.gitignore` os esconde (`*.dump`, `*.backup`, `*.sql`, `*.age`, `key.txt`, `*.key`, `.env`).

### Testes

### RF-17 — Manter uma suíte offline que guarde a fundação

- **Given** a suíte
  **When** ela roda
  **Then** confere a linha de comando, a versão única, o filtro de severidade (com a consulta ao OSV simulada), os hooks do Claude Code, a paridade dos READMEs, a impessoalidade e os trechos dos workflows que o zizmor não vê (a concorrência, o `setup-uv`, a chamada do `pip-audit` e a revisão de dependências), sem rede e sem espera real; os testes negativos têm controle positivo.

## Requisitos não funcionais

### RNF-01 — Cadeia de suprimentos dos workflows

Todo `uses:` é fixado por SHA completo, com a versão num comentário; o `permissions:` do topo de cada workflow é só de leitura, e só o job que analisa ganha a escrita de que precisa; todo checkout usa `persist-credentials: false`; todo job tem `timeout-minutes:`; o runner é `ubuntu-26.04`, nunca `ubuntu-latest`. O repositório exige o SHA nas configurações do Actions, e o zizmor do RF-07 passa sem achado.

### RNF-02 — Espera de 7 dias para versão nova

Uma versão publicada há menos de 7 dias não entra pelo `uv lock` (`[tool.uv] exclude-newer`), pelas ferramentas que o CI roda com `uvx` (`--exclude-newer "7 days"`), pelo Dependabot (`cooldown`) nem pelo `setup-uv` (`version: latest-known`). Os quatro lugares andam juntos; a correção de segurança entra pelo Dependabot ou por `exclude-newer-package`.

### RNF-03 — Piso de Python

O piso é a 3.13, o `python3` do Debian 13. O `requires-python`, o `.python-version`, o `target-version` do ruff e o `python_version` do mypy dizem o mesmo, e o CI testa da 3.13 até a 3.15.

### RNF-04 — Sem dependência de runtime

O `[project] dependencies` é vazio: o pacote usa só a biblioteca padrão, e as ferramentas ficam no grupo `dev`, só com piso.

### RNF-05 — Rigor do portão

O mypy roda em modo `strict` em `copiafiel/`, `tests/`, `scripts/` e `.claude/hooks/`; o ruff confere as regras `E F I UP B SIM C4 RUF D S` em 100 colunas; o pytest roda com `filterwarnings = ["error"]`; a cobertura é medida com ramos, sem meta numérica.

### RNF-06 — Hooks que não travam a sessão por erro próprio

Um hook do Claude Code que recebe uma entrada inválida ou não acha o ambiente não bloqueia a sessão; só a guarda do `uv.lock` e a validação do fim do turno bloqueiam, e a validação só avisa quando já está repetindo. As mensagens dos hooks são em ASCII, porque a página de código do terminal do Windows corrompe a letra acentuada.

## Perguntas em aberto

Nenhuma.

## Decisões resolvidas

Decisões de projeto de 2026-12-15, tomadas antes do esqueleto:

1. **Python só com a biblioteca padrão,** no lugar de um script em Bash: a estimativa do programa passava de 300 linhas, acima do que um script de shell sustenta com testes.
2. **Público desde o primeiro push,** depois de uma auditoria de segurança do esqueleto local.
3. **Português no código, nos commits, na documentação e nas mensagens do programa;** o README também em inglês, como tradução fiel.
4. **O primeiro lançamento é a `1.0.0`;** antes dele, o histórico se marca por marcos `v0.N`, e esta spec é o `v0.1`.
5. **O pull request #1 leva só a fundação;** o backup vem na spec 002, num pull request próprio, acompanhado por uma issue.
