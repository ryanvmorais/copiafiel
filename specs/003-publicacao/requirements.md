---
feature: Publicação das imagens no GHCR com proveniência e SBOM atestados
status: em andamento
date: 2026-12-15
related:
  - 001-fundacao/requirements.md
  - 002-backup/requirements.md
origin: concepção
---

# 003 — Publicação das imagens no GHCR

## Contexto e problema

A spec 002 entregou o backup e uma imagem por major do PostgreSQL (16 a 19). O CI constrói cada imagem, roda o teste de ponta a ponta e passa o Trivy nela, e a descarta no fim do job. Quem usa o Cópia Fiel precisa construir a imagem da própria major a partir do repositório: no Railway, isso significa manter um fork e apontar o `RAILWAY_DOCKERFILE_PATH` para o Dockerfile da major.

Uma imagem pronta num registro tira esse passo, e é também a origem natural de um template do Railway. Uma imagem de backup, porém, recebe a URL do banco e as chaves do armazenamento: quem a usa precisa de um jeito de conferir que ela saiu deste repositório, deste workflow e de um commit conhecido, e que é a mesma imagem que passou pelos testes.

Esta spec entrega o caminho de publicação, o marco `v0.3`: um workflow que, a partir de uma tag de versão, constrói as quatro imagens, testa cada uma, publica no GitHub Container Registry (`ghcr.io/ryanvmorais/copiafiel`) a imagem que foi testada e anexa a atestação de proveniência e o SBOM. Até a primeira versão, a `1.0.0`, nenhuma tag de versão existe e nada é publicado: o caminho é exercitado em pull request, sem envio ao registro. A spec é acompanhada pela issue [#9](https://github.com/ryanvmorais/copiafiel/issues/9).

## Objetivos

- Uma tag `vX.Y.Z` publica as quatro imagens da versão, uma por major, sem passo manual entre a tag e o registro.
- A imagem publicada é, byte a byte, a que passou pelo teste de ponta a ponta e pelo Trivy no mesmo workflow.
- Quem usa a imagem verifica, com o `gh attestation verify`, de que repositório, workflow e commit ela veio, e consulta o SBOM atestado dela.
- Uma tag de versão publicada nunca muda de conteúdo.
- Um erro no caminho de publicação aparece no pull request que o causou, e não no dia do lançamento.

## Não-objetivos

- Um template do Railway.
- Criar a GitHub Release ou as notas da versão: o workflow publica as imagens e as atestações, e nada mais.
- Publicar em outro registro, como o Docker Hub.
- Imagem para outra arquitetura além de `linux/amd64`.
- Tags intermediárias (`1.0-pg17`, `1-pg17`) e a tag `latest`: a tag `latest` não existe, porque cada imagem só faz backup de um servidor da própria major (spec 002, RF-03).
- Mudar o README: enquanto nenhuma versão for publicada, ele continua descrevendo a construção da imagem a partir do repositório.

## Personas

- **Quem instala o backup:** como responsável pelo banco de um projeto, quero usar a imagem da minha major direto do registro e conferir de onde ela veio, para não manter um fork nem confiar numa imagem às cegas.
- **Quem mantém o projeto:** como mantenedor, quero lançar uma versão empurrando uma tag, sabendo que o que chega ao registro é o que foi testado, para que lançar não dependa de passos manuais nem de cuidado na hora.

## Requisitos funcionais

### Gatilho e tags

### RF-01 — Publicar as quatro imagens a partir de uma tag de versão

- **Given** um commit da `main` com a versão `X.Y.Z` no `pyproject.toml` e no `copiafiel/__init__.py`
  **When** a tag `vX.Y.Z` desse commit chega ao GitHub
  **Then** o workflow de publicação constrói, testa e publica as imagens das majors 16, 17, 18 e 19 em `ghcr.io/ryanvmorais/copiafiel`.
- **Given** um push numa branch, um pull request ou uma tag fora do formato `vX.Y.Z` (como `v1.0`, `v1.0.0-rc.1` ou `teste`)
  **When** o evento chega ao GitHub
  **Then** nada é enviado ao registro.
- **Given** uma tag `vX.Y.Z` num commit que não está na `main`
  **When** o workflow de publicação roda
  **Then** ele falha antes de construir, dizendo que só um commit da `main` é publicado, e nada é enviado.

### RF-02 — Duas tags por major

- **Given** a publicação da versão `X.Y.Z`
  **When** a imagem de uma major `NN` chega ao registro
  **Then** ela recebe a tag `X.Y.Z-pgNN`, que nunca muda de conteúdo, e a tag `pgNN`, que passa a apontar para ela.
- **Given** a publicação de qualquer versão
  **When** ela termina
  **Then** o registro não tem tag `latest`, nem tags intermediárias como `X.Y-pgNN`.

### Garantias da publicação

### RF-03 — Publicar a imagem que foi testada

- **Given** a imagem de uma major construída pelo workflow de publicação
  **When** o teste de ponta a ponta e o Trivy passam nessa imagem
  **Then** o digest enviado ao registro é o da imagem testada, sem uma segunda construção entre o teste e o envio.
- **Given** a imagem de uma major em que o teste de ponta a ponta ou o Trivy falha
  **When** o workflow de publicação roda
  **Then** essa imagem não é enviada.

### RF-04 — Tudo ou nada entre as majors

- **Given** a publicação de uma versão em que uma das quatro majors falha na construção, no teste de ponta a ponta ou no Trivy
  **When** o workflow de publicação roda
  **Then** nenhuma imagem dessa versão é enviada, e nenhuma tag `pgNN` se move.

### RF-05 — Recusar a versão divergente e a tag já publicada

- **Given** a tag `vX.Y.Z` num commit em que o `pyproject.toml` ou o `copiafiel/__init__.py` têm outra versão
  **When** o workflow de publicação roda
  **Then** ele falha antes de construir, nomeando as duas versões, e nada é enviado.
- **Given** a tag `X.Y.Z-pgNN` de qualquer major já presente no registro com um digest diferente do da imagem testada
  **When** o workflow de publicação da versão `X.Y.Z` roda
  **Then** ele falha antes de enviar, dizendo que a versão já foi publicada com outro conteúdo, e o conteúdo da tag existente não muda.
- **Given** a tag `X.Y.Z-pgNN` já presente no registro com o mesmo digest da imagem testada, como na retomada de uma publicação interrompida
  **When** o workflow de publicação da versão `X.Y.Z` roda
  **Then** ele segue sem regravar essa tag e completa o que faltou.

### Proveniência e metadados

### RF-06 — Atestar a proveniência e o SBOM

- **Given** uma imagem publicada, como `ghcr.io/ryanvmorais/copiafiel:1.0.0-pg17`
  **When** quem a usa roda `gh attestation verify` sobre ela, informando o repositório `ryanvmorais/copiafiel`
  **Then** a verificação passa, e a atestação de proveniência nomeia o workflow de publicação, a tag e o commit de origem.
- **Given** a mesma imagem
  **When** quem a usa pede a atestação do SBOM
  **Then** ela lista os pacotes da imagem, inclusive o PostgreSQL da major, o `age`, o `rclone` e o `python3`.
- **Given** uma imagem construída a partir de outro repositório ou de outro workflow, com o mesmo nome e a mesma tag
  **When** quem a usa roda a mesma verificação
  **Then** a verificação falha.

### RF-07 — Ligar a imagem ao repositório

- **Given** uma imagem publicada
  **When** alguém lê os rótulos dela ou abre a página do pacote no GitHub
  **Then** a imagem traz o repositório de origem, a versão, o commit, a licença e uma descrição de uma linha, nos rótulos padrão `org.opencontainers.image.*`, e o pacote aparece ligado ao repositório.

### Ensaio em pull request

### RF-08 — Ensaiar a publicação sem enviar

- **Given** um pull request que muda o workflow de publicação ou o que entra na imagem (os Dockerfiles, o `docker/instalar.sh` ou o pacote `copiafiel/`)
  **When** o CI roda
  **Then** o caminho de publicação roda inteiro para as quatro majors, com as mesmas tags e rótulos que a versão do `pyproject.toml` produziria, sem login no registro e sem envio, e o log mostra o que seria publicado.
- **Given** o ensaio de um pull request
  **When** ele roda
  **Then** nenhum job tem permissão de escrita no registro nem de emitir atestação.

### Testes

### RF-09 — Suíte de testes sem rede

- **Given** a suíte unitária
  **When** ela roda
  **Then** confere, sem rede: as tags calculadas a partir de uma versão; a recusa de uma tag fora do formato e de uma versão divergente (RF-01 e RF-05); que o workflow de publicação só envia a partir de uma tag `vX.Y.Z`; e que as permissões de escrita no registro e de atestação existem só no job que envia (RNF-01).

## Requisitos não funcionais

### RNF-01 — Permissões mínimas, só com o token do workflow

O workflow de publicação usa só o `GITHUB_TOKEN`, sem segredo cadastrado. As permissões `packages: write`, `id-token: write` e `attestations: write` ficam só no job que envia e atesta; os outros jobs só leem o conteúdo do repositório. Critério: o teste do RF-09 confere as permissões de cada job, e o zizmor passa no workflow sem exceção nova.

### RNF-02 — Actions fixadas por SHA

Toda Action do workflow de publicação é fixada por SHA completo, com a versão no comentário, como o resto do repositório exige. Critério: a configuração do Actions do repositório recusa um `uses:` por tag, e o job `workflows` do CI passa.

### RNF-03 — Só `linux/amd64`

As imagens são publicadas só para `linux/amd64`, a arquitetura em que o Railway roda os serviços. Critério: o manifesto de cada tag publicada lista uma única plataforma, `linux/amd64`.

### RNF-04 — O pacote não muda

A publicação não acrescenta dependência de runtime ao pacote nem muda o comportamento do `copiafiel backup`. Critério: a seção `[project] dependencies` do `pyproject.toml` continua vazia, e a suíte unitária da spec 002 passa sem alteração.

## Perguntas em aberto

Nenhuma.

## Decisões resolvidas

Decisões de projeto de 2026-12-15, na revisão dos requisitos:

1. **Só uma tag `vX.Y.Z` publica:** sem disparo manual, para que toda imagem publicada corresponda a uma tag do git e nenhuma saia de uma branch qualquer.
2. **Duas tags por major, `X.Y.Z-pgNN` e `pgNN`:** quem quer estabilidade fixa a versão, e quem quer as correções acompanha a major; tags intermediárias só fariam sentido com um histórico de versões.
3. **A imagem publicada é a testada:** reconstruir na hora do envio poderia publicar algo diferente do que passou pelos testes; é a restauração provada da spec 002 aplicada à própria imagem.
4. **Tudo ou nada:** uma versão sem uma das majors confunde quem procura a imagem do próprio banco.
5. **Atestação do GitHub, sem assinatura separada:** a atestação já usa o Sigstore e é verificada com o `gh`, que quem usa o GitHub já tem; o mecanismo fica no design.
6. **Versão conferida e tag de versão imutável:** uma tag que nunca muda só é confiável se o workflow se recusar a regravá-la. A mesma tag com o mesmo digest não é regravação: é a retomada de uma publicação interrompida, que de outro modo só se resolveria com uma versão nova.
7. **Só `linux/amd64`:** o Railway roda em amd64, e uma segunda arquitetura dobraria o tempo do CI sem um caso de uso.
8. **Ensaio em pull request:** o caminho de publicação só rodaria de verdade no primeiro lançamento; o ensaio faz um erro nele aparecer no pull request que o causou.
9. **O workflow não cria a Release:** a publicação das imagens é automática, e o texto da versão é escrito à parte.
10. **O README muda com a primeira versão publicada:** antes disso, ele descreveria uma imagem que ainda não existe.
