---
feature: Backup cifrado com a restauração provada a cada execução
status: em andamento
date: 2026-12-15
related:
  - 001-fundacao/requirements.md
origin: concepção
---

# 002 — Backup cifrado com a restauração provada

## Contexto e problema

Um projeto pequeno com PostgreSQL costuma confiar no backup do próprio provedor do banco: a cópia fica na mesma conta, e ninguém confere se ela volta. Um backup que nunca foi restaurado não prova nada; o defeito aparece no dia em que ele é necessário.

O Cópia Fiel existe para fechar essa lacuna: uma execução agendada (um cron no Railway, ou qualquer agendador que rode um contêiner) gera o dump, prova que ele restaura, cifra o arquivo e o envia para um armazenamento compatível com S3 de outro provedor (Cloudflare R2, Backblaze B2, AWS S3).

Hoje o pacote `copiafiel/` só tem a linha de comando mínima: `--version` mostra a versão, e sem argumento o comando mostra o uso e sai com código 2. Esta spec entrega o backup em si, o marco `v0.2`, e é acompanhada pela issue [#2](https://github.com/ryanvmorais/copiafiel/issues/2).

## Objetivos

- Um comando, `copiafiel backup`, que numa execução faz o dump, prova a restauração, cifra e envia, e só sai com código 0 quando tudo isso deu certo.
- A prova de restauração em toda execução: o dump volta num Postgres temporário dentro do próprio contêiner, e a contagem de linhas de cada tabela bate com a da origem.
- O dump só sai do contêiner cifrado com o age, e a chave privada nunca é necessária onde o backup roda.
- Uma imagem de contêiner por major do PostgreSQL (16, 17, 18 e 19), cada uma testada de ponta a ponta no CI, da origem até a recuperação com a chave privada.

## Não-objetivos

- Publicar as imagens num registro ou oferecer um template do Railway: nesta spec, as imagens são construídas e testadas no CI.
- Um comando de recuperação: recuperar é um procedimento documentado, executado na máquina de quem tem a chave privada (RF-11).
- Apagar backups antigos: a retenção fica com a regra de ciclo de vida do próprio bucket.
- Notificar por e-mail, chat ou webhook: o agendador já mostra a execução que saiu com falha.
- Relatório em arquivo ou em JSON: o resultado vai para o log.
- Recuperação a um instante qualquer (PITR, arquivamento de WAL).
- Papéis e permissões globais do servidor (`pg_dumpall --globals-only`), arquivos e volumes fora do banco.
- Rodar fora do contêiner: as ferramentas externas e as versões delas vêm da imagem.

## Personas

- **Quem mantém um projeto com Postgres:** como responsável pelo banco de um projeto, quero um backup diário fora do provedor, cifrado e com a restauração provada, para saber, antes do incidente, que a cópia volta.
- **Quem recupera o banco:** como pessoa que precisa restaurar depois de um incidente, quero um procedimento curto e testado, com a chave privada só na minha máquina, para recuperar o banco sem improviso.

## Requisitos funcionais

### Execução e configuração

### RF-01 — Rodar o backup com um subcomando

- **Given** a configuração completa nas variáveis de ambiente
  **When** a pessoa roda `copiafiel backup`
  **Then** o comando faz o dump, a prova de restauração, a cifra e o envio, nessa ordem, e sai com código 0.
- **Given** nenhum argumento
  **When** a pessoa roda `copiafiel`
  **Then** o comando mostra o uso e sai com código 2, sem conectar ao banco nem ao armazenamento.
- **Given** um subcomando ou uma opção desconhecida
  **When** a pessoa roda o comando
  **Then** ele mostra o uso e sai com código 2.

### RF-02 — Ler a configuração só das variáveis de ambiente

- **Given** a URL do banco, as credenciais do armazenamento, o destino no bucket e as chaves públicas do age definidos em variáveis de ambiente
  **When** a pessoa roda `copiafiel backup`
  **Then** o comando usa esses valores, e nenhum deles é aceito como argumento da linha de comando.
- **Given** uma variável obrigatória ausente ou vazia
  **When** a pessoa roda `copiafiel backup`
  **Then** o comando sai com falha antes de conectar ao banco, e a mensagem nomeia cada variável que falta, sem mostrar o valor de nenhuma.

### RF-03 — Recusar o servidor de outra major

- **Given** um servidor cuja major é diferente da major do `pg_dump` da imagem
  **When** a pessoa roda `copiafiel backup`
  **Then** o comando sai com falha antes do dump, nada é enviado, e a mensagem diz a major do servidor, a da imagem e que é preciso usar a imagem da major do servidor.

### Dump e prova de restauração

### RF-04 — Gerar o dump do banco da URL

- **Given** um banco com dados em mais de um schema
  **When** o backup roda
  **Then** o dump tem o banco inteiro da URL, todos os schemas, no formato custom do `pg_dump`, sem os papéis nem as permissões globais do servidor.

### RF-05 — Provar a restauração em toda execução

- **Given** um dump gerado
  **When** o backup roda
  **Then** o dump é restaurado num Postgres temporário dentro do contêiner, acessível só por socket local, com a restauração parando no primeiro erro.
- **Given** a restauração terminada sem erro
  **When** a prova compara as contagens
  **Then** o número de linhas de cada tabela restaurada é igual ao da origem, contado no mesmo snapshot em que o dump foi feito, e a prova passa.
- **Given** um erro na restauração ou uma tabela com contagem diferente
  **When** a prova termina
  **Then** o log nomeia o erro ou cada tabela divergente com as duas contagens, e o backup segue para a cifra e o envio (RF-07) e termina com falha.

### Cifra e envio

### RF-06 — Cifrar com uma ou mais chaves públicas do age

- **Given** uma ou mais chaves públicas do age configuradas
  **When** o backup cifra o dump
  **Then** o arquivo cifrado abre com a chave privada de qualquer uma delas, e o comando não lê nem pede chave privada.
- **Given** uma chave pública malformada
  **When** a pessoa roda `copiafiel backup`
  **Then** o comando sai com falha antes de conectar ao banco, e a mensagem aponta a variável com a chave inválida.

### RF-07 — Enviar o arquivo cifrado ao armazenamento

- **Given** a prova de restauração passou
  **When** o backup envia
  **Then** o arquivo cifrado chega ao bucket com um nome único por execução, que traz a data e a hora em UTC, e o comando sai com código 0.
- **Given** a prova de restauração falhou
  **When** o backup envia
  **Then** o arquivo cifrado chega ao bucket mesmo assim, o log diz que a prova falhou e que o arquivo foi enviado, e o comando sai com falha.
- **Given** o envio falhou
  **When** o backup termina
  **Then** o comando sai com falha, e o log diz que o arquivo não chegou ao bucket.
- **Given** backups anteriores no bucket
  **When** o backup envia
  **Then** nenhum objeto que já existia é apagado ou sobrescrito.

### RF-08 — Não deixar o dump em claro no contêiner

- **Given** qualquer desfecho da execução (sucesso, falha em qualquer etapa ou interrupção pelo sinal de término do agendador)
  **When** o comando termina
  **Then** nenhum arquivo do dump em claro, nenhum diretório de dados do Postgres temporário e nenhum arquivo temporário da execução continua no contêiner.

### Log e segredos

### RF-09 — Registrar o resultado com totais

- **Given** uma execução com sucesso
  **When** o comando termina
  **Then** o log traz o número de tabelas, o total de linhas, o tamanho do dump, o tamanho do arquivo cifrado, o nome do objeto enviado e a duração.
- **Given** uma execução com falha
  **When** o comando termina
  **Then** o log diz em que etapa a execução falhou e se algum arquivo chegou ao bucket.

### RF-10 — Nunca expor um segredo

- **Given** uma URL do banco com senha e as chaves de acesso do armazenamento
  **When** o comando roda, com sucesso ou com falha em qualquer etapa (inclusive um erro vindo do `pg_dump`, do `pg_restore`, do `age` ou do `rclone`)
  **Then** nem a senha nem as chaves aparecem no log, numa mensagem de erro, num arquivo ou na linha de comando dos processos que ele abre.

### Recuperação e imagens

### RF-11 — Documentar a recuperação e provar o roteiro

- **Given** um objeto cifrado no bucket e a chave privada na máquina de quem recupera
  **When** a pessoa segue o procedimento do README (baixar o objeto, decifrar com o `age` e restaurar com o `pg_restore`)
  **Then** o banco restaurado tem as mesmas tabelas e as mesmas contagens de linhas da origem, e o teste de ponta a ponta executa exatamente esse roteiro.

### RF-12 — Uma imagem por major do PostgreSQL

- **Given** cada major suportada (16, 17, 18 e 19)
  **When** o CI constrói a imagem dela
  **Then** a imagem tem o `pg_dump` e o `pg_restore` dessa major, o `age`, o `rclone` e o `python3`, e roda o `copiafiel backup` de ponta a ponta.

### Testes

### RF-13 — Suíte de testes sem rede e ponta a ponta por major

- **Given** a suíte unitária
  **When** ela roda
  **Then** cobre os RF-01 a RF-10, inclusive cada caminho de falha e a ausência de segredo no log e nas mensagens, com as ferramentas externas simuladas, sem rede e sem espera real.
- **Given** o teste de ponta a ponta
  **When** ele roda no CI para cada major
  **Then** sobe um Postgres de origem com dados conhecidos e um armazenamento S3 local, roda a imagem, confere que o objeto no bucket está cifrado e executa a recuperação do RF-11 com a chave privada, tudo sem sair da rede local do Docker.

## Requisitos não funcionais

### RNF-01 — Só a biblioteca padrão

O pacote `copiafiel/` não tem dependência de runtime fora da biblioteca padrão do Python. O `pg_dump`, o `pg_restore`, o `age` e o `rclone` são chamados por `subprocess`, sempre com uma lista de argumentos e sem shell. Critério: a seção `[project] dependencies` do `pyproject.toml` continua vazia, e nenhuma chamada de `subprocess` usa `shell=True`.

### RNF-02 — Python 3.13 ou mais novo

O pacote roda no `python3` do Debian 13, a base das imagens oficiais do Postgres. Critério: o CI roda a suíte na 3.13, na 3.14 e na 3.15.

### RNF-03 — Código de saída honesto

O comando sai com código 0 só quando o dump, a prova de restauração, a cifra e o envio deram certo. Qualquer outro desfecho sai com um código diferente de 0, para que o agendador mostre a execução como falha. Critério: a suíte unitária confere o código de saída de cada caminho de falha.

### RNF-04 — Ferramentas conferidas na construção

A imagem base é fixada por digest, e o `age` e o `rclone` baixados na construção da imagem têm o hash conferido. Critério: um hash diferente do esperado faz a construção da imagem falhar.

### RNF-05 — Espaço temporário documentado

A prova de restauração ocupa disco no contêiner, na ordem do tamanho do banco restaurado somado ao do dump. Critério: o README diz quanto espaço temporário uma execução pede, em função do tamanho do banco, e a execução que fica sem espaço sai com falha (RNF-03).

## Perguntas em aberto

Nenhuma.

## Decisões resolvidas

Decisões de projeto de 2026-12-15, na revisão dos requisitos:

1. **Escopo do marco `v0.2`:** o programa e as quatro imagens, testadas de ponta a ponta no CI. Publicar as imagens e o template do Railway ficam fora desta spec, porque a promessa do produto (a restauração provada) precisa estar de pé antes de qualquer distribuição.
2. **A prova falhou, o arquivo sobe mesmo assim:** o arquivo cifrado é enviado e a execução termina com falha. A cópia pode ser a única recente, e um dump que restaura com erro ainda vale mais do que nenhum; a falha avisa que ele precisa de atenção.
3. **Contagem por tabela no mesmo snapshot:** a origem é contada no snapshot exportado em que o dump foi feito, para que uma escrita durante o backup não produza uma divergência falsa.
4. **Só o log, com totais:** sem relatório em arquivo nem notificação, porque o agendador já mostra a execução que falhou e guarda o log.
5. **Subcomando `backup` e configuração só por variável de ambiente:** `copiafiel` sem argumento continua saindo com 2, e a senha nunca aparece na lista de processos nem no histórico do agendador.
6. **A prova não tem interruptor:** nenhuma variável desliga a restauração no Postgres temporário, porque ela é a promessa do produto; falta de disco aparece como falha (RNF-05) e o arquivo cifrado sobe mesmo assim (decisão 2).
7. **Sem comando de recuperação:** recuperar é um procedimento documentado e testado (RF-11), porque roda na máquina de quem tem a chave privada, fora do contêiner do backup.
8. **Uma ou mais chaves públicas:** o age aceita vários destinatários, e uma segunda chave, guardada offline, protege contra a perda da primeira.
9. **Só o banco da URL, sem os globais:** os papéis e as permissões globais exigem um superusuário, que os bancos gerenciados não costumam dar; o README registra esse limite.
