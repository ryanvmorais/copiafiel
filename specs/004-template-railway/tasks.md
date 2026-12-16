---
feature: Template do Railway que agenda o backup a partir da imagem publicada
status: concluído
date: 2026-12-15
related:
  - 004-template-railway/requirements.md
  - 004-template-railway/design.md
origin: concepção
---

# 004 — Template do Railway — Tarefas

Cada etapa é um pull request. Todo teste novo é visto falhando uma vez pela sabotagem da linha que ele guarda, e o pull request registra a sabotagem. O portão de qualidade de cada etapa é:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

## Etapa 0 — A tabela de variáveis amarrada ao programa

Bloqueada por: nenhuma.

Entrega de ponta a ponta: uma variável que o programa passe a ler, deixe de ler ou mude de obrigatória para opcional faz a suíte falhar até a tabela de variáveis dos dois READMEs acompanhar. Não depende do template nem da imagem publicada.

- [x] `tests/test_template_railway.py`: o ambiente anotado (um `Mapping` que registra cada nome consultado por `get`, `[]` ou `in`) e o ambiente válido de exemplo. — ADR-6
- [x] `tests/test_template_railway.py`: as variáveis consultadas pelo `configuracao.ler`, menos as do `AMBIENTE_MINIMO`, são as da tabela de cada README, e a coluna de obrigatória de cada uma bate com o `ler` levantar `ErroDeConfiguracao` sem ela (controle positivo: o conjunto anotado contém as seis obrigatórias). Sabotagens: uma linha a menos na tabela do `README.en.md`; "não" numa obrigatória; uma leitura de `S3_TESTE` acrescentada ao `ler`, só localmente. — RF-02, RF-08, ADR-4, ADR-6
- [x] Portão de qualidade. — 302 passed, 3 skipped; ruff e mypy verdes

## Etapa 1 — O template publicado e o README com os três caminhos

Bloqueada por: Etapa 0 e a primeira versão publicada, com o pacote do GHCR público.

Entrega de ponta a ponta: o template está no marketplace do Railway, foi implantado num projeto de teste e fez um backup que voltou pelo bloco de recuperação; o README leva ao template pelo botão e documenta os três caminhos, a troca de major e a de tag.

- [x] O template, com o serviço como no modelo de dados do design, conferido num projeto que já tem um PostgreSQL criado pelo menu de bancos: a major desse banco, e quais configurações do serviço (agenda, restart policy, atualização automática) o template guarda e quais viram passo do README. — RF-01, RF-02, RNF-01, RNF-02, ADR-1, ADR-2, ADR-3
- [x] A execução do RF-07 nesse projeto: código 0, o objeto no bucket e a recuperação pelo bloco do README. — RF-07
- [x] O template publicado no marketplace, com o código que o botão usa. — ADR-5
- [x] `README.md` e `README.en.md`: o botão; os passos comuns e os três caminhos do início rápido, na ordem do RF-06, com os passos que o ADR-2 transferiu; a subseção da troca de major e da escolha entre `pgNN` e `X.Y.Z-pgNN`; a correção da referência quando o banco não se chama `Postgres`. — RF-03, RF-04, RF-05, RF-06, ADR-2, ADR-5
- [x] `tests/test_template_railway.py`: os dois READMEs têm o botão com o mesmo endereço, no formato do ADR-5; a imagem do caminho do template é uma `ghcr.io/ryanvmorais/copiafiel:pgNN` com Dockerfile em `docker/`, nunca `latest` (controle positivo: a imagem é encontrada nessa seção). Sabotagens: o endereço diferente num dos READMEs; `:latest` no lugar de `:pg18`. — RF-05, RF-08, ADR-5
- [x] `CLAUDE.md` e `docs/stack.md`: o template na visão geral e na parte do agendador; o "Não regredir" ganha a tabela de variáveis como contrato do template. — ADR-4
- [x] `design.md`: as notas de implementação com a major do banco, o que o template guardou (ADR-2) e o resultado da execução; os desvios, se houver. — RF-07, ADR-2
- [x] O pull request registra o resultado do RF-07 (código de saída, tamanho e nome do objeto sem o prefixo, resultado da recuperação), sem segredo, URL de banco, endpoint de conta ou nome de projeto. — RF-07
- [x] Portão de qualidade. — 324 passed, 3 skipped; ruff e mypy verdes
