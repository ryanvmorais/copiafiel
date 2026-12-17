---
feature: Publicação das imagens no GHCR com proveniência e SBOM atestados
status: concluído
date: 2026-12-15
related:
  - 003-publicacao/requirements.md
  - 002-backup/design.md
origin: concepção
---

# 003 — Publicação das imagens no GHCR — Design

## Visão geral da abordagem

A construção e os testes de cada imagem saem do `ci.yml` para um workflow reutilizável, o `imagem.yml`. Por major, ele constrói a imagem uma vez, como um arquivo OCI; carrega esse arquivo no Docker para o teste de ponta a ponta; passa o Trivy no próprio arquivo, para as vulnerabilidades e para o SBOM; e guarda o arquivo e o SBOM como artefato do run. Dois workflows o chamam. O `ci.yml`, em todo pull request e na `main`, termina num job `ensaio` que publica os quatro arquivos num registro OCI local, sem credencial. O `publicacao.yml`, numa tag `vX.Y.Z`, confere a tag e termina no job `publicar`, o único com permissão de escrita, que envia os mesmos arquivos ao GHCR, atesta cada digest e só então move as tags `pgNN`.

A decisão do que enviar mora no `scripts/publicacao.py`, só com a biblioteca padrão: calcular as tags e os rótulos, conferir a tag contra as versões do código, comparar o digest de cada arquivo com o do registro e chamar o `skopeo`. O YAML só encadeia os passos, e o mesmo script roda no ensaio e na publicação; o que o ensaio não exercita é o login no GHCR e a atestação.

## Layout de módulos e componentes

| Arquivo | Muda | O que faz |
| --- | --- | --- |
| `.github/workflows/imagem.yml` | novo | Reutilizável (`workflow_call`): matriz das quatro majors; constrói o arquivo OCI, testa, varre, gera o SBOM e guarda o artefato |
| `.github/workflows/ci.yml` | muda | O job `ponta-a-ponta` dá lugar à chamada do `imagem.yml` e ao job `ensaio` |
| `.github/workflows/publicacao.yml` | novo | Na tag `vX.Y.Z`: `conferir`, a chamada do `imagem.yml` e `publicar` |
| `scripts/publicacao.py` | novo | Tags, rótulos, conferência da tag, envio e movimento das tags `pgNN` |
| `tests/test_publicacao.py` | novo | O script, com o `git` e o `skopeo` falsos |
| `tests/test_workflows.py` | muda | O gatilho, as permissões por job e a ordem dos passos dos workflows novos |
| `CLAUDE.md`, `docs/stack.md`, `CONTRIBUTING.md` | muda | A publicação, o `skopeo`, a `actions/attest` e o registro local do ensaio |

O pacote `copiafiel/`, os Dockerfiles e o `docker/instalar.sh` não mudam (RNF-04): os rótulos entram na construção, pela linha de comando do `buildx`.

## Modelo de dados

**Artefato do run, por major** (`imagem-pgNN`, guardado por 1 dia no CI e por 7 dias na publicação):

| Arquivo | Conteúdo |
| --- | --- |
| `copiafiel-pgNN.tar` | O arquivo OCI da imagem: `index.json` com um único manifesto, `linux/amd64` |
| `sbom-pgNN.spdx.json` | O SBOM do Trivy, em SPDX 2.3 |

**Tags, para a versão `X.Y.Z` e a major `NN`:** `X.Y.Z-pgNN`, que nunca muda de conteúdo, e `pgNN`, que acompanha a última publicação. No ensaio, a versão é a do `pyproject.toml` (a `1.0.1`, por exemplo, dá `1.0.1-pgNN`); na publicação, só `X.Y.Z` com três números passa pela conferência.

**Rótulos** (`org.opencontainers.image.*`, RF-07):

| Rótulo | Valor |
| --- | --- |
| `source` | `https://github.com/ryanvmorais/copiafiel`, o que liga o pacote ao repositório |
| `version` | A versão do `pyproject.toml` |
| `revision` | O SHA do commit construído |
| `licenses` | `Apache-2.0`, o `license` do `pyproject.toml` |
| `description` | O `description` do `pyproject.toml`, seguido da major (`PostgreSQL 17`) |

## Componentes

### `imagem.yml`

Um job por major, só com `contents: read`, nesta ordem:

1. Constrói com `docker buildx build --provenance=false --sbom=false --output type=oci,dest=copiafiel-pgNN.tar`, com os rótulos que o `publicacao.py rotulos` imprime.
2. Carrega o arquivo no Docker (`copiafiel:pgNN`) e confere que o digest da imagem carregada é o do manifesto do arquivo (`publicacao.py digest`), para que o teste rode sobre o que será enviado.
3. Roda o teste de ponta a ponta da spec 002, sem mudança.
4. Roda o Trivy duas vezes sobre o arquivo: a varredura de hoje (alta ou crítica com correção reprova, com o `.trivyignore.yaml`) e a geração do SBOM em `spdx-json`.
5. Guarda o artefato `imagem-pgNN`, com a retenção que quem chama informa.

A matriz continua com `fail-fast: false`: uma major que falha não esconde a falha das outras, e o job seguinte só roda com as quatro verdes (RF-04).

### `ci.yml`

Troca o job `ponta-a-ponta` por `imagem` (`uses: ./.github/workflows/imagem.yml`, retenção de 1 dia) e acrescenta o `ensaio`, que depende dele. O `ensaio` sobe o `registry:3`, fixado por digest, como serviço em `localhost:5000`, baixa os quatro artefatos e roda o `publicacao.py enviar` duas vezes contra o registro local (a segunda tem de seguir sem regravar nada) e depois o `mover`. O log mostra cada tag e digest que seria publicado em `ghcr.io/ryanvmorais/copiafiel`. O job só tem `contents: read`.

### `publicacao.yml`

Gatilho: `push` de tags `v*.*.*`, sem outro evento. Concorrência: um grupo só para o workflow, sem cancelar o run em andamento.

1. **`conferir`** (`contents: read`): roda o `publicacao.py conferir` com a ref da tag, que valida o formato `vX.Y.Z`, compara com as versões do `pyproject.toml` e do `copiafiel/__init__.py` e confere que o commit está na `main` (RF-01, RF-05).
2. **`imagem`**: o `imagem.yml`, com retenção de 7 dias, para que uma retomada ainda ache os artefatos.
3. **`publicar`** (`contents: read`, `packages: write`, `id-token: write`, `attestations: write`): baixa os artefatos; faz o login do `skopeo` no `ghcr.io` com o `GITHUB_TOKEN`; roda o `publicacao.py enviar`, que expõe o digest de cada major; atesta a proveniência e o SBOM de cada digest com a `actions/attest`, com `push-to-registry: true` (oito passos: dois por major); e roda o `publicacao.py mover`.

### `scripts/publicacao.py`

Linha de comando com subcomandos; cada um sai com 0 ou com 1 e uma mensagem que nomeia o problema. As chamadas ao `git` e ao `skopeo` passam por uma função de execução recebida como parâmetro, que os testes trocam por uma falsa.

| Subcomando | O que faz |
| --- | --- |
| `conferir --ref <ref>` | Recusa a ref que não é `refs/tags/vX.Y.Z`, a versão divergente do `pyproject.toml` ou do `__init__.py` (nomeando as duas) e o commit fora da `main` (`git merge-base --is-ancestor`); imprime a versão |
| `rotulos --revisao <sha> --major <NN>` | Imprime os rótulos, um `chave=valor` por linha |
| `digest --arquivo <tar>` | Lê o `index.json` do arquivo OCI (com o `tarfile`) e imprime o digest do manifesto; recusa um índice com mais de um manifesto (RNF-03) |
| `enviar --registro <nome> --artefatos <pasta> [--sem-tls]` | Para as quatro majors, primeiro lê o digest da tag `X.Y.Z-pgNN` no registro (`skopeo inspect`); com uma tag de digest diferente, falha antes de enviar qualquer uma. Depois envia as ausentes com `skopeo copy --preserve-digests oci-archive:… docker://…:X.Y.Z-pgNN`, confere o digest no registro e grava os quatro digests na saída do passo |
| `mover --registro <nome> [--sem-tls]` | Aponta cada `pgNN` para o digest de `X.Y.Z-pgNN` (`skopeo copy --preserve-digests` de registro para registro) e confere o resultado |

## Interfaces

**Verificação, para quem usa a imagem:**

```bash
gh attestation verify oci://ghcr.io/ryanvmorais/copiafiel:1.0.0-pg17 --repo ryanvmorais/copiafiel
gh attestation verify oci://ghcr.io/ryanvmorais/copiafiel:1.0.0-pg17 --repo ryanvmorais/copiafiel \
  --predicate-type https://spdx.dev/Document/v2.3
```

A primeira confere a proveniência (`https://slsa.dev/provenance/v1`, o padrão do comando); a segunda, o SBOM.

**Permissões por job:**

| Workflow | Job | Permissões |
| --- | --- | --- |
| `imagem.yml` | `imagem (pgNN)` | `contents: read` |
| `ci.yml` | `ensaio` | `contents: read` |
| `publicacao.yml` | `conferir` | `contents: read` |
| `publicacao.yml` | `publicar` | `contents: read`, `packages: write`, `id-token: write`, `attestations: write` |

O topo de cada workflow declara `contents: read`, e nenhum usa segredo cadastrado (RNF-01).

## ADRs

### ADR-1 — Um workflow reutilizável para o CI e para a publicação

**Decisão.** A construção, o teste de ponta a ponta, a varredura e o SBOM de cada major moram no `imagem.yml`, chamado pelo `ci.yml` e pelo `publicacao.yml`.
**Alternativas.** (a) um `publicacao.yml` com a própria matriz, rodando em pull request só quando os arquivos da imagem mudam; (b) manter o job do `ci.yml` e repetir a construção na publicação.
**Porquê.** O caminho que a publicação usa é o mesmo que roda em todo pull request, e não há duas matrizes que possam divergir.
**Trade-off.** Todo run do CI sobe quatro artefatos de algumas centenas de MB, o que custa de um a dois minutos; os nomes dos checks do ponta a ponta mudam (nenhum deles é obrigatório).

### ADR-2 — A imagem é um arquivo OCI construído uma vez

**Decisão.** O `buildx` grava a imagem num arquivo OCI, com a proveniência e o SBOM próprios dele desligados; o teste, a varredura e o envio leem esse arquivo, e o digest da imagem carregada para o teste é conferido contra o dele.
**Alternativas.** (a) `docker build` e `docker push`, com um novo build na publicação; (b) enviar uma tag temporária ao registro e promovê-la depois do teste.
**Porquê.** O digest enviado é, por construção, o do arquivo testado (RF-03). As atestações do `buildx` transformariam o manifesto num índice com uma entrada `unknown/unknown`, o que contraria o RNF-03, e a proveniência vem da `actions/attest`.
**Trade-off.** Um passo a mais por major, para carregar o arquivo e conferir o digest.

### ADR-3 — O envio é do `skopeo`, com o digest preservado

**Decisão.** O `skopeo copy --preserve-digests` envia o arquivo OCI ao registro e move as tags `pgNN`.
**Alternativas.** (a) `crane push`; (b) `oras cp`; (c) `docker load` seguido de `docker push`.
**Porquê.** O `skopeo` vem instalado no runner `ubuntu-26.04`, e o `--preserve-digests` falha em vez de enviar um digest diferente; o `crane` e o `oras` teriam de ser baixados e fixados por hash, e o `docker push` reconstrói o manifesto a partir do armazenamento local.
**Trade-off.** A versão do `skopeo` é a da imagem do runner e muda com ela; o ensaio, que roda em todo pull request, pega uma mudança de comportamento.

### ADR-4 — Atestação da `actions/attest`, sem assinatura separada

**Decisão.** A proveniência e o SBOM são atestados pela `actions/attest`, com `subject-name`, `subject-digest` e `push-to-registry: true`.
**Alternativas.** (a) `cosign sign` com chave ou sem chave; (b) a `attest-build-provenance` e a `attest-sbom`, que hoje são invólucros da `actions/attest` e, a segunda, está sendo descontinuada.
**Porquê.** A atestação já é assinada pelo Sigstore com a identidade do workflow, é gratuita em repositório público e é verificada com o `gh attestation verify`.
**Trade-off.** Quem verifica sem o `gh` precisa de uma ferramenta que leia atestações do Sigstore.

### ADR-5 — O SBOM é do Trivy

**Decisão.** O SBOM em SPDX é gerado pelo Trivy, sobre o mesmo arquivo OCI que ele varre.
**Alternativas.** (a) o Syft, pela `anchore/sbom-action`; (b) o SBOM do próprio `buildx`.
**Porquê.** O Trivy já está no pipeline e lê os binários Go (é ele que aponta as vulnerabilidades do `age`); a `anchore/sbom-action` seria uma Action a mais, e o SBOM do `buildx` iria para o índice da imagem (ADR-2).
**Trade-off.** O SBOM tem o formato e a profundidade do Trivy.

### ADR-6 — A lógica da publicação mora num script Python testável

**Decisão.** O `scripts/publicacao.py`, só com a biblioteca padrão, calcula as tags e os rótulos, confere a tag e decide o que enviar; as chamadas ao `git` e ao `skopeo` passam por uma função injetada.
**Alternativas.** (a) a `docker/metadata-action` e a `docker/build-push-action`; (b) shell dentro do YAML.
**Porquê.** A suíte unitária confere cada decisão sem rede (RF-09), e o mesmo código roda no ensaio e na publicação; é o padrão do `scripts/auditoria_severidade.py`.
**Trade-off.** Um script a manter no lugar de Actions conhecidas.

### ADR-7 — A mesma tag com o mesmo digest é retomada, não regravação

**Decisão.** No `enviar`, uma tag `X.Y.Z-pgNN` já presente com o digest do arquivo é deixada como está, e o run segue; com outro digest, o run falha antes de enviar qualquer major.
**Alternativas.** (a) falhar sempre que a tag existe; (b) sobrescrever.
**Porquê.** O "Re-run failed jobs" reaproveita os artefatos do run, e uma queda depois do envio de parte das majors se resolve sem uma versão nova; o conteúdo de uma tag publicada continua sem mudar (RF-05).
**Trade-off.** Rodar de novo uma publicação completa termina verde, sem mudar nada, em vez de falhar.

### ADR-8 — Um job de publicação: enviar, atestar, mover

**Decisão.** O `publicar` confere as quatro tags, envia as quatro `X.Y.Z-pgNN`, atesta os quatro digests e só então move as quatro `pgNN`, num único job.
**Alternativas.** (a) um job por major; (b) jobs separados para enviar, atestar e mover.
**Porquê.** Uma `pgNN` nunca aponta para uma imagem sem atestação, e uma falha em qualquer passo deixa as `pgNN` onde estavam (RF-04); um job só concentra as permissões de escrita num lugar (RNF-01).
**Trade-off.** Oito passos de atestação repetidos no YAML, que o `test_workflows.py` confere.

### ADR-9 — O ensaio publica num registro local

**Decisão.** O job `ensaio` roda o `enviar` duas vezes e o `mover` contra um `registry:3` em `localhost:5000`, fixado por digest e atualizado à mão, como o versitygw.
**Alternativas.** (a) só imprimir as tags e os rótulos; (b) gravar num diretório OCI local, sem registro.
**Porquê.** O envio real, o digest preservado, a retomada (ADR-7) e o movimento das tags rodam em todo pull request, e um erro no script aparece antes do primeiro lançamento.
**Trade-off.** O login no GHCR e a atestação só rodam na publicação de verdade; mais uma imagem fixada fora do Dependabot.

### ADR-10 — As tags `v*` são protegidas por um ruleset

**Decisão.** Um ruleset do repositório impede criar, mover e apagar as tags `v*`, com liberação só para quem mantém o projeto.
**Alternativas.** (a) um ambiente do GitHub com aprovação manual antes do `publicar`; (b) nenhuma proteção além do acesso de escrita.
**Porquê.** Quem cria uma tag `v*` publica, e mover uma tag já publicada mudaria a origem atestada de uma versão; a aprovação manual contrariaria o objetivo de publicar sem passo entre a tag e o registro.
**Trade-off.** A proteção é configuração do repositório, fora do código; o `conferir` ainda recusa o commit fora da `main`.

### ADR-11 — Os testes dos workflows leem o YAML como texto

**Decisão.** O `test_workflows.py` confere o gatilho, as permissões de cada job e a ordem dos passos lendo os arquivos como texto, pelo recuo.
**Alternativas.** (a) o PyYAML no grupo dev.
**Porquê.** É o padrão do arquivo hoje, sem dependência nova.
**Trade-off.** Uma mudança de formatação do YAML pode exigir ajuste no teste, sem mudança de comportamento.

## Impacto no código existente

- `ci.yml`: o job `ponta-a-ponta` vira a chamada do `imagem.yml`, e os checks passam a se chamar `imagem / Ponta a ponta (pgNN)`; os obrigatórios da `main` continuam os de qualidade. O job `ensaio` é novo.
- `test_workflows.py`: o conjunto dos workflows que rodam em pull request e na `main` continua com o `ci.yml` e o `codeql.yml`; o `publicacao.yml` só roda em tag e ganha os próprios testes.
- `CLAUDE.md`: a arquitetura e os comandos ganham a publicação e o ensaio, e o "Não regredir" ganha a tag de versão que nunca muda e a escrita só no `publicar`.
- `docs/stack.md`: o `skopeo`, a `actions/attest` e o `registry:3`.
- `CONTRIBUTING.md`: um pull request que toca os workflows de imagem passa pelo ensaio.
- O README não muda (decisão resolvida 10 dos requisitos).

## Riscos

| Risco | Mitigação |
| --- | --- |
| O login no GHCR ou a atestação falham na primeira publicação, que é o primeiro run real deles | A ordem do ADR-8 deixa as `pgNN` paradas, e o "Re-run failed jobs" retoma pelo ADR-7, dentro dos 7 dias do artefato |
| O digest da imagem carregada no Docker não é comparável ao do manifesto do arquivo, conforme o armazenamento de imagens do Docker | O passo 2 do `imagem.yml` falha em vez de seguir; a comparação usa o campo que o Docker 29 do runner expõe, conferida na implementação |
| A tag `pgNN` recua, se uma versão menor for publicada depois de uma maior | As versões saem da `main` em ordem, e o ruleset do ADR-10 restringe quem cria as tags |
| A imagem do runner troca a versão do `skopeo` ou do Docker | O ensaio roda em todo pull request e na `main` |
| Os artefatos de algumas centenas de MB deixam o CI mais lento | Retenção de 1 dia no CI; a medida antes e depois vai para as notas de implementação |

## Estratégia de testes

**Pontos de encaixe:**

| Ponto | O que pega | O que deixa passar |
| --- | --- | --- |
| `scripts/publicacao.py` pela função `main(argv)`, com a execução falsa do `git` e do `skopeo` | a ref fora do formato, a versão divergente, o commit fora da `main`, as tags e os rótulos calculados, o índice com mais de um manifesto, a tag existente com digest diferente (nada enviado) e com digest igual (nada regravado), a ordem enviar e conferir, o `mover` | a saída real do `skopeo` e do `git` |
| Os workflows, lidos como texto | o gatilho só por tag `v*.*.*`, as permissões de escrita só no `publicar`, o `ensaio` sem escrita, os oito passos de atestação antes do `mover`, o `buildx` sem as atestações próprias, o `--preserve-digests` | a semântica do Actions em execução |
| O job `ensaio`, no CI | o envio real com o digest preservado, a retomada, o movimento das tags, os rótulos no registro | o login no GHCR, a atestação e as permissões reais |
| O zizmor, no job `workflows` do CI | permissão excessiva, injeção de expressão, credencial persistida | |

**Unitários** (`pytest`, sem rede e sem espera): a execução falsa recebe, por teste, a resposta de cada chamada (o digest que o `skopeo inspect` devolve, a tag ausente, o código do `git merge-base`) e registra as chamadas. Os arquivos OCI dos testes são montados com o `tarfile`, com um ou dois manifestos.

**Testes negativos com controle positivo:**

- **A tag existente com o mesmo digest não é regravada.** O controle: no mesmo teste, a tag ausente de outra major recebe o `copy`, e a execução falsa confere que o `inspect` da tag existente aconteceu.
- **Com um digest divergente, nada é enviado.** O controle: o `inspect` das quatro tags aconteceu, e o mesmo cenário sem a divergência envia as quatro.
- **O `ensaio` e o `conferir` não têm escrita.** O controle: o teste acha as três permissões de escrita no `publicar` do mesmo arquivo lido.

**Visto falhando:** cada guarda é sabotada uma vez (a regex da tag aceitando `v1.0`, a comparação de versão sempre verdadeira, o `--preserve-digests` retirado, a comparação de digest invertida, o `mover` antes das atestações, `packages: write` no `ensaio`), e o pull request registra a sabotagem.

## Desvios

1. **A função de execução entra com o primeiro processo (ADR-6).** Os subcomandos da Etapa 0, `rotulos` e `digest`, não rodam processo: a função de execução injetada entra no `scripts/publicacao.py` com o `enviar`, o primeiro que chama o `skopeo`.
2. **O Trivy lê o arquivo OCI aberto numa pasta (ADR-2, ADR-5).** O Trivy lê um layout OCI só como pasta; o `.tar` gravado pelo `buildx` não traz o `manifest.json` do formato do `docker save`, e o Trivy o recusa. O `imagem.yml` abre o mesmo `.tar` na pasta `oci-pgNN`, e as duas chamadas do Trivy leem essa pasta.
3. **O `digest` recusa também o manifesto que não é de imagem e a plataforma que não é `linux/amd64` (RNF-03).** Com a proveniência ligada, o `buildx` grava um único descritor no `index.json`, que aponta um índice aninhado com a imagem e a atestação, e não dois manifestos lado a lado. O `digest` só aceita um descritor de manifesto de imagem e, quando a plataforma vem declarada, só `linux/amd64`.
4. **O `ci.yml` chama o `imagem.yml` por `$/` (ADR-1).** A chamada usa a sintaxe de mesmo repositório, `uses: $/.github/workflows/imagem.yml`, no lugar do `./`: ela lê o workflow do commit em execução, e não do disco do runner, e é a forma que o zizmor aceita sem achado.
5. **O `--preserve-digests` é conferido no script, e os workflows não copiam imagem fora dele (ADR-3, RF-09).** Nenhum workflow chama o `skopeo copy`: toda cópia passa pelo `scripts/publicacao.py`, e o `skopeo` falso do `test_publicacao.py` recusa uma cópia sem a opção. O `test_workflows.py` confere que nenhum workflow chama `skopeo copy`, `docker push`, `crane` ou `oras` direto.
6. **As majors do `enviar` e do `mover` vêm das pastas `docker/pgNN`, e os digests saem por `--saida` (ADR-6).** As majors são as pastas com `Dockerfile`, a mesma fonte que o `test_docker.py` confere, sem uma lista a mais no script. O `enviar` acrescenta `pgNN=<digest>` ao arquivo do `--saida` (o `GITHUB_OUTPUT` no workflow), o que os testes conferem sem variável de ambiente. Um arquivo OCI que falta na pasta dos artefatos faz o passo falhar antes da primeira leitura do registro. Os dois subcomandos recusam, antes de chamar o `skopeo`, um nome de registro com tag ou digest e uma versão que não cabe numa tag, porque os dois viram argumento dele.
7. **O ensaio confere a retomada e mostra a versão do `skopeo` (ADR-7, ADR-9, ADR-3).** O passo da segunda chamada do `enviar` falha se o script disser que enviou alguma tag, o que seria uma tag regravada; sem isso, só o código 0 seria conferido. Um passo imprime a versão do `skopeo` do runner, a mitigação do trade-off do ADR-3, e o último imprime o digest e os rótulos de cada `pgNN` como o registro local os mostra.
8. **As atestações não criam o storage record (ADR-4, RNF-01).** A `actions/attest` v4 cria, junto com a proveniência enviada ao registro, um registro de armazenamento do artefato, que pede a permissão `artifact-metadata: write` e só existe em repositório de organização. Cada um dos oito passos passa `create-storage-record: false`: o `publicar` fica com as quatro permissões do design, e a Action não consulta o dono do repositório a cada passo.
9. **O `conferir` é mais estrito que o formato `vX.Y.Z` e lê a versão do pacote sem importá-lo (RF-01, RF-05, ADR-6).** A ref recusa também o número com zero à esquerda (`v01.0.0`), a tag sem o `v` e a de quatro números. O `__version__` sai do `copiafiel/__init__.py` pela árvore sintática do `ast`, sem executar o pacote. A ordem é ref, versões e só então o `git`: uma recusa de formato ou de versão não roda processo nenhum.
10. **O `publicar` sai do GHCR no fim, mesmo quando falha (RNF-01).** O login do `skopeo` grava a credencial no arquivo do Docker do runner (`~/.docker/config.json`, com `--authfile`), o único que o `actions/attest` lê para gravar a atestação no registro, e um passo confere a credencial ali antes do primeiro envio; um último passo, com `if: always()`, roda `skopeo logout --all` no mesmo arquivo. Na `1.0.0`, o login no arquivo padrão do `skopeo` levou as imagens ao registro e deixou as atestações de fora. O `test_workflows.py` confere a ausência de segredo cadastrado em todos os workflows, não só no de publicação, e a escrita no registro, no Sigstore e nas atestações só no `publicar`; o `security-events: write` do CodeQL fica fora dessa conferência.

## Notas de implementação

- **Etapa 0:** no runner `ubuntu-26.04`, o Docker usa o armazenamento de imagens do containerd: o `buildx` grava o arquivo OCI com o driver padrão, e o `Id` da imagem que o `docker load` carrega é o digest do manifesto do arquivo, o que o passo de conferência compara. A duração do CI de um pull request foi de cerca de 80 s (jobs de ponta a ponta de 61 a 79 s) para 101 s (jobs de imagem de 79 a 98 s), com os quatro artefatos de 225 a 228 MB guardados por 1 dia. O artefato da pg17 baixado do run tem o digest do log, a plataforma `linux/amd64`, os cinco rótulos e um SBOM SPDX 2.3 de 413 pacotes, com o `postgresql-17`, o `age`, o `rclone` e o `python3`. A suíte foi de 228 para 253 testes; 11 sabotagens, todas vermelhas, e os 25 testes novos ou mudados vistos falhando.
- **Etapa 1:** antes do script, o `skopeo` 1.25.1 rodou contra um `registry:3.1.3` local: a tag ausente, num repositório novo ou num que já existe, sai com o código 2 (`manifest unknown`), e o erro de rede sai com 1, o que o `enviar` usa para separar a tag ausente da falha; o `copy --preserve-digests` de um arquivo OCI gravou no registro o digest que o `publicacao.py digest` lê do arquivo, e o movimento de registro para registro por `@<digest>` apontou a tag nova para o mesmo digest. O `registry` fixado é o 3.1.3: o 3.1.4 ainda estava dentro dos 7 dias de espera. A suíte foi de 253 para 276 testes; 23 sabotagens, todas vermelhas (16 no script, 7 no `ci.yml`). No CI, o runner `ubuntu-26.04` traz o `skopeo` 1.21.0-dev, mais antigo que o da execução local, com o mesmo comportamento: o primeiro `enviar` mandou as quatro `1.0.0.dev0-pgNN`, a retomada manteve as quatro sem enviar nenhuma, e o `mover` apontou as `pgNN` para os mesmos digests; o digest da pg17 no registro é o do arquivo que o job de imagem testou, e os rótulos aparecem no registro. O `ensaio` leva 37 s, e o CI de um pull request foi de 101 s para 134 s.
- **Etapa 2:** o primeiro envio ao GHCR lê uma tag num pacote que ainda não existe. Sem login, o GHCR recusa o pedido de token com 403, e o `skopeo inspect` sai com o código 1; com o login pelo `GITHUB_TOKEN` com `packages: write`, como no `publicar`, a mesma leitura sai com o código 2 (`manifest unknown`), o da tag ausente, o que o `enviar` já trata. A medida foi feita por um workflow temporário, num pull request fechado sem merge, só com leitura, no runner `ubuntu-26.04` com o `skopeo` 1.21.0-dev. A `actions/attest` fixada é a v4.2.2. A suíte foi de 276 para 299 testes; 26 sabotagens, todas vermelhas (10 no `conferir`, 16 nos workflows).
