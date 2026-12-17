# Stack

Mapa das tecnologias que sustentam o Cópia Fiel: o que cada uma faz, por que foi escolhida e o que estudar para mexer no projeto. Não é exaustivo: o `uv.lock` tem o grafo completo de dependências, e as specs em [specs/002-backup/](../specs/002-backup/), [specs/003-publicacao/](../specs/003-publicacao/) e [specs/004-template-railway/](../specs/004-template-railway/) têm os ADRs; um ADR citado aqui é da 002, salvo quando o texto diz outra. As versões citadas são só a major e o piso do runtime; a versão exata está no lock, nos Dockerfiles e no `docker/instalar.sh`.

Como as partes se ligam: um agendador (o cron do Railway, ou qualquer um que rode um contêiner) dispara a imagem da major do banco; dentro dela, um programa Python, só com a biblioteca padrão, chama as ferramentas do Postgres, o `age` e o `rclone`.

```text
agendador -> imagem da major (postgres:NN-trixie + python3 + age + rclone)
               |- psql        (confere a major e exporta o snapshot)
               |- pg_dump     (copia o banco de origem naquele snapshot)
               |- pg_restore  (restaura num Postgres temporário, criado pelo initdb)
               |- age         (cifra com a chave pública)
               '- rclone      (envia ao bucket S3)
```

A publicação parte de uma tag `vX.Y.Z` e manda ao GitHub Container Registry (GHCR) a mesma imagem que passou pelos testes, sem construir de novo. O CI faz o mesmo caminho em todo pull request, com um registro local no lugar do GHCR e sem login nem atestação.

```text
tag vX.Y.Z -> conferir  (a tag, as versões do código e o commit na main)
           -> imagem    (por major: buildx -> arquivo OCI -> ponta a ponta -> Trivy e SBOM)
           -> publicar  (login e conferência da credencial -> skopeo envia X.Y.Z-pgNN -> actions/attest atesta -> skopeo move pgNN)
```

## Linguagem e packaging

### Python 3.13+

**O que é:** a linguagem do programa. Ele só orquestra: chama as ferramentas externas por `subprocess`, copia o dump de uma para outras por pipe e confere os resultados, sem dependência de runtime.

**Por que este:** o piso 3.13 é o `python3` do Debian 13, a base das imagens, com correção de segurança até 2029-10; assim a imagem instala o Python do próprio Debian. A alternativa era Bash, descartada por ser mais frágil para testar e tratar erro; só a biblioteca padrão, sem `boto3` nem driver do Postgres, mantém a imagem sem cadeia de dependências Python (ADR-1).

**Estudar:** `subprocess.Popen` (argumentos em lista, ambiente montado, pipes), `signal`, `tempfile`, `secrets`, `dataclasses`, `urllib.parse`, `argparse`.

**Docs:** <https://docs.python.org/3.13/library/subprocess.html>

### uv 0.13

**O que é:** gerenciador de projeto e de dependências Python: cria o ambiente, resolve versões e grava o `uv.lock`.

**Por que este, e não pip:** `pyproject.toml` com lock reprodutível numa ferramenta só, e o `exclude-newer = "7 days"` aplica o cooldown de uma semana a toda versão nova, o mesmo do Dependabot. O projeto é uma aplicação (`package = false`): o uv não o empacota, e a imagem copia o pacote para `/app`.

**Estudar:** `uv sync --locked`, `uv lock`, `uv run`, `uvx`, `[dependency-groups]`, `exclude-newer`.

**Docs:** <https://docs.astral.sh/uv/>

## Ferramentas de qualidade

### ruff 0.17

**O que é:** linter e formatador em uma ferramenta só, rápido, que cobre as regras de estilo, imports, segurança básica (`S`) e docstrings.

**Por que este, e não black + flake8:** uma ferramenta, uma configuração; o `ruff format` substitui o black.

**Estudar:** `ruff check`, `ruff format`, `select`/`ignore` no `pyproject.toml`, `per-file-ignores`, convenção de docstring do Google.

**Docs:** <https://docs.astral.sh/ruff/>

### mypy 2 (strict)

**O que é:** verificador de tipos estático; o modo `strict` exige anotação em tudo.

**Por que este:** os testes, scripts e hooks também são tipados, e o tipo pega cedo o erro de contrato entre as etapas do backup.

**Estudar:** anotações de tipo, `strict`, `dataclass`, `Protocol`, códigos de erro habilitados no `pyproject.toml`.

**Docs:** <https://mypy.readthedocs.io/en/stable/>

### pytest 9 e pytest-cov 7

**O que é:** o framework de testes e o medidor de cobertura (com ramos).

**Por que estes, e não unittest:** `assert` do próprio Python, fixtures e parametrização. Os testes unitários trocam o executor de processos por processos falsos programáveis e nunca usam a rede; o de ponta a ponta roda as imagens em Docker (ADR-11).

**Estudar:** fixtures (`tmp_path`, `monkeypatch`), `parametrize`, `skipif`, `pytest --cov`, `filterwarnings = error`.

**Docs:** <https://docs.pytest.org/en/stable/> e <https://pytest-cov.readthedocs.io/en/latest/>

## Imagem e ferramentas do backup

### Docker e `postgres:NN-trixie`

**O que é:** o contêiner que empacota tudo. A base é a imagem oficial do Postgres sobre o Debian 13 (trixie), fixada por digest, com o `python3`, o `age` e o `rclone` acrescentados pelo `docker/instalar.sh`.

**Por que este:** a imagem oficial já traz o `pg_dump`, o `pg_restore`, o `initdb` e o `pg_ctl` na major certa, e é nela que a restauração é provada. Há uma imagem por major (16 a 19), porque o `pg_dump` só faz backup de servidor da mesma major (ADR-2, ADR-3 e ADR-4). A imagem roda como o usuário `postgres`, com o `backup` como comando padrão (ADR-14).

**Estudar:** `FROM` por digest, `COPY --chmod`, `USER`, `ENTRYPOINT` e `CMD`, `.dockerignore`, `docker build -f`.

**Docs:** <https://docs.docker.com/reference/dockerfile/> e <https://hub.docker.com/_/postgres>

### pg_dump, pg_restore e initdb

**O que é:** as ferramentas do PostgreSQL que exportam o banco no formato custom (`-Fc`) e o restauram; o `initdb` e o `pg_ctl` criam e sobem o Postgres temporário em que a restauração é provada.

**Por que estas:** são o caminho oficial de backup lógico. O `pg_dump` lê um snapshot exportado (`--snapshot`), e a mesma transação conta as linhas da origem (ADR-7); o temporário escuta só num socket local, e o `pg_restore` roda com `--exit-on-error` lendo o dump por pipe (ADR-5 e ADR-6).

**Estudar:** `pg_dump -Fc --snapshot`, `pg_export_snapshot()`, `pg_restore --exit-on-error --no-owner --no-privileges`, `initdb`, `listen_addresses`, compatibilidade entre majors.

**Docs:** <https://www.postgresql.org/docs/current/app-pgdump.html> e <https://www.postgresql.org/docs/current/app-pgrestore.html>

### age 1

**O que é:** ferramenta de cifra de arquivos com chaves públicas e privadas.

**Por que este:** o contêiner recebe só as chaves públicas, e a privada fica com quem recupera; um vazamento do agendador ou do bucket não expõe os dados. Aceita mais de um destinatário, para uma segunda chave guardada offline. As chaves são validadas pelo próprio `age` antes do backup (ADR-13). Alternativas (GPG, 7z com senha) são mais complexas ou deixam o segredo de decifrar junto do serviço.

**Estudar:** `age-keygen`, cifrar para um destinatário (`-r`), decifrar com `-i`, guarda da chave privada.

**Docs:** <https://github.com/FiloSottile/age>

### rclone 1

**O que é:** cliente de linha de comando para armazenamento remoto, com suporte a S3.

**Por que este, e não boto3:** evita uma dependência Python e serve a qualquer armazenamento compatível com S3. O remote é definido só por variáveis de ambiente (`RCLONE_CONFIG_*`), e o `copyto` envia com `--s3-no-check-bucket`, `--no-check-dest` e `--s3-no-head`, para que a credencial só precise gravar (ADR-8).

**Estudar:** configuração por variáveis de ambiente, `copyto`, as opções do backend S3, provedores (`Cloudflare`, `Other`).

**Docs:** <https://rclone.org/s3/>

### versitygw

**O que é:** um gateway S3 que guarda os objetos num diretório local; no teste de ponta a ponta, é o bucket.

**Por que este:** roda num contêiner, sem conta em nenhum provedor e sem sair da rede local do Docker (ADR-12).

**Estudar:** o modo `posix`, as variáveis de acesso, a recusa da região `auto`.

**Docs:** <https://github.com/versity/versitygw>

## Agendamento

### Railway: cron, template e atualização automática

**O que é:** a plataforma onde o backup costuma rodar. O serviço com **Cron Schedule** sobe o contêiner na hora marcada, em UTC, e não tem restart policy: a execução que falha espera a seguinte. O template "Cópia Fiel" do marketplace cria esse serviço no projeto do banco, a partir da imagem `pg18`, com a agenda `0 3 * * *` e a atualização automática da imagem, que reimplanta o serviço quando a tag passa a apontar para outro digest (spec 004).

**Por que este:** o Railway roda a imagem publicada sem credencial de registro, liga o backup ao banco pela rede privada e pela referência `${{Postgres.DATABASE_URL}}`, e o template troca o fork e a construção por um formulário. O marketplace recusa um template cuja variável referencia um serviço de fora dele, por isso a `DATABASE_URL` vem vazia e a pessoa escreve a referência. A tabela de variáveis do README é o contrato do formulário (ADR-4 da 004), conferido pelo `tests/test_template_railway.py`.

**Estudar:** referências entre serviços (`${{Servico.VARIAVEL}}`), o Cron Schedule e o **Run now**, a atualização automática de imagem e as janelas dela, o editor de templates e os requisitos de publicação, e a CLI (`railway cron run`, `railway templates`).

**Docs:** <https://docs.railway.com/reference/cron-jobs>, <https://docs.railway.com/templates/create>, <https://docs.railway.com/deployments/image-auto-updates>

## Publicação

### GitHub Container Registry (GHCR)

**O que é:** o registro de imagens do GitHub, onde ficam as imagens publicadas (`ghcr.io/ryanvmorais/copiafiel`), duas tags por major: `X.Y.Z-pgNN`, que nunca muda de conteúdo, e `pgNN`, que acompanha a última versão.

**Por que este:** o workflow envia com o próprio `GITHUB_TOKEN`, sem segredo cadastrado, e o pacote fica ligado ao repositório pelo rótulo `org.opencontainers.image.source`. Outro registro, como o Docker Hub, pediria uma credencial guardada no repositório.

**Estudar:** pacotes do GitHub e a visibilidade deles, permissão `packages: write`, rótulos `org.opencontainers.image.*`.

**Docs:** <https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry>

### skopeo

**O que é:** ferramenta de linha de comando que lê e copia imagens entre registros e arquivos, sem daemon.

**Por que este:** vem instalado no runner, e o `skopeo copy --preserve-digests` falha em vez de enviar um digest diferente do arquivo OCI testado. O `scripts/publicacao.py` faz por ele as leituras (`inspect`), os envios e o movimento das tags `pgNN`. O `crane` e o `oras` teriam de ser baixados e fixados por hash, e o `docker push` reconstrói o manifesto (ADR-3 da spec 003).

**Estudar:** `skopeo inspect`, `skopeo copy --preserve-digests`, os transportes `oci-archive:` e `docker://`, `--tls-verify` e `--dest-tls-verify`, `skopeo login --password-stdin` e `skopeo login --authfile`.

**Docs:** <https://github.com/podman-container-tools/skopeo>

### actions/attest

**O que é:** a Action do GitHub que atesta um artefato: assina, com o Sigstore e a identidade do workflow, a proveniência (de que repositório, workflow e commit a imagem veio) e o SBOM, e grava as atestações no registro e no repositório.

**Por que esta:** quem usa a imagem confere a origem com o `gh attestation verify`, sem chave para guardar; o `cosign` com chave pediria um segredo, e as Actions `attest-build-provenance` e `attest-sbom` são invólucros desta (ADR-4 da spec 003). O SBOM atestado é o que o Trivy gera do mesmo arquivo OCI (ADR-5 da spec 003). Com `push-to-registry`, a Action só lê a credencial de `~/.docker/config.json`, por isso o login do `skopeo` grava nesse arquivo.

**Estudar:** SLSA e proveniência de build, o Sigstore (Fulcio e Rekor), `gh attestation verify --repo` e `--predicate-type`, permissões `id-token: write` e `attestations: write`.

**Docs:** <https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations> e <https://github.com/actions/attest>

### registry:3

**O que é:** a imagem oficial do registro de distribuição da OCI; no job `ensaio` do CI, é o registro local para onde as imagens vão no lugar do GHCR.

**Por que este:** em todo pull request, o envio real, o digest preservado, a retomada sem regravar e o movimento das `pgNN` rodam de verdade, sem credencial, e um erro no caminho de publicação aparece antes do lançamento (ADR-9 da spec 003). Fica fixado por digest e sobe à mão, como o versitygw.

**Estudar:** a API de distribuição da OCI (manifestos, tags, digests), serviço de contêiner num job do Actions.

**Docs:** <https://distribution.github.io/distribution/>

## CI e segurança

### GitHub Actions

**O que é:** a automação do repositório: roda lint, tipos, testes, o ponta a ponta de cada major, o ensaio da publicação e as verificações de segurança a cada PR, e publica as imagens a partir de uma tag de versão. A construção e os testes de cada major ficam num workflow reutilizável, o `imagem.yml`, chamado pelo CI e pela publicação.

**Por que esta:** o código vive no GitHub; as ações são fixadas por SHA (o Dependabot sobe o SHA e o comentário da versão juntos) e o `zizmor` confere isso.

**Estudar:** `on:`, `permissions` mínimas por job, `uses:` fixado por SHA, `strategy.matrix`, `workflow_call`, artefatos entre jobs, injeção de expressão em `run:`.

**Docs:** <https://docs.github.com/en/actions>

### Trivy

**O que é:** scanner de vulnerabilidades de imagem de contêiner: lista os pacotes do Debian e os binários Go da imagem e cruza com as bases de CVE.

**Por que este:** roda sobre o arquivo OCI recém-construído, em cada major, e reprova em severidade alta ou crítica com correção disponível. As exceções ficam no `.trivyignore.yaml`, cada uma com motivo e vencimento. Uma vez por semana, o `varredura-semanal.yml` aplica o mesmo portão às imagens publicadas, porque uma vulnerabilidade pode ser divulgada depois da versão. Do mesmo arquivo OCI, ele gera o SBOM em SPDX que a publicação atesta; como já está no pipeline e lê os binários Go, dispensa o Syft (ADR-5 da spec 003).

**Estudar:** `trivy image --input`, `--severity`, `--ignore-unfixed`, `--format spdx-json`, o formato do `.trivyignore.yaml`.

**Docs:** <https://trivy.dev/latest/docs/>

### CodeQL

**O que é:** análise estática de segurança do GitHub, que procura padrões de vulnerabilidade no código Python e nos workflows.

**Por que este:** grátis em repositório público e integrado ao GitHub; complementa o `S` do ruff com análise de fluxo de dados.

**Estudar:** o workflow `codeql.yml`, a aba Security > Code scanning, o que é um alerta e como triar.

**Docs:** <https://codeql.github.com/docs/>

### zizmor

**O que é:** auditor de workflows do GitHub Actions: aponta ação sem pin, permissão excessiva e injeção de expressão.

**Por que este:** os workflows têm acesso ao repositório; um erro ali vira vetor de ataque. Roda com `uvx`, sem entrar como dependência.

**Estudar:** as regras principais (`unpinned-uses`, `template-injection`, `excessive-permissions`) e como ler o relatório.

**Docs:** <https://docs.zizmor.sh/>

### pip-audit

**O que é:** confere se alguma dependência travada no `uv.lock` tem CVE conhecida.

**Por que este:** roda sobre o grafo travado (exportado do lock), sem resolver nada de novo, a cada PR e uma vez por semana; um filtro reprova só a partir de uma severidade mínima.

**Estudar:** `uv export`, `pip-audit --requirement`, leitura de um aviso (CVE, versão corrigida).

**Docs:** <https://github.com/pypa/pip-audit>

### Dependabot

**O que é:** serviço do GitHub que abre PRs de atualização das dependências (`uv`), das ações do GitHub e das imagens base (`docker`, um bloco por major).

**Por que este:** integrado ao repositório; usa cooldown de 7 dias e um PR por ecossistema, e as atualizações de segurança ignoram o cooldown. Cada bloco `docker` ignora a subida de major, para a pasta `pg17` não virar 18. O `age`, o `rclone`, o versitygw e o `registry` do ensaio ficam fora dele e sobem à mão.

**Estudar:** `.github/dependabot.yml` (`cooldown`, `groups`, `ignore`), diferença entre atualização de versão e de segurança.

**Docs:** <https://docs.github.com/en/code-security/dependabot>

## O que deliberadamente não está na stack

- **Bash no programa:** testar e tratar erro em script shell é frágil; o Python orquestra as ferramentas. O `docker/instalar.sh` é a exceção, porque é ele que instala o `python3`.
- **boto3, psycopg e outras bibliotecas de runtime:** o `rclone` já fala S3 e o `psql` já fala com o Postgres; sem dependência, a imagem tem menos superfície de ataque.
- **Tag `latest`:** a major do `pg_dump` tem de ser a do servidor; cada imagem leva a sua major.
- **Outra arquitetura além de `linux/amd64` e outro registro além do GHCR:** o Railway roda em amd64, uma segunda arquitetura dobraria o tempo do CI, e outro registro pediria uma credencial guardada.
- **Recuperação a um instante qualquer (PITR, WAL) e backup de volumes:** fora do escopo; o foco é o dump lógico do banco.
- **Execução fora do contêiner:** a major certa e a prova de restauração dependem da imagem.
- **black, flake8 e pip:** o ruff e o uv os substituem.

## Peças menores

| Peça | Para que serve |
| --- | --- |
| `.githooks/pre-commit` | confere o projeto antes de cada commit |
| `.python-version` | fixa o Python local no piso (3.13) |
| `.gitattributes` | normaliza fim de linha |
| `.dockerignore` | deixa fora do contexto de build tudo o que a imagem não copia |
| `.trivyignore.yaml` | as exceções do Trivy, com motivo e vencimento |
| `.env.example` | as oito variáveis do backup, com valores de exemplo |
| GitHub dependency-review | barra PR que traz dependência vulnerável |
