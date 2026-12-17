---
feature: Backup cifrado com a restauração provada a cada execução
status: concluído
date: 2026-12-15
related:
  - 002-backup/requirements.md
  - 001-fundacao/design.md
origin: concepção
---

# 002 — Backup cifrado com a restauração provada — Design

## Visão geral da abordagem

O `copiafiel backup` é um orquestrador: ele não fala o protocolo do Postgres nem o do S3, e sim chama as ferramentas que já fazem isso (`psql`, `pg_dump`, `initdb`, `pg_ctl`, `pg_restore`, `age` e `rclone`), sempre por `subprocess`, com lista de argumentos e um ambiente montado para cada processo. A execução tem uma ordem fixa: lê e valida a configuração, confere a major do servidor, abre uma sessão `psql` que exporta um snapshot, sobe um Postgres temporário só por socket, e então roda o `pg_dump` sobre aquele snapshot.

A saída do `pg_dump` nunca toca o disco em claro: o Python a lê em blocos e escreve cada bloco em dois processos ao mesmo tempo, o `age` (que grava o arquivo cifrado) e o `pg_restore` (que restaura no Postgres temporário). Terminado o dump, a sessão do snapshot conta as linhas de cada tabela da origem, o Postgres temporário conta as suas, e as duas listas são comparadas. O arquivo cifrado sobe com o `rclone`, com um nome que nunca colide; depois, tudo o que a execução criou é apagado, inclusive quando ela falha ou recebe o sinal de término.

## Layout de módulos e componentes

```text
copiafiel/
  __main__.py        # linha de comando: --version e o subcomando backup
  configuracao.py    # lê e valida as variáveis; monta o ambiente de cada processo
  processos.py       # a fronteira com o sistema: abre, encerra e lê processos
  registro.py        # o log, com a máscara de segredos
  origem.py          # major do servidor, sessão do snapshot, contagem da origem
  prova.py           # o Postgres temporário: initdb, pg_ctl, banco, contagem
  envio.py           # nome do objeto e o rclone
  backup.py          # a orquestração e a limpeza
docker/
  instalar.sh        # comum às quatro imagens: python3, age e rclone com hash
  pg16/Dockerfile    # só o FROM muda entre as quatro
  pg17/Dockerfile
  pg18/Dockerfile
  pg19/Dockerfile
tests/
  falsos.py          # processos falsos programáveis (fixture)
  test_configuracao.py, test_backup.py, test_docker.py, ...
  ponta_a_ponta/     # o teste em Docker, por major
.dockerignore, .env.example
```

## Modelo de dados

Todos os tipos são `dataclass(frozen=True)`, sem estado global.

| Tipo | Campos | Para quê |
| --- | --- | --- |
| `Configuracao` | `conexao: Conexao`, `destinatarios: tuple[str, ...]`, `armazenamento: Armazenamento` | o que as variáveis dizem, já validado |
| `Conexao` | `host`, `porta`, `usuario`, `senha`, `banco`, `parametros: dict[str, str]` (como `sslmode`) | a `DATABASE_URL` decomposta, com a senha decodificada |
| `Armazenamento` | `endpoint`, `bucket`, `chave_id`, `chave_secreta`, `prefixo`, `regiao`, `provedor` (`Cloudflare` ou `Other`) | o destino do rclone |
| `Contagem` | `tabelas: dict[str, int]` (nome qualificado `schema.tabela`) | a contagem de um lado |
| `Resultado` | `etapa_da_falha: str \| None`, `enviado: bool`, `objeto: str \| None`, `prova_passou: bool`, totais | o que o log e o código de saída leem |

`Configuracao.segredos()` devolve a senha, a chave de acesso e a chave secreta, a lista que o `registro` mascara.

## Componentes

### Linha de comando

`__main__.py` ganha o subcomando `backup`, sem argumentos próprios (RF-01, RF-02). `copiafiel` sem argumento continua mostrando o uso e saindo com 2. `main` traduz o `Resultado` no código de saída da ADR-10.

### `configuracao.py`

Lê `DATABASE_URL`, `AGE_RECIPIENTS`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` e as opcionais `S3_PREFIX` e `S3_REGION`. Junta todas as que faltam numa mensagem só, com os nomes e nunca os valores (RF-02). Decompõe a URL com `urllib.parse`, decodificando usuário e senha; o provedor do rclone sai do endpoint (`Cloudflare` quando o host termina em `r2.cloudflarestorage.com`). Monta o ambiente de cada processo filho a partir de um ambiente mínimo (`PATH`, `LANG`, `TMPDIR`, `HOME`), nunca herdando o do programa (ADR-9):

| Processo | Recebe |
| --- | --- |
| `psql` e `pg_dump` da origem | `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` e os parâmetros da URL como `PGSSLMODE` |
| `initdb`, `pg_ctl`, `psql` e `pg_restore` do temporário | `PGHOST` apontando o socket, `PGUSER`, `PGDATABASE`; nenhum segredo |
| `age` | nenhum segredo (as chaves públicas vão nos argumentos) |
| `rclone` | `RCLONE_CONFIG_DESTINO_*` com o tipo, o provedor, as chaves, o endpoint e a região |

### `processos.py`

A única peça que chama o `subprocess` (ADR-11). Abre um processo com a lista de argumentos e o ambiente dado, lê a saída de erro numa thread (para nenhum processo travar com o pipe cheio) e guarda as últimas linhas, encerra com `terminate` e, depois de um prazo, `kill`. Mantém a lista dos processos vivos, para a limpeza encerrá-los.

### `registro.py`

Escreve uma linha por evento, `[etapa] mensagem`, na saída padrão; a falha vai para a saída de erro. Antes de escrever, troca cada segredo de `Configuracao.segredos()`, e a forma percent-codificada da senha, por `***`. A saída de erro das ferramentas passa pela mesma máscara antes de entrar no log (RF-09, RF-10).

### `origem.py`

Confere a major: `SHOW server_version_num` pelo `psql`, comparada com a do `pg_dump --version`; diferente, o backup termina antes do dump com a mensagem do RF-03, que nomeia a imagem `copiafiel:pgNN` da major do servidor (ADR-4). A **sessão do snapshot** é um `psql` aberto com a entrada e a saída em pipe: ela roda `BEGIN ISOLATION LEVEL REPEATABLE READ`, `SELECT pg_export_snapshot()` e devolve o identificador, que o `pg_dump --snapshot` usa. Depois do dump, a mesma transação conta as linhas de cada tabela comum (`relkind = 'r'`, fora de `pg_catalog`, `information_schema` e `pg_toast`) e lê a codificação e o locale do banco (ADR-7). O `pg_dump` roda com `--format=custom` sobre o banco da URL, sem os globais (RF-04). Cada comando enviado termina com um `\echo` de um marcador, e a leitura vai até ele.

### `prova.py`

Cria o diretório da execução com `tempfile.mkdtemp` (permissão `0700`) e, dentro dele, o Postgres temporário: `initdb` com autenticação `trust` e `pg_ctl start` com `listen_addresses=''`, o socket no diretório da execução e `fsync`, `full_page_writes` e `synchronous_commit` desligados, porque o dado é descartado no fim. Cria o banco de destino com a codificação e o locale da origem, a partir do `template0`. O `pg_restore` roda com `--exit-on-error --no-owner --no-privileges` lendo da entrada padrão, com um papel sem superusuário (desvio 19). Ao fim, conta as mesmas tabelas e compara: a prova passa só com a restauração sem erro e as contagens iguais (RF-05, ADR-5).

### `backup.py`

Orquestra e garante a limpeza. A cópia do dump é um laço que lê blocos de 1 MiB do `pg_dump` e escreve no `age` e no `pg_restore`; se o `pg_restore` morre (erro na restauração), o laço para de escrever nele e segue alimentando o `age`, para o arquivo cifrado ficar inteiro (decisão resolvida 2). Conta os bytes que passam, para o tamanho do dump no log. O tratador de `SIGTERM` e de `SIGINT` levanta uma exceção própria, e o `finally` da execução encerra os processos vivos, para o Postgres temporário (`pg_ctl stop -m immediate`) e apaga o diretório da execução (RF-08).

### `envio.py`

Monta o nome do objeto (ADR-8) e roda `rclone copyto <arquivo> destino:<bucket>/<objeto>` com `--s3-no-check-bucket`, `--no-check-dest` e `--s3-no-head`, para que a credencial só precise gravar (RF-07, ADR-8).

### Imagens

Cada `docker/pgNN/Dockerfile` parte de `postgres:NN-trixie` fixada por digest, roda o `docker/instalar.sh` (instala o `python3` do Debian sem recomendações, baixa o `age` e o `rclone` da release oficial e confere o SHA-256 de cada um contra o valor escrito no script, falhando se divergir), copia o pacote para `/app` e define `USER postgres`, `WORKDIR /app`, `ENTRYPOINT ["python3", "-m", "copiafiel"]` e `CMD ["backup"]`. A imagem é `linux/amd64`, e o `python3` dela é o do Debian 13, o piso do projeto (RF-12, RNF-02, RNF-04, ADR-2, ADR-3, ADR-14).

### CI

O `ci.yml` ganha o job `Ponta a ponta (pgNN)`, com a matriz 16 a 19: constrói a imagem da major e roda `tests/ponta_a_ponta/`. O `dependabot.yml` ganha os blocos `docker` dos quatro diretórios, com o mesmo `cooldown`. As imagens construídas passam pelo Trivy, que reprova em severidade alta ou crítica com correção disponível (RF-12, RF-13).

## Interfaces

### Variáveis de ambiente

| Variável | Obrigatória | Exemplo e formato |
| --- | --- | --- |
| `DATABASE_URL` | sim | `postgresql://usuario:senha@host:5432/banco?sslmode=require` |
| `AGE_RECIPIENTS` | sim | uma ou mais chaves `age1...`, separadas por espaço, vírgula ou quebra de linha |
| `S3_ENDPOINT` | sim | `https://<conta>.r2.cloudflarestorage.com` |
| `S3_BUCKET` | sim | `backups` |
| `S3_ACCESS_KEY_ID` | sim | a chave de acesso |
| `S3_SECRET_ACCESS_KEY` | sim | a chave secreta |
| `S3_PREFIX` | não | vazio por padrão; `producao/` põe os objetos numa pasta |
| `S3_REGION` | não | `auto` por padrão |

O `.env.example` traz as oito, com valores de exemplo que não funcionam.

### Nome do objeto

```text
<S3_PREFIX><banco>/<AAAA-MM-DDTHH-MM-SSZ>-<6 hex>.pg<NN>.dump.age
producao/railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age
```

O nome do banco passa por um filtro que troca qualquer caractere fora de `[A-Za-z0-9_.-]` por `_`. Os 6 hexadecimais vêm de `secrets.token_hex(3)`.

### Códigos de saída

| Código | Quando |
| --- | --- |
| 0 | dump, prova, cifra e envio deram certo |
| 1 | falha sem arquivo enviado (configuração, major, dump, cifra, envio, interrupção) |
| 2 | uso errado da linha de comando |
| 3 | arquivo cifrado enviado, mas a prova de restauração falhou |

Só o 0 diz que tudo deu certo (RNF-03).

### Log

```text
[origem] servidor 17.6, imagem pg17, banco railway
[dump] 1.284.211.712 bytes em 182 s
[prova] 42 tabelas, 1.234.567 linhas, contagens iguais à origem
[envio] railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age, 311.508.224 bytes
[resumo] backup concluído em 197 s
```

### Recuperação (README)

O README traz, na seção "Recuperar um backup", o roteiro que o teste de ponta a ponta executa (RF-11, ADR-15): baixar o objeto com o `rclone copyto`, decifrar com `age -d -i <chave privada>` e restaurar com `pg_restore --no-owner --no-privileges --exit-on-error`, ligando o `age` ao `pg_restore` por pipe, para o dump não tocar o disco em claro também na máquina de quem recupera.

## ADRs

### ADR-1 — As ferramentas de linha de comando no lugar de um cliente próprio

**Decisão.** O programa chama `psql`, `pg_dump`, `pg_restore`, `initdb`, `pg_ctl`, `age` e `rclone`; não implementa o protocolo do Postgres nem a assinatura do S3.
**Alternativas.** (a) assinar as requisições S3 (SigV4) com `hmac` e `urllib` da biblioteca padrão; (b) bibliotecas como `psycopg` e `boto3`.
**Porquê.** O `pg_dump` e o `pg_restore` são o formato de backup do Postgres, e não há alternativa a eles; o `rclone` já resolve o envio em partes, as diferenças entre provedores e as novas tentativas, que uma SigV4 própria teria de reproduzir; bibliotecas quebrariam o RNF-01.
**Trade-off.** O programa depende do comportamento e das opções de cada ferramenta, que mudam entre versões; o teste de ponta a ponta é o que pega essa mudança.

### ADR-2 — Imagem oficial do Postgres por digest, com o `python3` do Debian

**Decisão.** A base é `postgres:NN-trixie`, fixada por digest, e o Python é o `python3` do Debian 13.
**Alternativas.** (a) uma imagem do Python com o cliente do Postgres instalado do repositório PGDG; (b) uma imagem mínima com os binários copiados.
**Porquê.** A imagem oficial traz o `initdb`, o `pg_ctl` e o `pg_restore` da mesma major, necessários para a prova, e o locale `en_US.UTF-8`; o `python3` do Debian dispensa instalar outro Python.
**Trade-off.** A imagem tem o servidor inteiro, maior do que só o cliente; o Python fica preso ao do Debian (3.13), o piso do projeto.

### ADR-3 — Quatro Dockerfiles finos e um script comum

**Decisão.** Um Dockerfile por major em `docker/pgNN/`, diferentes só na linha `FROM`; tudo o mais está no `docker/instalar.sh`. Um teste confere que, tirado o `FROM`, os quatro são iguais e que cada `FROM` aponta a major da própria pasta.
**Alternativas.** (a) um Dockerfile com `ARG` para a major e o digest.
**Porquê.** O Dependabot atualiza o digest de um `FROM` com tag e digest escritos, mas não o de um `ARG`; com quatro arquivos, cada major ganha o próprio pull request de atualização.
**Trade-off.** Quatro arquivos quase iguais, com o teste impedindo que divirjam.

### ADR-4 — A major do servidor e a do `pg_dump` são a mesma

**Decisão.** O backup recusa o servidor de outra major antes do dump, nomeando a imagem `copiafiel:pgNN` certa.
**Alternativas.** (a) aceitar servidor mais antigo, que o `pg_dump` lê.
**Porquê.** O `pg_dump` lê servidor mais antigo, mas o dump restaurado no Postgres temporário da imagem mais nova não prova a restauração no servidor real, e o `pg_restore` mais novo emite comandos que um servidor mais antigo recusa.
**Trade-off.** Atualizar a major do banco exige trocar a imagem junto.

### ADR-5 — A prova roda num Postgres temporário só por socket

**Decisão.** `initdb` no diretório da execução, sem porta TCP, com o socket num diretório `0700` e a durabilidade desligada; banco criado com a codificação e o locale da origem; `pg_restore --exit-on-error --no-owner --no-privileges`, com o papel `restauracao`, sem superusuário, dono do banco da prova (desvio 19).
**Alternativas.** (a) restaurar num segundo servidor, fora do contêiner; (b) `pg_restore --list` (lê o índice, não restaura).
**Porquê.** Só a restauração completa prova o dump. Sem porta, nada de fora alcança o temporário; a autenticação `trust` vale só para quem acessa o diretório do socket, o próprio usuário. Sem `--no-owner` e `--no-privileges`, a restauração pararia nos papéis que o temporário não tem (decisão resolvida 9). A durabilidade desligada encurta a prova, e o dado é descartado no fim.
**Trade-off.** A prova dobra o trabalho de disco e de CPU no contêiner (RNF-05) e não confere donos, permissões, comentários nem publicações.

### ADR-6 — O dump passa por pipe e não toca o disco em claro

**Decisão.** O Python copia a saída do `pg_dump` para o `age` e para o `pg_restore` ao mesmo tempo, em blocos de 1 MiB.
**Alternativas.** (a) gravar o dump num arquivo temporário, restaurar, cifrar e apagar.
**Porquê.** Com o pipe, o único dado em claro no disco é o do Postgres temporário, apagado no fim (RF-08), e o espaço pedido cai para o arquivo cifrado mais o temporário (RNF-05). O formato custom lido de um pipe restaura por inteiro sem `-j`; foi conferido no Postgres 17 com dois schemas, chave estrangeira, índice de expressão, view e view materializada.
**Trade-off.** O dump anda na velocidade do mais lento dos dois consumidores, e a restauração não pode ser paralela.

### ADR-7 — A contagem da origem usa o snapshot do dump

**Decisão.** Uma sessão `psql` exporta o snapshot com `pg_export_snapshot()`, o `pg_dump --snapshot` o usa, e a mesma transação conta a origem depois do dump.
**Alternativas.** (a) contar antes ou depois do dump, fora do snapshot; (b) comparar só a lista de tabelas.
**Porquê.** Contada fora do snapshot, uma escrita durante o backup produziria uma divergência falsa (decisão resolvida 3). A sessão `psql` com pipes mantém a transação aberta sem biblioteca de conexão (RNF-01).
**Trade-off.** A contagem varre cada tabela da origem uma vez, carga a mais no banco; a transação fica aberta durante o dump, como o `pg_dump` já faria.

### ADR-8 — Nome único e trava do bucket, no lugar de uma credencial que não apaga

**Decisão.** O programa nunca lê o bucket: envia com nome único (data, hora e 6 hexadecimais) e com `--s3-no-check-bucket`, `--no-check-dest` e `--s3-no-head`. A proteção contra quem roubar a credencial é a trava do bucket (bucket lock no R2, Object Lock no B2 e no S3), que o README recomenda, junto com a credencial mínima de cada provedor.
**Alternativas.** (a) credencial que só grava, como única proteção; (b) conferir a existência do objeto antes de enviar; (c) manter o HEAD depois do envio.
**Porquê.** O token do R2 não tem um nível "só grava": o "Object Read & Write" também apaga. A trava do bucket impede apagar e sobrescrever durante o prazo da retenção, qualquer que seja a credencial. Conferir antes ou depois exigiria permissão de leitura, que a credencial mínima da AWS (`s3:PutObject`) e a do B2 (`writeFiles`) não têm. Sem leitura, a unicidade do nome é o que garante o RF-07.
**Trade-off.** Sem o HEAD, o rclone não confere o objeto depois do envio; a integridade do envio fica com a resposta do próprio upload, e a prova de que o objeto volta é o roteiro de recuperação, testado de ponta a ponta.

### ADR-9 — Configuração só por variáveis, e cada processo recebe só o seu

**Decisão.** As oito variáveis da interface, sem prefixo; cada processo filho recebe um ambiente montado do zero, com só o que usa.
**Alternativas.** (a) prefixo `COPIAFIEL_`; (b) herdar o ambiente do programa nos filhos.
**Porquê.** `DATABASE_URL` é o nome que a referência de variável do Railway já entrega. Montar o ambiente de cada filho impede que o `age` ou o Postgres temporário vejam a senha do banco ou a chave do armazenamento, e que a senha vá para a linha de comando (RF-10).
**Trade-off.** Um nome sem prefixo pode colidir com a variável de outro serviço, se o mesmo ambiente for compartilhado.

### ADR-10 — Um código de saída para "enviado, mas a prova falhou"

**Decisão.** Os códigos 0, 1, 2 e 3 da interface.
**Alternativas.** (a) um código 1 para toda falha, com a diferença só no log.
**Porquê.** O 3 separa "não há backup novo" de "há backup novo, mas suspeito", para quem lê o histórico do agendador ou automatiza em cima dele.
**Trade-off.** Mais um código para documentar e testar.

### ADR-11 — A fronteira dos testes é o módulo `processos`

**Decisão.** Só `processos.py` chama o `subprocess`; os testes unitários o trocam, por uma fixture, por processos falsos programáveis que registram argumentos, ambiente e a entrada recebida, e devolvem a saída e o código combinados.
**Alternativas.** (a) executáveis falsos no `PATH`; (b) simular o `subprocess.Popen` diretamente.
**Porquê.** Executáveis falsos dependem de shebang e não rodam igual no Windows de quem desenvolve; simular o `Popen` amarraria os testes a cada chamada. A fronteira própria é estreita e muda pouco.
**Trade-off.** O comportamento real das ferramentas fica só com o teste de ponta a ponta.

### ADR-12 — O S3 local dos testes é o versitygw

**Decisão.** O teste de ponta a ponta usa o versitygw, com backend posix.
**Alternativas.** (a) SeaweedFS; (b) MinIO, arquivado em 2026-04.
**Porquê.** Medido em 2026-12-15, com os critérios fixados antes: imagem de 125 MB contra 1.123 MB, pronto em 1,3 s contra 5,5 s; os dois passaram no `rclone` com o remote só por variáveis e sobem sem arquivo de configuração, e os dois têm release estável recente sob Apache-2.0. Como o R2, o versitygw recusa o envio a um bucket que não existe, o que deixa o `--s3-no-check-bucket` testado de verdade.
**Trade-off.** O versitygw não é o R2: diferença de comportamento de um provedor real não aparece no CI.

### ADR-13 — As chaves públicas são validadas pelo próprio `age`

**Decisão.** Antes de conectar ao banco, o programa cifra uma entrada vazia com as chaves de `AGE_RECIPIENTS`; um erro do `age` vira a falha do RF-06, com a posição da chave na lista.
**Alternativas.** (a) uma expressão regular do formato `age1...`.
**Porquê.** O formato das chaves é do `age`; validar com ele não envelhece quando o formato muda, e aceita qualquer destinatário que a versão da imagem aceite.
**Trade-off.** Um processo a mais no começo de cada execução.

### ADR-14 — A imagem roda como `postgres`, com o `backup` como comando padrão

**Decisão.** `USER postgres`, `ENTRYPOINT ["python3", "-m", "copiafiel"]` e `CMD ["backup"]`.
**Alternativas.** (a) rodar como root e trocar de usuário só para o `initdb`; (b) sem `CMD`, exigindo o subcomando na configuração do agendador.
**Porquê.** O `initdb` recusa rodar como root, e nada da execução precisa de root. Com o `CMD`, o serviço de cron roda o backup sem configurar comando; `copiafiel` sem argumento, chamado direto, continua saindo com 2.
**Trade-off.** O diretório temporário precisa ser gravável pelo usuário `postgres`, o que o `/tmp` da imagem já é.

### ADR-15 — O teste executa o roteiro de recuperação do README

**Decisão.** O teste de ponta a ponta extrai o bloco de código da seção "Recuperar um backup" do `README.md` e o executa; o teste dos READMEs confere que o bloco é idêntico no `README.en.md`.
**Alternativas.** (a) um roteiro próprio no teste, parecido com o do README; (b) um script de recuperação versionado.
**Porquê.** Só assim "o teste executa exatamente o roteiro" (RF-11) não depende de alguém manter dois textos iguais à mão.
**Trade-off.** O bloco do README precisa ser executável como está, com as variáveis que o teste preenche.

## Impacto no código existente

- `__main__.py` ganha o subcomando; o teste que confere `copiafiel` sem argumento continua valendo.
- `ci.yml` ganha um job; os checks obrigatórios da `main` continuam os dois de qualidade.
- `dependabot.yml` ganha quatro blocos `docker`.
- `test_readmes.py` ganha a paridade das tabelas e do bloco de recuperação.
- `README.md` e `README.en.md` ganham o uso, as variáveis, a credencial mínima por provedor, a trava do bucket, o espaço temporário e a recuperação; o `CLAUDE.md`, o `docs/stack.md` e o `SECURITY.md` voltam a descrever o backup, a imagem e as ferramentas.

## Riscos

| Risco | Mitigação |
| --- | --- |
| A origem usa uma extensão que a imagem não tem (PostGIS, pgvector), ou algo que só o superusuário cria e a prova não prepara (extensão fora do `public`, gatilho de evento, servidor do `postgres_fdw`) | A prova falha com o código 3 e o log nomeia o erro do `pg_restore`; o README diz que a imagem traz só as extensões do pacote oficial (contrib) e o que a prova sem superusuário não restaura |
| A origem usa um locale que a imagem não tem | A criação do banco de destino falha, a prova termina com o código 3 e o log nomeia o locale |
| O agendador mata o contêiner sem `SIGTERM` (`SIGKILL`) | Nenhum código roda depois disso; o sistema de arquivos do contêiner é descartado com ele |
| Banco grande: o dump anda no passo da restauração, e a contagem varre cada tabela | O README pede agendar fora do pico e mostra como estimar o espaço (RNF-05) |
| Uma ferramenta muda opção ou comportamento numa versão nova | O teste de ponta a ponta das quatro majors roda em todo pull request, inclusive nos do Dependabot |

## Estratégia de testes

**Pontos de encaixe:**

| Ponto | O que pega | O que deixa passar |
| --- | --- | --- |
| `main(["backup"])`, com as variáveis por `monkeypatch` e os processos falsos | a ordem das etapas, cada caminho de falha e o código de saída, a validação da configuração, o que cada processo recebeu (argumentos e ambiente), o log, a máscara e a limpeza do diretório | o comportamento real das ferramentas |
| `main([])` e `main(["desconhecido"])` | o uso e o código 2 | |
| Os quatro Dockerfiles, lidos como texto | a divergência fora do `FROM` e a major errada no `FROM` | um script de instalação que quebra na construção |
| Os READMEs, lidos como texto | a paridade das tabelas e do bloco de recuperação | um bloco que não roda |
| `tests/ponta_a_ponta/`, por major, no CI | a imagem, as ferramentas reais, o objeto cifrado no bucket, a recuperação do README e as contagens contra a origem | o comportamento de um provedor real (R2, B2, S3) |

**Unitários** (`pytest`, sem rede e sem espera): os processos falsos de `tests/falsos.py` são programados por teste (saída, saída de erro, código, e um `pg_dump` que entrega um dump de bytes conhecidos). A suíte cobre os RF-01 a RF-10:

- cada variável ausente, todas juntas, e a URL malformada;
- a major diferente;
- a falha de cada processo, o erro na restauração e a contagem divergente (código 3, com o `age` recebendo o dump inteiro);
- a falha do envio;
- a interrupção por `SIGTERM` no meio do dump.

**Testes negativos com controle positivo:**

- **Nenhum segredo no log, nas mensagens, nos argumentos nem no ambiente de quem não precisa.** O controle confere que a senha chegou ao `PGPASSWORD` do `pg_dump` e as chaves ao ambiente do `rclone`, e que o log não está vazio.
- **Nada fica no diretório temporário depois de cada desfecho.** O controle: o processo falso do `rclone` confere, na hora do envio, que o arquivo cifrado existia ali.
- **Nenhum objeto é apagado.** O controle: o `copyto` aconteceu, e nenhum processo recebeu `delete`, `deletefile`, `purge` nem `sync`.

**Visto falhando:** cada guarda é sabotada uma vez pelo `sabotar.py` (a máscara desligada, o `finally` sem a limpeza, o ambiente herdado, o `pg_restore` lido do arquivo, a comparação de contagens sempre verdadeira, o código 3 trocado por 1) e o pull request registra a sabotagem.

**Ponta a ponta** (`tests/ponta_a_ponta/`, pulado fora do CI sem `COPIAFIEL_PONTA_A_PONTA=1`):

1. Numa rede Docker própria, sobe um `postgres:NN` de origem com dados conhecidos (dois schemas, chave estrangeira, índice, view materializada e texto com acentos) e o versitygw.
2. Gera um par de chaves com o `age-keygen` da imagem e cria o bucket com o `rclone` da imagem.
3. Roda a imagem com as variáveis e espera o código 0.
4. Confere que o único objeto tem o nome do padrão e começa com o cabeçalho `age-encryption.org/v1`.
5. Executa o bloco de recuperação do README contra um `postgres:NN` novo e compara as contagens com a origem.

O mesmo roteiro roda com a origem numa major diferente da imagem, esperando o código 1 e nenhum objeto no bucket. Os contêineres levam um rótulo da execução e saem pelo nome no fim, nunca por limpeza em massa.

## Desvios

1. **Testes fora dos pontos de encaixe (ADR-11).** Além de `main(["backup"])`, a suíte chama direto `configuracao.ler` e os métodos `ambiente_*` (`tests/test_configuracao.py`), o `Registro` (`tests/test_registro.py`) e o `processos` (`tests/test_processos.py`). Pela linha de comando, cada caso (cada variável, cada forma da URL, cada provedor, cada forma do segredo) repetiria o ambiente inteiro; e o `ExecutorDoSistema` é justamente o que os testes da linha de comando trocam, então só se prova de fora dela, com processos reais do próprio Python e um `Popen` falso para o `kill` depois do prazo. Um roteiro comum roda contra o executor real e o falso, para o falso não se afastar do real.
2. **`Configuracao.ambiente_base` (ADR-9).** O modelo de dados ganha o campo com o `PATH`, o `LANG`, o `TMPDIR` e o `HOME` lidos junto com a configuração: os métodos que montam o ambiente de cada processo não leem o `os.environ`, e o teste passa o ambiente como dicionário.
3. **Só os parâmetros da URL com variável conhecida da libpq (RF-02, ADR-9).** A `DATABASE_URL` aceita doze parâmetros (`sslmode`, `sslrootcert`, `connect_timeout`, `application_name` e os outros de `PARAMETROS_DA_URL`); qualquer outro, inclusive `password` e `sslpassword`, faz a configuração falhar com a mensagem que nomeia o parâmetro, nunca o valor. Repassado em silêncio, um parâmetro desconhecido mudaria a conexão sem aviso, e os dois de senha poriam um segredo fora da máscara.
4. **`AGE_RECIPIENTS` só com separadores (RF-02, RF-06).** Um valor como `", ,"` não conta como ausente, mas não traz chave: a configuração falha com "AGE_RECIPIENTS não traz nenhuma chave".
5. **Um `age` por chave na validação (ADR-13).** A validação cifra a entrada vazia com uma chave por vez, e não com todas num processo só: o erro do `age` não diz qual chave recusou, e a falha do RF-06 precisa da posição. São tantos processos quanto chaves, em geral um ou dois.
6. **`FalhaNaEtapa`, `rodar`, `descrever_falha` e `pipe_fechado` em `processos.py` (ADR-11).** O layout não previa onde ficam a falha com a etapa e o ajudante dos processos curtos (o `psql` da major, o `pg_dump --version`, a validação das chaves e o `rclone`). Ficam na fronteira, que os testes não trocam. Fechar a entrada de um processo que saiu sem ler tudo não levanta erro: o código de saída dele diz o que houve, como no `subprocess.communicate`.
7. **A falha de configuração também fecha com a linha `[resumo]` (RF-09).** Toda falha termina com "o backup falhou na etapa X; nada foi enviado ao bucket", inclusive a de variável ausente, que acontece antes do `backup.py`.
8. **O locale da origem vai ao `initdb`, e o banco da prova se chama `prova` (ADR-5).** O componente previa criar o banco de destino com a codificação e o locale da origem. Quem os recebe é o `initdb` (`--encoding`, `--lc-collate` e `--lc-ctype`), e o banco da prova nasce do `template0` com eles, sob o nome fixo `prova` (`BANCO_DA_PROVA`), que é também o `PGDATABASE` do ambiente do temporário. O nome do banco da origem colidiria com o `postgres` que o `initdb` cria e precisaria ser escapado, e o `pg_restore` sem `--create` restaura em qualquer banco. O locale que a imagem não tem falha já no `initdb`, com a mensagem que o nomeia.
9. **A configuração do temporário vai para o `postgresql.conf` (ADR-5).** O socket, o `listen_addresses` vazio e a durabilidade desligada são acrescentados ao `postgresql.conf` depois do `initdb`, e não passados pelo `pg_ctl -o`, que os entrega a um shell: o caminho do diretório não passa por interpretação de shell. O `pg_ctl start` grava o log do servidor no diretório da execução, e a falha ao subir traz as últimas linhas dele.
10. **Toda falha da prova termina com o código 3 (RF-05, RF-07, ADR-10).** Além do erro na restauração e da contagem divergente, a falha do `initdb`, do `pg_ctl start`, da criação do banco e da contagem de qualquer dos lados, e o `pg_restore` ausente, fazem a prova falhar, e o arquivo cifrado sobe mesmo assim (decisão resolvida 2). A falha da contagem da origem aparece no log com a etapa `origem`. Quando o temporário não sobe, o dump vai só para o `age`.
11. **O diretório da execução nasce no `backup.py`.** O layout punha o `mkdtemp` no `prova.py`; ele ficou no `backup.py`, onde a Etapa 1 o criou, porque o diretório guarda também o arquivo cifrado, e a limpeza o apaga de lá.
12. **A interrupção no envio tem um resumo próprio (RF-09).** O sinal que chega durante o `rclone` não deixa saber se o objeto chegou: o resumo diz que ele pode ter chegado ao bucket, e não que nada foi enviado. O código de saída continua 1.
13. **A sabotagem não usa script do repositório (estratégia de testes).** A estratégia cita um script de sabotagem que o repositório não tem. Cada guarda é sabotada à mão: a linha que ela protege é quebrada, a suíte roda, e a mudança é desfeita; o pull request registra o que foi quebrado.
14. **O `instalar.sh` também instala os certificados, aplica as correções do Debian e apaga o `gosu` (Imagens, RNF-04, ADR-2).** A imagem base não traz o `ca-certificates`, sem o qual nem o download do `age` e do `rclone` nem o envio do `rclone` por HTTPS funcionam; ele entra ao lado do `python3`, também sem recomendações. A imagem oficial do Postgres é construída de tempos em tempos, e uma correção de segurança do Debian pode sair depois dela: o script roda `apt-get upgrade` antes de instalar os pacotes, e a imagem sai corrigida em toda construção, ao custo de a construção não ser idêntica bit a bit, apesar do digest fixo. O `gosu` só serve ao entrypoint da imagem base, que a do copiafiel troca, e carregava as falhas da versão do Go com que foi compilado; o script o apaga. Decisão de projeto (2026-12-15): sem as duas medidas, o Trivy reprovava a imagem em 12 pacotes do Debian e no `gosu`.
15. **O Trivy tem um arquivo de exceções com prazo (CI, RF-12).** O `age` v1.4.0, a release mais nova, foi compilado com o Go 1.27.0, e o Trivy marca 4 falhas altas da biblioteca padrão do Go nos binários `age` e `age-keygen`. O `govulncheck -mode=binary` não acha nenhum símbolo vulnerável alcançável neles (o `age` não abre rede, TLS nem certificado X.509). O `.trivyignore.yaml` aceita essas 4, só para esses dois caminhos, com o motivo e o vencimento em 2027-03-15; vencida, a falha volta a reprovar, e a exceção é revista. Decisão de projeto (2026-12-15).
16. **O teste das imagens também confere o Dependabot (ADR-3, RNF-04).** Além dos Dockerfiles, o `tests/test_docker.py` confere que o `dependabot.yml` tem um bloco `docker` por major, na ordem: uma pasta nova sem bloco ficaria com o digest parado. Cada bloco ignora a subida de major, para a pasta `pg17` não virar 18.
17. **O bloco de recuperação é lido por um auxiliar comum (ADR-15).** O `tests/recuperacao.py` extrai o bloco `bash` da seção de recuperação de cada README; o teste dos READMEs e o de ponta a ponta o usam, e o layout não previa esse arquivo.
18. **O README também diz como agendar no Railway e o que não é testado (RF-11, RNF-05).** Além do que a Etapa 4 listava, o início rápido termina no passo de agendamento (a variável `RAILWAY_DOCKERFILE_PATH` e o "Cron Schedule" do Railway, ou outro agendador), e "Escopo e limitações" diz que as credenciais e as travas dos provedores seguem a documentação oficial deles, sem teste no CI, que envia a um S3 local. O `SECURITY.md` ganha, no escopo, a execução que apague ou sobrescreva um objeto do bucket (RF-07).
19. **A prova restaura com um papel sem superusuário (ADR-5, issue #20).** O dump é conteúdo da origem, e a restauração executa parte dele (funções de índices, restrições e visões materializadas); com o superusuário do temporário, esse conteúdo rodaria com mais privilégio do que a prova precisa, no mesmo usuário do sistema que guarda as credenciais. O superusuário `copiafiel` agora só cria o papel `restauracao` (`NOSUPERUSER BYPASSRLS`, para a contagem ver as mesmas linhas que antes numa tabela com `FORCE ROW LEVEL SECURITY`), o banco da prova, dono dele, e as extensões que a origem tem no schema `public`, lidas na sessão do snapshot e criadas com `CASCADE`, com os scripts da imagem, antes de qualquer conteúdo do dump. O servidor sobe sem `PGHOST`, `PGUSER` e `PGDATABASE` no ambiente, para um cliente que rode dentro dele não ter o superusuário como padrão. O `pg_restore` e a contagem conectam com o papel (`--username` e `PGUSER`), a contagem fixa o `search_path` no `pg_catalog` (uma função do dump com o mesmo nome não forja o número), os nomes das extensões só passam com letras, dígitos, `_` e `-`, e o `pg_restore` deixa de fora os comentários (o de uma extensão só o dono muda), as publicações (a de todas as tabelas pede superusuário) e as assinaturas. Medido na imagem `postgres:17-trixie` em 2026-12-16: só com o papel, 25 extensões do contrib faziam a prova falhar, entre elas `pg_stat_statements`, `postgres_fdw` e `dblink`; com as extensões criadas antes, todo o contrib no `public` passa, e falham o gatilho de evento, a extensão não confiável fora do `public` e o servidor do `postgres_fdw`. O papel não reconecta como superusuário pelo `dblink` (a conexão sem senha é recusada a quem não é superusuário) e não roda `COPY ... PROGRAM`.
20. **O `rclone` sobe para a v1.76.1, e o Trivy ganha sete exceções (CI, RF-12, desvio 15).** Em 2026-12-16, o Trivy passou a marcar como corrigidas cinco falhas altas da biblioteca padrão do Go (correção no Go 1.27.5) e duas do `golang.org/x/net` (correção na v0.64.0), além de uma do pacote `shadow` do Debian. O `shadow` sai corrigido em toda construção sem cache, como a do CI, pelo `apt-get upgrade` do `instalar.sh`. O `rclone` v1.76.0 (Go 1.27.3) tinha as cinco do Go com símbolo afetado no binário, inclusive no cliente HTTP do envio; a v1.76.1 (Go 1.27.5) as corrige, mas ainda leva o `x/net` v0.62.0. As exceções, com o vencimento em 2027-03-15 das anteriores, são as cinco do Go no `age` v1.4.0, que segue sem versão nova e que o `govulncheck` v1.10.0 só acha no módulo, sem símbolo afetado no binário, e as duas do `x/net` no `rclone`: a do IDNA gasta CPU só com um nome de host longo e inválido, e o host vem do `S3_ENDPOINT` de quem configura; a dos trailers é do `ReverseProxy`, um servidor, e o backup só usa o `rclone` como cliente.
21. **O Trivy ganha a exceção da CVE-2026-97050 no `age` (CI, RF-12, desvio 20).** Em 2026-12-17, o Trivy passou a marcar a CVE-2026-97050 (GO-2026-7038), uma sexta falha alta da biblioteca padrão do Go corrigida no Go 1.27.5: o `encoding/json` pode gastar memória e CPU desproporcionais ao decodificar uma entrada maliciosa. O `rclone` v1.76.1 já tem o Go 1.27.5; o `age` v1.4.0 segue sem versão nova, e o `govulncheck` v1.11.0 só acha a falha no módulo dos dois binários: o `age` nem importa o `encoding/json`. A exceção tem os mesmos caminhos e o mesmo vencimento, 2027-03-15, das outras do `age`.
22. **A primeira linha do log traz a versão do programa (Log, RF-09, issue #39).** O `copiafiel backup` escreve `[versão] copiafiel X.Y.Z`, o mesmo texto do `--version`, na saída padrão e antes de ler a configuração, para a linha aparecer também numa execução que falha ao lê-la. A tag `pgNN` acompanha a versão mais nova, e sem a linha o log de uma execução antiga não diz que versão rodou. O exemplo da seção "Log" é anterior a ela.

## Notas de implementação

- **Postgres temporário:** o dono é o usuário `copiafiel` (`USUARIO_TEMPORARIO`), e o `PGDATABASE` dele é o banco da prova, `prova` (desvio 8).
- **Processos:** o encerramento espera 5 s entre o pedido de término e o `kill` (o `docker stop` dá 10 s antes do `SIGKILL`), e cada processo guarda as últimas 20 linhas da saída de erro.
- **Etapa 0:** a suíte foi de 93 para 167 testes, em cerca de 2,5 s; 58 sabotagens, todas vermelhas, e os 74 testes novos vistos falhando.
- **Etapa 1:** sem a prova (Etapa 2), o código 0 quer dizer dump, cifra e envio feitos, e o `Resultado` traz só a etapa da falha, o envio, o objeto e os dois tamanhos. A ferramenta que não está no `PATH` (o `OSError` da abertura) falha na etapa em que a execução estava, com o resumo de sempre. O diretório da execução que não sai aparece no log como `[limpeza]`, sem mudar o código de saída. A suíte foi de 167 para 197 testes, em cerca de 2,6 s; 41 sabotagens, todas vermelhas; dos 33 testes novos ou mudados, 32 vistos falhando; o dos bits `0700` só roda em POSIX e não foi sabotado.
- **Etapa 2:** a sessão do snapshot roda `SET client_encoding TO 'UTF8'` antes da transação, para os nomes chegarem em UTF-8 qualquer que seja a codificação do banco. A contagem é um `SELECT count(*)` por tabela, gerado e executado pelo `\gexec`, com cada resposta num array JSON: um nome com `|` ou com quebra de linha não corta a linha. Ficam fora da contagem as tabelas temporárias (`relpersistence = 't'`), que o `pg_dump` não leva e que, de outra sessão, nem podem ser lidas. A sessão fecha logo depois da contagem, antes do envio, porque o snapshot aberto durante o envio seguraria o vacuum da origem. O tratador de sinal levanta a interrupção uma vez só e não faz nada durante a limpeza; os tratadores anteriores voltam no fim da execução. Conferido no `postgres:17-trixie`, com os mesmos argumentos que o código monta: a sessão por pipes responde sem travar, 500 linhas inseridas depois do snapshot não entram no dump nem na contagem, o temporário não abre porta TCP, o `pg_restore` lê o dump da entrada padrão, o banco da prova fica com o locale passado ao `initdb`, e o servidor em segundo plano não segura o pipe da saída de erro do `pg_ctl`. A suíte foi de 197 para 219 testes, em cerca de 3,7 s; 39 sabotagens, todas vermelhas, e os 25 testes novos ou mudados vistos falhando.
- **Etapa 3:** as versões fixadas em 2026-12-15 são o `age` v1.4.0 (sem SHA256SUMS na release: o hash calculado no download bate com o digest do asset na página da release) e o `rclone` v1.76.0, conferido no SHA256SUMS; a v1.76.1 tinha 6 dias, dentro da espera de 7. A imagem base não traz `curl` nem `ca-certificates`: o download usa o `urllib` do `python3` recém-instalado, e o zip do `rclone` abre com o `zipfile` dele. O código já trata o `SIGINT`, que é o `STOPSIGNAL` da imagem oficial, além do `SIGTERM`. O bloco de recuperação usa as variáveis do bucket do backup mais `BACKUP_OBJECT`, `AGE_IDENTITY` e `RESTORE_DATABASE_URL`, e o remote do `rclone` pelas variáveis `RCLONE_CONFIG_BACKUP_*`, com o provedor `Other`. No ponta a ponta, o bloco roda num contêiner da própria imagem (que tem as três ferramentas), com a chave privada pela entrada padrão; o versitygw, como a AWS, recusa a região `auto`, e o teste define a `S3_REGION`. O retrato comparado tem as contagens das duas tabelas e da view materializada e o MD5 dos nomes acentuados, calculado no teste. A imagem tem 852 MB. As quatro majors passaram em execução local (de 17 a 27 s cada) e no Trivy sem achado fora das exceções; um hash sabotado, do `age` e do `rclone`, derrubou a construção. Sabotagens, todas vermelhas: no teste das imagens, uma linha mudada, o `FROM` de outra major, o digest tirado, um bloco do Dependabot a menos; no dos READMEs, o bloco em inglês diferente; e, no ponta a ponta, o `pg_restore` só do schema no README, o nome do objeto com 8 hexadecimais, a recusa da major desligada e o Dockerfile sem `CMD`.
- **Etapa 4:** a credencial mínima e a trava de cada provedor (R2, B2 e AWS) e os passos do Railway foram conferidos nas páginas oficiais em 2026-12-15: o R2 não tem um nível de token só de gravação, e a trava dele prevalece sobre o ciclo de vida; o B2 pede `listAllBucketNames` à chave restrita para a API S3, e a retenção padrão exige o Object Lock ligado na criação do bucket; o Object Lock da AWS exige versionamento. As extensões citadas no README são as 45 do contrib da imagem `postgres:17-trixie`. O log do topo do README é a saída real da imagem pg17 contra um banco de teste com 1,25 milhão de linhas em três tabelas, com código 0. O teste novo das tabelas foi visto falhando com uma linha a menos na tabela de variáveis do `README.en.md`.
