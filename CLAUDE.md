# CLAUDE.md

Orientação para o Claude Code (claude.ai/code) ao trabalhar neste repositório.

## Visão geral

O Cópia Fiel faz backup de um banco PostgreSQL para um armazenamento compatível com S3 (Cloudflare R2, Backblaze B2, AWS S3), pensado para rodar como cron no Railway. A cada execução, o `copiafiel backup` confere a major do servidor, gera o dump com o `pg_dump`, restaura esse dump num Postgres temporário dentro do próprio contêiner e compara as contagens de linhas de cada tabela com as da origem, cifra com a chave pública do [age](https://age-encryption.org/) e envia com o `rclone`. O pacote `copiafiel/` usa só a biblioteca padrão e orquestra essas ferramentas por `subprocess`; há uma imagem por major do Postgres (16 a 19), construída e testada de ponta a ponta no CI. Uma tag `vX.Y.Z` publica as quatro no GHCR (`ghcr.io/ryanvmorais/copiafiel`), com a proveniência e o SBOM atestados. A versão publicada é a `1.0.1`; a `1.0.0` parou nas atestações e foi substituída por ela. No Railway, o template "Cópia Fiel" do marketplace cria o serviço no projeto do banco a partir da `pg18`, com a agenda diária e a atualização automática da imagem; o template vive no Railway, e o repositório guarda o contrato dele na tabela de variáveis e no início rápido dos READMEs ([specs/004-template-railway/](specs/004-template-railway/)). O que o backup faz em detalhe, com os ADRs, está em [specs/002-backup/](specs/002-backup/), e a publicação, em [specs/003-publicacao/](specs/003-publicacao/); funcionalidade nova nasce como spec, em [specs/](specs/).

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

# Roda a linha de comando a partir do código, como a imagem roda
uv run python -m copiafiel --version

# Constrói a imagem de uma major (16 a 19), da raiz do repositório
docker build -f docker/pg17/Dockerfile -t copiafiel:pg17 .

# O teste de ponta a ponta dessa imagem (pulado sem COPIAFIEL_PONTA_A_PONTA=1)
COPIAFIEL_PONTA_A_PONTA=1 COPIAFIEL_MAJOR=17 uv run pytest tests/ponta_a_ponta

# Auditoria dos workflows, como o job `workflows` do CI
GH_TOKEN=$(gh auth token) uvx --exclude-newer "7 days" zizmor .github/workflows

# Os rótulos OCI que a publicação dá à imagem de uma major (sem rede; os outros subcomandos
# estão na docstring do script)
uv run --no-project scripts/publicacao.py rotulos --revisao "$(git rev-parse HEAD)" --major 17

# Sobe um pacote no lock (o cooldown de 7 dias do [tool.uv] vale aqui também)
uv lock --upgrade-package ruff
```

## Arquitetura

- **`copiafiel/`:** o pacote. Roda na imagem com o `python3` do Debian, sem ser instalado (`[tool.uv] package = false`); por isso a versão mora em `copiafiel/__init__.py` e um teste a compara com a do `pyproject.toml`. Os módulos, na ordem da execução: `__main__.py` (linha de comando e códigos de saída), `configuracao.py` (lê e valida as variáveis e monta o ambiente de cada processo), `origem.py` (major, sessão do snapshot, `pg_dump` e contagem), `prova.py` (o Postgres temporário só por socket), `backup.py` (orquestra, copia o dump para o `age` e o `pg_restore` ao mesmo tempo e garante a limpeza), `envio.py` (nome do objeto e `rclone copyto`) e `registro.py` (o log, com a máscara de segredos).
- **`copiafiel/processos.py`:** a fronteira com o sistema, o único módulo que importa o `subprocess`; todo processo abre com lista de argumentos, sem shell, e com o ambiente montado por quem chama. Os testes unitários trocam o `ExecutorDoSistema` pelos processos falsos de `tests/falsos.py`.
- **Uma imagem por major do Postgres:** `docker/pgNN/Dockerfile` parte da imagem oficial `postgres:NN-trixie`, fixada por digest, e roda o `docker/instalar.sh` (o `python3` do Debian, o `age` e o `rclone` com o SHA-256 conferido). Os quatro Dockerfiles só diferem no `FROM`, e o `tests/test_docker.py` confere. O `pg_dump` só faz backup de servidor da mesma major (ADR-4), por isso não há imagem `latest`.
- **`tests/ponta_a_ponta/`:** constrói a origem, sobe o versitygw como S3 local, roda a imagem e executa o bloco de recuperação lido do `README.md` (`tests/recuperacao.py`). Roda dentro do `imagem.yml`, a seguir.
- **`.github/workflows/imagem.yml`:** o workflow reutilizável que constrói cada major uma vez, como arquivo OCI (`buildx` sem a proveniência e o SBOM próprios), confere que a imagem carregada no Docker tem o digest do arquivo, roda o ponta a ponta, passa o Trivy (as exceções ficam no `.trivyignore.yaml`, cada uma com motivo e vencimento) e gera o SBOM; o arquivo e o SBOM viram o artefato `imagem-pgNN`. O `ci.yml` o chama em todo pull request e na `main`, e o job `ensaio` publica os quatro arquivos num `registry:3` local, sem credencial; o `publicacao.yml` o chama numa tag `vX.Y.Z`, entre o job `conferir` e o `publicar`, que entra no GHCR com a credencial no `~/.docker/config.json` (o único arquivo que o `actions/attest` lê), confere que ela está lá, envia, atesta cada digest e só então move as `pgNN`.
- **`.github/workflows/varredura-semanal.yml`:** toda segunda, passa pelas quatro `pgNN` publicadas o mesmo portão do Trivy e as mesmas exceções do `imagem.yml`. Run vermelho pede uma versão patch ou, se a falha não é alcançável, uma exceção com motivo e prazo.
- **`scripts/publicacao.py`:** toda decisão da publicação (conferir a tag, rótulos, digest do arquivo OCI, `enviar` e `mover` pelo `skopeo`), só com a biblioteca padrão e testada sem rede por `tests/test_publicacao.py`; o YAML só encadeia os passos, e o mesmo script roda no ensaio e no GHCR. Os testes dos workflows (`tests/test_workflows.py`) leem o YAML como texto.
- **`scripts/auditoria_severidade.py`:** o filtro do pip-audit, usado pelo CI e pelo `pip-audit.yml` semanal.
- **`.claude/hooks/`:** hooks do Claude Code deste repositório (diagnóstico na abertura da sessão, bloqueio da edição do `uv.lock`, formatação do `.py` editado, ruff e mypy no fim do turno). Rodam com o `python3` do sistema e são testados por `tests/test_hooks_claude.py`.

### Não regredir

- ⚠️ O dump nunca chega ao armazenamento sem cifra, e nada dele fica em claro no contêiner depois da execução, nem quando ela falha ou é interrompida. O `SECURITY.md` promete isso.
- ⚠️ A senha da URL do banco e as chaves do armazenamento nunca aparecem no log, numa mensagem de erro, num arquivo ou na linha de comando de um processo; cada processo recebe só as variáveis que usa.
- ⚠️ A chave privada do age nunca é necessária no contêiner: ele só cifra, com a pública.
- ⚠️ O conteúdo do dump nunca roda como superusuário na prova: o `pg_restore` e a contagem conectam com o papel `restauracao`, e o superusuário do temporário só cria esse papel, o banco da prova e as extensões da origem, antes do dump.
- ⚠️ O programa nunca lê, lista nem apaga o bucket: envia com nome único e sem o HEAD, para a credencial só precisar gravar (ADR-8).
- ⚠️ Só o código 0 diz que o dump, a prova, a cifra e o envio deram certo; a prova que falha sobe o arquivo cifrado mesmo assim e sai com 3 (ADR-10).
- ⚠️ O bloco `bash` da seção de recuperação do README é executado pelo teste de ponta a ponta: mudá-lo muda o teste, e o do `README.en.md` precisa ser idêntico.
- ⚠️ A tabela de variáveis dos READMEs é o contrato do template do Railway: uma variável que o programa passe a ler, deixe de ler ou mude de obrigatória muda a tabela e o formulário do template no mesmo PR, e o `tests/test_template_railway.py` falha até a tabela acompanhar. O botão "Deploy on Railway" tem o mesmo endereço nos dois READMEs, e a imagem do caminho do template é sempre uma `pgNN`, nunca `latest`.
- ⚠️ Sem argumento, a linha de comando sai com código 2: num cron, uma chamada incompleta aparece como falha, nunca como backup feito.
- ⚠️ A tag `X.Y.Z-pgNN` nunca muda de conteúdo: o `enviar` lê as quatro no registro antes de enviar qualquer uma, uma com outro digest falha sem enviar nada, e uma com o mesmo digest fica como está (a retomada).
- ⚠️ Só o job `publicar` do `publicacao.yml` escreve: `packages`, `id-token` e `attestations: write` ficam nele, o `ensaio` e os outros jobs só leem, e nenhum workflow usa segredo cadastrado (o login é pelo `GITHUB_TOKEN`).
- ⚠️ O que vai ao registro é o arquivo OCI que o `imagem.yml` testou, com o digest preservado; nenhum workflow chama `skopeo copy`, `docker push`, `crane` ou `oras` fora do script, e nenhuma `pgNN` se move antes das atestações das quatro majors.
- ⚠️ O login do `publicar` grava a credencial com `--authfile "$HOME/.docker/config.json"`, e um passo a confere antes do primeiro envio: em outro arquivo, as imagens chegam ao registro sem as atestações, como na `1.0.0`.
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
- **Versão:** o primeiro lançamento foi a `1.0.0`, substituída pela `1.0.1`; antes dele, as specs entregaram marcos `v0.x`, sem tag nem imagem própria. O contrato (o que é major, minor e patch, a depreciação e o ritmo das versões) está em `docs/estabilidade.md`.
- **CHANGELOG:** a regra está no `CONTRIBUTING.md`; os grupos do Keep a Changelog ficam em português (Adicionado, Alterado, Obsoleto, Removido, Corrigido, Segurança).
- **Python:** o piso é a 3.13, o `python3` do Debian 13, que roda o pacote na imagem (`.python-version`, `requires-python`, ruff e mypy andam juntos). O CI testa da 3.13 até a 3.15; a 3.14 é o `python3` do Debian 14, a próxima base das imagens oficiais do Postgres.

## Testes

- Todo teste novo ou mudado é **visto falhando uma vez** antes do commit: quebre a linha que ele protege, rode, desfaça. O PR diz o que foi quebrado.
- Teste negativo ("não acontece X") vem com o controle positivo e confere que o caminho rodou.
- Nenhum teste fala com a rede real, e nenhum espera de verdade (sleep, backoff, timeout). O de ponta a ponta usa só a rede local do Docker e é pulado fora do job dele.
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
- As imagens base são fixadas por digest, e o Dependabot as sobe, um bloco `docker` por major. O `age` e o `rclone` (versão e SHA-256 no `docker/instalar.sh`), o versitygw (em `tests/ponta_a_ponta/test_ponta_a_ponta.py`) e o `registry` do ensaio (no `ci.yml`) ficam fora do Dependabot: sobem à mão, com a mesma espera de 7 dias. O `skopeo` é o da imagem do runner, e o log do ensaio e da publicação mostra a versão.
- As ferramentas ficam em `[dependency-groups] dev` só com piso (`>=`); o `uv.lock` trava o grafo.
- As ferramentas de linha de comando do CI (pip-audit, zizmor) rodam por `uvx`, fora do lock, com o mesmo cooldown. O relatório do pip-audit passa por `scripts/auditoria_severidade.py`, que só reprova em severidade alta, crítica ou desconhecida (a que justifica furar a espera de 7 dias); baixa e moderada saem no log.
