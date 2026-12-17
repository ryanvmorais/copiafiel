# <img align="absmiddle" alt="Logotipo do Cópia Fiel: um molde e a peça que encaixa nele" src="docs/images/copiafiel-postgres-backup-title-logo.svg" width="40"> Cópia Fiel

**Português (Brasil)** · [English](README.en.md)

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
[![CI](https://img.shields.io/github/actions/workflow/status/ryanvmorais/copiafiel/ci.yml?label=CI&logo=githubactions&logoColor=white)](https://github.com/ryanvmorais/copiafiel/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ryanvmorais/copiafiel?logo=github&logoColor=white)](https://github.com/ryanvmorais/copiafiel/releases)
[![Image](https://img.shields.io/badge/ghcr.io-copiafiel-2496ED?logo=docker&logoColor=white)](https://github.com/ryanvmorais/copiafiel/pkgs/container/copiafiel)
![license](https://img.shields.io/badge/license-Apache%202.0-blue?logo=apache&logoColor=white)

**O Cópia Fiel faz o backup do Postgres do Railway para o Cloudflare R2, ou para outro armazenamento compatível com S3: cifrado com age e com a restauração provada a cada execução.**

**Instalação:** no Railway, o botão **Deploy on Railway** do [início rápido](#início-rápido) implanta o backup no projeto do banco; em outro agendador, `docker pull ghcr.io/ryanvmorais/copiafiel:pg17`, com a major do seu banco no lugar do 17.

![Cópia Fiel: um terminal roda a imagem pg17 com docker run, o log mostra a prova com 3 tabelas e 1.540 linhas iguais à origem, e a recuperação com rclone, age e pg_restore termina com a contagem 1540 na cópia restaurada](docs/images/copiafiel-postgres-backup-restore-terminal-demo.svg)

_Execução real da imagem pg17 contra o banco do teste de ponta a ponta (3 tabelas, 1.540 linhas): o backup, uma linha por etapa, e depois a [recuperação](#recuperar-um-backup) deste README, com a soma das contagens na cópia restaurada._

O backup que o provedor do banco faz fica na mesma conta do banco, e quase ninguém confere se ele volta. Um dump pode sair truncado, depender de uma extensão que o servidor novo não tem ou parar no meio por falta de disco, e o defeito só aparece no dia do incidente, quando a cópia é a única saída. Testar a restauração à mão, toda semana, é o tipo de tarefa que ninguém mantém.

Ele é feito para quem mantém um projeto com PostgreSQL, no Railway ou em qualquer lugar que rode um contêiner agendado, e quer uma cópia diária fora do provedor, que só quem tem a chave lê e que já provou que volta.

> **Status:** estável desde a `1.0.0`. As variáveis, os códigos de saída, o nome do objeto e as tags da imagem só mudam de forma incompatível numa versão major, como diz o [contrato de versões](docs/estabilidade.md).

## O que ele faz

A cada execução, o Cópia Fiel responde a uma pergunta: **se o banco sumisse agora, esta cópia o traria de volta?** Ele faz o dump, restaura esse dump num Postgres temporário dentro do próprio contêiner, compara as contagens e só então dá a execução por bem-sucedida.

| O que pode dar errado | Como ele pega |
| --- | --- |
| O dump não restaura | Restaura cada dump num Postgres temporário, parando no primeiro erro |
| Falta parte dos dados | Compara as linhas de cada tabela com as da origem, contadas no mesmo snapshot do dump |
| O dump é de outra major | Confere a major do servidor antes do dump e recusa a diferente, dizendo qual imagem usar |
| O bucket vaza | Cifra com a chave pública do age; a privada nunca vai ao contêiner |
| Alguém com a credencial apaga os backups | Nunca lê nem apaga o bucket: grava com nome único, e a trava do bucket impede apagar |
| Uma senha aparece no log | Mascara a senha e as chaves em todo o log, inclusive no erro das ferramentas |
| O dump em claro fica no disco | O dump vai por pipe ao age e à restauração, e o diretório da execução é apagado no fim, mesmo na falha ou na interrupção pelo agendador |

### O que ele garante

- **Só o código 0 é backup bom.** O dump, a prova, a cifra e o envio deram certo; qualquer outro desfecho sai com outro código, e o agendador mostra a falha.
- **A prova falha, a cópia sobe mesmo assim.** Um dump que restaura com erro ainda vale mais do que nenhum: o arquivo cifrado vai ao bucket, e a execução sai com o código 3.
- **Nada em claro sai do contêiner.** O dump só deixa o contêiner cifrado, e a chave privada nunca é necessária onde ele roda.
- **Nenhum backup antigo é tocado.** O programa só grava objetos novos, com a data, a hora e um sufixo aleatório no nome.
- **O roteiro de recuperação roda no CI.** O teste de ponta a ponta de cada major executa o bloco da [recuperação](#recuperar-um-backup) deste README.

## Segurança: credencial mínima e trava do bucket

O contêiner guarda a credencial do bucket, e quem a roubar pode tentar apagar os backups. Duas medidas fecham essa porta: a credencial com a menor permissão que o provedor oferece, e a **trava do bucket**, que impede apagar e sobrescrever objetos durante o prazo da retenção, qualquer que seja a credencial. O Cópia Fiel nunca lê, lista nem apaga o bucket, então funciona com as duas.

| Provedor | Credencial mínima | Trava do bucket |
| --- | --- | --- |
| Cloudflare R2 | Token de API do R2 com a permissão Object Read & Write, restrito ao bucket do backup (o R2 não tem um nível só de gravação); a chave secreta é a Secret Access Key, de 64 caracteres, e não o Token value | Bucket lock: em **Settings** do bucket, uma regra em **Bucket lock rules** com retenção por idade; ela prevalece sobre as regras de ciclo de vida |
| Backblaze B2 | Application key restrita ao bucket, com acesso Write Only (`writeFiles`) e a opção de listar o nome dos buckets, que o B2 pede para a API S3 | Object Lock com retenção padrão no bucket; para a retenção padrão, ligue o Object Lock ao criar o bucket |
| AWS S3 | Usuário IAM só com `s3:PutObject` em `arn:aws:s3:::<bucket>/*` | Object Lock com retenção padrão, que exige o versionamento do bucket; o modo governance já barra a credencial do backup, e o compliance não cede nem à conta raiz |

Combine a trava com uma regra de ciclo de vida que apague os objetos depois do prazo: a trava impede que alguém apague antes, e a regra mantém o custo sob controle. O Cópia Fiel não apaga backups antigos.

## Início rápido

1. **Gere o par de chaves do age** na máquina de quem vai recuperar, e guarde a chave privada fora do servidor (num gerenciador de senhas e numa cópia offline). O comando mostra a chave pública, `age1...`:

   ```bash
   age-keygen -o copiafiel.key
   ```

2. **Crie o bucket, a trava e a credencial** do seu provedor, pela [tabela acima](#segurança-credencial-mínima-e-trava-do-bucket).

Depois, escolha onde agendar: o template do Railway, um fork construído no Railway ou outro agendador.

### No Railway, pelo template

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/copia-fiel?utm_medium=integration&utm_source=button&utm_campaign=copiafiel)

Sem clonar o repositório nem instalar o Docker:

1. **Implante o template no projeto do banco.** No botão acima, escolha em **Deploy to** o projeto que tem o PostgreSQL; no canvas do projeto, o mesmo template está em **+ New → Template**, com o nome Cópia Fiel.
2. **Preencha o formulário.** Na `DATABASE_URL`, escreva a referência `${{Postgres.DATABASE_URL}}`, com o nome do serviço do banco no lugar de `Postgres` se ele se chamar de outro jeito; as outras variáveis são as da [tabela](#variáveis-de-ambiente). A agenda já vem preenchida: `0 3 * * *`, todo dia às 3h, em UTC.
3. **Rode uma vez e confira o log.** Dispare uma execução fora da agenda pelo **Run now** da aba **Cron Runs** do serviço `copiafiel`, ou com `railway cron run --service copiafiel`. O log termina com `[resumo] backup concluído`, e o objeto aparece no bucket.

O serviço nasce com a imagem `ghcr.io/ryanvmorais/copiafiel:pg18`, a major do PostgreSQL que o menu de bancos do Railway cria, e com a atualização automática da imagem: quando sai uma versão nova, a `pg18` passa a apontar para ela, e o Railway reimplanta o serviço. Para saber qual versão rodou, compare o digest da imagem na implantação do Railway com o das tags na [página do pacote](https://github.com/ryanvmorais/copiafiel/pkgs/container/copiafiel). Um serviço com agenda não tem restart policy no Railway: a execução que falha espera a seguinte, e se uma ainda estiver rodando na hora da seguinte, o Railway pula a seguinte.

**Banco de outra major.** A major é o primeiro número do `SHOW server_version;`. Se não for 18, a primeira execução falha antes do dump e nomeia a imagem certa: troque a imagem do serviço em **Settings → Source** pela da major do banco, como `ghcr.io/ryanvmorais/copiafiel:pg17` (há `pg16`, `pg17`, `pg18` e `pg19`).

**Versão fixa.** Cada versão tem também uma tag que nunca muda de conteúdo, como `1.0.1-pg18`. Para fixar uma, troque a imagem do serviço por ela em **Settings → Source** e desligue a atualização automática em **Configure Auto Updates**: as correções só chegam quando você trocar a tag à mão.

### No Railway, a partir de um fork

Para construir a própria imagem a partir do código: crie no Railway um serviço a partir do seu fork deste repositório, defina a variável `RAILWAY_DOCKERFILE_PATH=docker/pg17/Dockerfile`, com a major do seu banco, e as variáveis do backup (a URL do banco por referência, `DATABASE_URL=${{Postgres.DATABASE_URL}}`), e escreva a agenda em **Settings**, no **Cron Schedule**, em UTC: `0 3 * * *` roda todo dia às 3h. A imagem construída assim não traz a atestação de proveniência das imagens publicadas.

### Em outro agendador

1. **Baixe a imagem da major do seu banco.** A major é o primeiro número do `SHOW server_version;` (16, 17, 18 ou 19). A tag `pg17` aponta para a versão mais nova do Cópia Fiel para a 17, mesmo quando ela for uma major nova; a `1.0.1-pg17` fixa esta versão e nunca muda de conteúdo, para você escolher quando atualizar:

   ```bash
   docker pull ghcr.io/ryanvmorais/copiafiel:pg17
   ```

   Desde a `1.0.1`, cada imagem traz a atestação de proveniência, que liga o digest ao workflow e ao commit deste repositório que a construíram, e o SBOM. Para conferir a proveniência com o [GitHub CLI](https://cli.github.com/), já autenticado (`gh auth login`):

   ```bash
   gh attestation verify oci://ghcr.io/ryanvmorais/copiafiel:pg17 --repo ryanvmorais/copiafiel
   ```

2. **Preencha as variáveis** a partir do [.env.example](.env.example), que traz as oito, com valores de exemplo:

   ```bash
   curl -fsSL -o .env https://raw.githubusercontent.com/ryanvmorais/copiafiel/main/.env.example
   ```

3. **Rode uma vez e confira o log.** A execução termina com `[resumo] backup concluído` e o código 0, e o objeto aparece no bucket:

   ```bash
   docker run --rm --env-file .env ghcr.io/ryanvmorais/copiafiel:pg17
   ```

4. **Agende** o mesmo comando no seu agendador, com as mesmas variáveis.

## Referência

As variáveis, o nome do objeto e os códigos de saída desta seção fazem parte do contrato de versões: só mudam de forma incompatível numa versão major, como descreve o [docs/estabilidade.md](docs/estabilidade.md).

### Variáveis de ambiente

A configuração vem só de variáveis de ambiente, nunca de argumentos, para a senha não aparecer na lista de processos nem no histórico do agendador. Uma variável obrigatória ausente faz a execução falhar antes de conectar ao banco, com o nome dela, nunca o valor.

| Variável | Obrigatória | O que traz |
| --- | --- | --- |
| `DATABASE_URL` | sim | A URL do banco de origem, como `postgresql://usuario:senha@host:5432/banco?sslmode=require` |
| `AGE_RECIPIENTS` | sim | Uma ou mais chaves públicas do age, `age1...`, separadas por espaço, vírgula ou quebra de linha |
| `S3_ENDPOINT` | sim | O endpoint S3: `https://<conta>.r2.cloudflarestorage.com` (R2), `https://s3.<região>.backblazeb2.com` (B2), `https://s3.<região>.amazonaws.com` (AWS) |
| `S3_BUCKET` | sim | O nome do bucket |
| `S3_ACCESS_KEY_ID` | sim | A chave de acesso da credencial |
| `S3_SECRET_ACCESS_KEY` | sim | A chave secreta da credencial |
| `S3_PREFIX` | não | Uma pasta no bucket, terminada em `/`, como `producao/`; entra no nome como veio, e vazio por padrão |
| `S3_REGION` | não | A região do bucket; `auto` por padrão, o valor do R2. O B2 e a AWS pedem a região real |

Uma segunda chave pública em `AGE_RECIPIENTS`, com a privada guardada offline, protege contra a perda da primeira: o arquivo abre com qualquer uma delas. A `DATABASE_URL` aceita os parâmetros de conexão da libpq, como `sslmode`, `sslrootcert` e `connect_timeout`; um parâmetro desconhecido faz a execução falhar, em vez de mudar a conexão sem aviso.

### Nome do objeto

```text
<S3_PREFIX><banco>/<AAAA-MM-DDTHH-MM-SSZ>-<6 hex>.pg<NN>.dump.age
producao/railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age
```

A data e a hora são em UTC, e os seis caracteres hexadecimais aleatórios fazem duas execuções no mesmo segundo gerarem nomes diferentes. No nome do banco, cada caractere fora de `A-Z`, `a-z`, `0-9`, `_`, `.` e `-` vira `_`: o banco `vendas çã` fica na pasta `vendas___`.

### Códigos de saída

| Código | Quando |
| --- | --- |
| 0 | O dump, a prova, a cifra e o envio deram certo |
| 1 | Falhou sem enviar arquivo: configuração, major, dump, cifra, envio ou interrupção. Numa interrupção durante o envio, o arquivo pode ter chegado ao bucket, e o log avisa |
| 2 | Uso errado da linha de comando, inclusive sem subcomando |
| 3 | O arquivo cifrado foi enviado, mas a prova de restauração falhou |

O log diz em que etapa a execução falhou e se algum arquivo chegou ao bucket. Quando a prova falha, o erro do `pg_restore` vai para o log com a senha e as chaves mascaradas, e pode trazer um trecho dos dados, como a linha que não restaurou.

### Espaço em disco e tempo

O dump em claro não toca o disco: ele passa por pipe ao `age` e à restauração. O que ocupa espaço, no diretório temporário (o do `TMPDIR`, por padrão `/tmp`), é o arquivo cifrado, do tamanho do dump, que o formato custom já comprime, e o diretório de dados do Postgres temporário, que ocupa perto do tamanho do banco restaurado. Para estimar, rode na origem:

```sql
SELECT pg_size_pretty(pg_database_size(current_database()));
```

e deixe livre ao menos o dobro desse valor, mais 1 GB para o WAL do Postgres temporário. Sem espaço, a prova falha, e a execução sai com o código 3 se o arquivo cifrado chegou ao bucket, ou com o 1 se não chegou. No Railway, o disco efêmero de um serviço vai até 100 GB.

A prova restaura o banco inteiro a cada execução, e o dump anda no passo da restauração; a contagem lê cada tabela da origem uma vez. Agende fora do horário de pico.

```text
[versão] copiafiel 1.0.1
[origem] servidor 17.12, imagem pg17, banco railway
[dump] 5.462.890 bytes em 3 s
[prova] 3 tabelas, 1.250.000 linhas, contagens iguais à origem
[envio] railway/2026-12-17T14-55-19Z-47d06e.pg17.dump.age, 5.465.877 bytes
[resumo] backup concluído em 4 s
```

_Saída real da imagem pg17 contra um banco de teste maior que o da demonstração do topo, com 1,25 milhão de linhas em três tabelas: o dump, a prova, a cifra e o envio em 4 s._

### Extensões

A imagem traz as extensões do pacote oficial do PostgreSQL (o contrib), como `pg_trgm`, `pgcrypto`, `hstore`, `citext`, `uuid-ossp`, `postgres_fdw` e `pg_stat_statements`.

A prova restaura e conta com um papel sem superusuário: o que o dump executa na restauração fica dentro do banco temporário. Antes dela, o superusuário do Postgres temporário cria as extensões que a origem tem no schema `public`, com os scripts da própria imagem. Os comentários e as publicações ficam de fora da prova, porque não guardam dados; o arquivo enviado leva tudo.

A prova falha com o código 3, e o log nomeia o erro, quando o banco usa uma extensão de fora da imagem, como PostGIS ou pgvector, uma extensão que só o superusuário cria fora do schema `public`, um servidor do `postgres_fdw` ou outro objeto que só o superusuário cria fora de uma extensão, como um gatilho de evento (event trigger), uma função em C ou uma classe de operadores. O arquivo cifrado chega ao bucket mesmo assim.

## Recuperar um backup

A recuperação roda na máquina de quem guarda a chave privada do age, com o `rclone`, o `age` e o `pg_restore` instalados. O `pg_restore` é da major do backup, que o nome do objeto traz (`.pg17.dump.age` é da 17), ou de uma mais nova, e o banco de destino existe e está vazio. Defina as variáveis do bucket, com os mesmos valores do backup (`S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` e, se o provedor pedir, `S3_REGION`), e mais estas:

| Variável | O que traz |
| --- | --- |
| `BACKUP_OBJECT` | o nome do objeto no bucket, como `railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age` |
| `AGE_IDENTITY` | o caminho do arquivo com a chave privada do age |
| `RESTORE_DATABASE_URL` | a URL do banco vazio que recebe o backup |

Depois rode, no bash:

```bash
export RCLONE_CONFIG_BACKUP_TYPE=s3
export RCLONE_CONFIG_BACKUP_PROVIDER=Other
export RCLONE_CONFIG_BACKUP_ENDPOINT="$S3_ENDPOINT"
export RCLONE_CONFIG_BACKUP_REGION="${S3_REGION:-auto}"
export RCLONE_CONFIG_BACKUP_ACCESS_KEY_ID="$S3_ACCESS_KEY_ID"
export RCLONE_CONFIG_BACKUP_SECRET_ACCESS_KEY="$S3_SECRET_ACCESS_KEY"
rclone copyto "backup:$S3_BUCKET/$BACKUP_OBJECT" backup.dump.age
age --decrypt --identity "$AGE_IDENTITY" backup.dump.age |
  pg_restore --no-owner --no-privileges --exit-on-error --dbname "$RESTORE_DATABASE_URL"
```

O arquivo baixado continua cifrado, e o dump decifrado passa do `age` ao `pg_restore` por pipe, sem tocar o disco. O CI roda este mesmo bloco, lido deste README, a cada mudança: o teste de ponta a ponta restaura o backup que a imagem acabou de fazer e compara as contagens de linhas e os textos com os da origem.

## O Cópia Fiel e outras ferramentas

| | Cópia Fiel | [Template do Railway](https://github.com/railwayapp-templates/postgres-s3-backups) | [postgres-backup-s3](https://github.com/eeshugerman/postgres-backup-s3) | [railway-postgres-backups](https://github.com/Kjudeh/railway-postgres-backups) |
| --- | --- | --- | --- | --- |
| Prova de restauração | Restaura cada dump num Postgres temporário, no próprio contêiner, parando no primeiro erro, e compara as linhas de cada tabela com as da origem | Não restaura; confere só que o arquivo compactado não está vazio | Não restaura; traz um script para restaurar à mão | Um serviço à parte restaura o backup mais recente uma vez por dia, por padrão, sem parar nos erros de SQL, e confere o número de tabelas, sem comparar com a origem |
| Cifra | Sempre, com a chave pública do age; a privada não vai ao servidor | Não tem | Opcional, com GPG e senha: a mesma senha cifra e decifra | Opcional, com openssl e senha; a verificação não confere os arquivos cifrados |
| Backups antigos | Nunca lê, lista nem apaga o bucket: a credencial só grava | Não apaga: a credencial só envia | Apaga os mais velhos que `BACKUP_KEEP_DAYS`, se definida: a credencial lista e apaga | Apaga os mais velhos que 7 dias, por padrão: a credencial lista e apaga |
| Major do Postgres | Uma imagem por major (16 a 19); confere a do servidor e recusa a diferente | Cliente do 16 por padrão, trocável na construção; não confere o servidor | Uma imagem por major (12 a 16); não confere o servidor | Cliente do 18 fixo; não confere o servidor |
| Status | Ativo | Arquivado | Arquivado | Ativo |

_Comparação conferida no README e no código de cada projeto em dezembro de 2026._

Use o railway-postgres-backups se quiser a retenção e o aviso por webhook embutidos, com a verificação num serviço separado. Para um Postgres anterior ao 16, o postgres-backup-s3 tem imagens do 12 ao 15, mas está arquivado. O que o Cópia Fiel não faz está em [Escopo e limitações](#escopo-e-limitações).

## Escopo e limitações

O Cópia Fiel faz uma coisa: o dump lógico de um banco, provado e cifrado. Para cada limite, o que fazer.

- **Os papéis e as permissões globais do servidor não entram.** O dump tem o banco da URL inteiro, todos os schemas, mas não os papéis, que exigem um superusuário que os bancos gerenciados não costumam dar; a prova restaura sem donos nem permissões. _No lugar:_ guarde a criação dos papéis num script versionado do seu projeto.
- **Uma imagem por major.** O `pg_dump` da imagem só faz backup de um servidor da mesma major. _No lugar:_ ao subir a major do banco, troque a imagem do serviço.
- **Só `linux/amd64`.** O `age` e o `rclone` instalados são dessa arquitetura. _No lugar:_ num Mac com Apple Silicon, passe `--platform linux/amd64` ao `docker pull` e ao `docker run`, que rodam a imagem emulada.
- **Nada de recuperação a um instante qualquer.** É um dump por execução, sem arquivamento de WAL (PITR). _No lugar:_ agende com a frequência da perda que você aceita, ou use o PITR do provedor do banco.
- **Sem retenção nem notificação próprias.** _No lugar:_ a regra de ciclo de vida do bucket apaga os antigos, e o agendador mostra a execução que falhou.
- **Os provedores não são testados no CI.** O teste de ponta a ponta envia para um S3 local (versitygw), e as credenciais e as travas da tabela seguem a documentação oficial de cada provedor. _No lugar:_ faça um backup pelo [início rápido](#início-rápido) e a [recuperação](#recuperar-um-backup) dele uma vez contra o seu bucket.

## Desenvolvimento

O projeto usa Python 3.13 ou mais novo e o [uv](https://docs.astral.sh/uv/), sem dependência de runtime. O portão de qualidade roda antes de cada commit por um hook versionado:

```bash
# Crie o ambiente a partir do uv.lock
uv sync

# Ative o hook de pre-commit uma vez por clone
git config core.hooksPath .githooks

# Lint (o hook e o CI rodam os mesmos quatro passos, nesta ordem)
uv run ruff check .

# Confira a formatação
uv run ruff format --check .

# Confira os tipos (modo estrito)
uv run mypy

# Rode os testes com cobertura
uv run pytest --cov

# Construa a imagem de uma major (16 a 19)
docker build -f docker/pg17/Dockerfile -t copiafiel:pg17 .

# Rode o teste de ponta a ponta dessa imagem (precisa do Docker)
COPIAFIEL_PONTA_A_PONTA=1 COPIAFIEL_MAJOR=17 uv run pytest tests/ponta_a_ponta
```

Cada tecnologia da stack, e o motivo da escolha, está em [docs/stack.md](docs/stack.md). O que não é trivial é especificado em [specs/](specs/) antes de ser construído. O código e a documentação são em português.

Contribuições são bem-vindas: veja o [CONTRIBUTING.md](CONTRIBUTING.md). Para relatar uma vulnerabilidade no próprio Cópia Fiel, use o canal privado descrito no [SECURITY.md](SECURITY.md), nunca uma issue pública.

## Licença

[Apache-2.0](LICENSE).
