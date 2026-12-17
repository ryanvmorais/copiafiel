# Changelog

As mudanças relevantes do Cópia Fiel ficam registradas aqui. O formato segue o [Keep a Changelog](https://keepachangelog.com/en/2.0.0/), e as versões seguem o [Versionamento Semântico](https://semver.org/lang/pt-BR/); o que conta como quebra de compatibilidade está em [docs/estabilidade.md](docs/estabilidade.md).

Os marcos `v0.N` são as etapas em que o projeto foi construído, cada uma desenhada como uma spec em [`specs/`](specs/). Nenhum deles é lançado sozinho: `v0.1`, `v0.2` e `v0.3` saíram na `1.0.0`, o primeiro lançamento.

## [Unreleased]

### Adicionado

- **Template do Railway.** O botão "Deploy on Railway" do início rápido implanta o template "Cópia Fiel" do marketplace no projeto do banco: um serviço com a imagem `pg18`, a agenda diária às 3h UTC e a atualização automática da imagem, e um formulário com as variáveis da tabela do README. O início rápido passa a ter três caminhos: o template, um fork construído no Railway e outro agendador.

### Alterado

- Quando o servidor é de outra major, o log nomeia a imagem certa com o registro, como `ghcr.io/ryanvmorais/copiafiel:pg16`, pronta para o `docker pull`.
- A primeira linha do log traz a versão do programa, como `[versão] copiafiel X.Y.Z`, também na execução que falha por configuração inválida.

## [1.0.1] - 2026-12-16

Substitui a `1.0.0`, cuja publicação parou nas atestações. O backup, as variáveis, os códigos de saída e o nome do objeto são os mesmos da `1.0.0`; quem fixou uma `1.0.0-pgNN` troca pela `1.0.1-pgNN`.

### Corrigido

- **A publicação grava as atestações no GHCR.** Na `1.0.0`, as quatro imagens chegaram ao registro, mas as atestações não: só a proveniência da `1.0.0-pg16` foi gravada, e apenas na API de atestações do GitHub; nenhuma imagem teve o SBOM atestado, e as tags `pgNN` não foram criadas. A publicação agora confere a credencial das atestações antes de enviar qualquer imagem.

## [1.0.0] - 2026-12-16

O primeiro lançamento, com as imagens das majors 16 a 19 do PostgreSQL no GHCR.

A publicação parou na primeira atestação: as tags `1.0.0-pgNN` chegaram ao registro sem as atestações no GHCR e sem o SBOM atestado, e as `pgNN` não foram criadas. A `1.0.1` a substitui.

### Adicionado

- **Backup cifrado, com a restauração provada a cada execução.** O `copiafiel backup` confere a major do servidor, faz o dump com o `pg_dump`, restaura esse dump num Postgres temporário dentro do próprio contêiner, compara as linhas de cada tabela com as da origem, contadas no mesmo snapshot do dump, cifra com a chave pública do age e envia o arquivo a um armazenamento compatível com S3, como o Cloudflare R2, o Backblaze B2 e o AWS S3.
- **Uma imagem por major do PostgreSQL, da 16 à 19.** Cada versão publica no GHCR a tag `X.Y.Z-pgNN`, que nunca muda de conteúdo, e move a `pgNN` para ela, com a atestação de proveniência e o SBOM de cada imagem. A imagem enviada é a mesma que passou pelo teste de ponta a ponta e pelo Trivy, com o digest preservado.
- **Só o código 0 é backup bom.** O 1 diz que a execução falhou sem enviar o arquivo, ou que foi interrompida durante o envio, quando o log avisa que ele pode ter chegado ao bucket; o 2 que a linha de comando foi usada de forma errada, inclusive sem subcomando, e o 3 que o arquivo cifrado chegou ao bucket, mas a prova de restauração falhou.
- O programa só grava objetos novos, com nome único, e nunca lê, lista nem apaga o bucket: funciona com a credencial mínima de cada provedor, só de gravação onde ele oferece esse nível, e com a trava do bucket.
- A senha do banco e as chaves do armazenamento são mascaradas em todo o log, inclusive no erro das ferramentas e num erro inesperado do programa. Uma chave privada do age colada em `AGE_RECIPIENTS` é recusada sem aparecer no log.
- A prova de restauração roda o conteúdo do dump com um papel sem superusuário. Antes dela, o superusuário do Postgres temporário cria as extensões que a origem tem no schema `public`, com os scripts da imagem.
- O dump em claro não é gravado em disco: ele passa por pipe ao age e à restauração. O diretório da execução, com o banco restaurado na prova, é apagado no fim, mesmo na falha ou na interrupção pelo agendador.
- O README traz a recuperação de um backup, num bloco que o teste de ponta a ponta executa.
- O contrato de versões, em [docs/estabilidade.md](docs/estabilidade.md).

[Unreleased]: https://github.com/ryanvmorais/copiafiel/compare/v1.0.1...HEAD
[1.0.1]: https://github.com/ryanvmorais/copiafiel/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/ryanvmorais/copiafiel/tree/v1.0.0
