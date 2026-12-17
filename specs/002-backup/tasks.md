---
feature: Backup cifrado com a restauração provada a cada execução
status: concluído
date: 2026-12-15
related:
  - 002-backup/requirements.md
  - 002-backup/design.md
origin: concepção
---

# 002 — Backup cifrado com a restauração provada — Tarefas

Cada etapa é um pull request. Todo teste novo é visto falhando uma vez pela sabotagem da linha que ele guarda, e o pull request registra a sabotagem. O portão de qualidade de cada etapa é:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest --cov
```

## Etapa 0 — Fronteira de processos e configuração

Bloqueada por: nenhuma.

Entrega de ponta a ponta: `copiafiel backup` sem as variáveis sai com falha nomeando cada uma que falta, sem mostrar valor.

- [x] `copiafiel/processos.py`: abrir processo com lista de argumentos e ambiente dado, ler a saída de erro numa thread, encerrar (`terminate`, depois `kill`) e manter a lista dos vivos; único módulo que importa o `subprocess`. — RNF-01, ADR-1, ADR-11
- [x] `tests/falsos.py`: fixture de processos falsos programáveis (saída, saída de erro, código, bytes de entrada recebidos, argumentos e ambiente registrados). — ADR-11
- [x] `copiafiel/configuracao.py`: ler as oito variáveis, juntar as ausentes numa mensagem, decompor a `DATABASE_URL` (com a senha decodificada), separar as chaves de `AGE_RECIPIENTS`, deduzir o provedor do endpoint e montar o ambiente de cada processo a partir do ambiente mínimo; `Configuracao.segredos()`. — RF-02, ADR-9
- [x] `copiafiel/registro.py`: linhas `[etapa] mensagem`, falha na saída de erro, máscara dos segredos e da senha percent-codificada. — RF-09, RF-10
- [x] `copiafiel/__main__.py`: subcomando `backup`; uso e código 2 sem argumento e com subcomando desconhecido. — RF-01, RNF-03
- [x] `tests/test_configuracao.py` e `tests/test_comando.py`: cada variável ausente, todas juntas, URL malformada, senha com caracteres codificados, provedor `Cloudflare` e `Other`, ambiente de cada processo sem os segredos que ele não usa (controle positivo: a senha no ambiente da origem); a máscara no log. — RF-01, RF-02, RF-10
- [x] Portão de qualidade. — 167 passed; ruff, ruff format e mypy verdes

## Etapa 1 — Dump cifrado e enviado

Bloqueada por: Etapa 0.

Entrega de ponta a ponta: com processos falsos, `copiafiel backup` confere a major, gera o dump, cifra, envia com o nome único e sai com 0, ou com 1 na falha de qualquer etapa, sem deixar arquivo para trás.

- [x] `copiafiel/origem.py`: conferência da major (`SHOW server_version_num` contra `pg_dump --version`) com a mensagem que nomeia `copiafiel:pgNN`. — RF-03, ADR-4
- [x] `copiafiel/origem.py`: `pg_dump --format=custom` do banco da URL, sem os globais. — RF-04
- [x] `copiafiel/backup.py` (validação das chaves): cifrar uma entrada vazia com as chaves de `AGE_RECIPIENTS` antes de conectar ao banco; erro aponta a posição da chave. — RF-06, ADR-13
- [x] `copiafiel/envio.py`: nome do objeto (`<prefixo><banco>/<data>-<6 hex>.pgNN.dump.age`, com o filtro do nome do banco) e `rclone copyto` com `--s3-no-check-bucket`, `--no-check-dest` e `--s3-no-head`. — RF-07, ADR-8
- [x] `copiafiel/backup.py`: diretório da execução (`0700`), `pg_dump` ligado ao `age`, envio, log com os totais, `Resultado`, códigos 0 e 1, limpeza no `finally`. — RF-01, RF-07, RF-08, RF-09, RNF-03, ADR-10
- [x] `tests/test_backup.py`: caminho feliz; falha de cada processo (código 1, log com a etapa e "nada enviado"); major diferente antes do dump; chave inválida antes de conectar; nenhum segredo no log nem nos argumentos (controle positivo: a senha no `PGPASSWORD` do `pg_dump` e as chaves no ambiente do `rclone`); diretório vazio depois de cada desfecho (controle positivo: o arquivo cifrado existia na hora do envio); nenhum `delete`, `deletefile`, `purge` nem `sync` (controle positivo: houve `copyto`). — RF-01, RF-03, RF-06, RF-07, RF-08, RF-09, RF-10, RF-13
- [x] Portão de qualidade. — 196 passed, 1 skipped (o 0700, só em POSIX); ruff, ruff format e mypy verdes

## Etapa 2 — Prova de restauração

Bloqueada por: Etapa 1.

Entrega de ponta a ponta: com processos falsos, o dump vai ao mesmo tempo para o `age` e para o `pg_restore` de um Postgres temporário, as contagens são comparadas no snapshot do dump, e a prova que falha envia o arquivo e sai com 3.

- [x] `copiafiel/origem.py`: sessão `psql` do snapshot (`REPEATABLE READ`, `pg_export_snapshot()`, marcador de fim por `\echo`), `pg_dump --snapshot`, contagem das tabelas comuns e leitura da codificação e do locale na mesma transação. — RF-05, ADR-7
- [x] `copiafiel/prova.py`: `initdb` (`trust`), `pg_ctl start` só por socket e sem durabilidade, banco com a codificação e o locale da origem, `pg_restore --exit-on-error --no-owner --no-privileges` pela entrada padrão, contagem e comparação; `pg_ctl stop -m immediate` na limpeza. — RF-05, RF-08, ADR-5
- [x] `copiafiel/backup.py`: cópia em blocos de 1 MiB para o `age` e o `pg_restore`; com o `pg_restore` morto, segue só no `age`; contagem dos bytes; código 3; tratador de `SIGTERM` e `SIGINT` que leva ao `finally`. — RF-05, RF-07, RF-08, ADR-6, ADR-10
- [x] `tests/test_backup.py`: prova que passa; erro na restauração e contagem divergente (código 3, o `age` recebeu o dump inteiro, o log nomeia o erro ou as tabelas com as duas contagens); `SIGTERM` no meio do dump (código 1, processos encerrados, diretório vazio); o ambiente do Postgres temporário sem segredo. — RF-05, RF-07, RF-08, RF-10, RF-13
- [x] Portão de qualidade. — 218 passed, 1 skipped (o 0700, só em POSIX); ruff, ruff format e mypy verdes

## Etapa 3 — Imagens e teste de ponta a ponta

Bloqueada por: Etapa 2.

Entrega de ponta a ponta: no CI, cada uma das quatro imagens faz o backup de um Postgres real para o versitygw, e o roteiro de recuperação do README devolve o banco com as mesmas contagens.

- [x] `docker/instalar.sh`: `python3` do Debian sem recomendações, `age` e `rclone` das releases oficiais com o SHA-256 conferido contra o valor do script; falha em divergência. — RF-12, RNF-02, RNF-04, ADR-2
- [x] `docker/pg16/Dockerfile` a `docker/pg19/Dockerfile` e `.dockerignore`: `FROM postgres:NN-trixie@sha256:...`, o script, o pacote em `/app`, `USER postgres`, `ENTRYPOINT` e `CMD ["backup"]`. — RF-12, ADR-3, ADR-14
- [x] `tests/test_docker.py`: os quatro iguais fora do `FROM`, e cada `FROM` com a major da própria pasta e um digest. — RF-12, ADR-3
- [x] `README.md` e `README.en.md`: a seção "Recuperar um backup", com o bloco executável (`rclone copyto`, `age -d` ligado ao `pg_restore` por pipe); `tests/test_readmes.py`: o bloco idêntico nos dois idiomas. — RF-11, ADR-15
- [x] `tests/ponta_a_ponta/`: a origem com dados conhecidos, o versitygw, as chaves pelo `age-keygen` da imagem, o bucket pelo `rclone` da imagem, o backup com código 0, o objeto com o nome do padrão e o cabeçalho `age-encryption.org/v1`, o bloco do README contra um Postgres novo e as contagens iguais; a major diferente com código 1 e o bucket vazio; contêineres com rótulo, removidos pelo nome. — RF-03, RF-07, RF-11, RF-12, RF-13, ADR-12, ADR-15
- [x] `.github/workflows/ci.yml`: job `Ponta a ponta (pgNN)`, matriz 16 a 19, e o Trivy sobre a imagem construída, reprovando em severidade alta ou crítica com correção; Action por SHA e permissões mínimas. — RF-12, RF-13, RNF-04
- [x] `.github/dependabot.yml`: blocos `docker` de `docker/pg16` a `docker/pg19`, com o `cooldown` de 7 dias. — RNF-04
- [x] Portão de qualidade, zizmor (`GH_TOKEN=$(gh auth token) uvx --exclude-newer "7 days" zizmor .github/workflows`) e o job de ponta a ponta verde nas quatro majors. — 227 passed, 3 skipped (o 0700, só em POSIX, e os 2 do ponta a ponta, fora do job dele); ruff, ruff format e mypy verdes; zizmor sem achados; `Ponta a ponta (pg16)` a `(pg19)` verdes no CI, de 71 a 86 s cada, Trivy incluído

## Etapa 4 — Documentação do backup

Bloqueada por: Etapa 3.

Entrega de ponta a ponta: quem chega ao repositório configura o backup só pelo README, com a credencial mínima e a trava do bucket do seu provedor.

- [x] `README.md` e `README.en.md`: o que o backup faz, as variáveis (tabela), a credencial mínima e a trava do bucket por provedor (R2, B2, AWS), o espaço temporário em função do tamanho do banco, os códigos de saída, as extensões que a imagem traz e o limite dos globais. — RF-07, RF-11, RNF-05, ADR-8
- [x] `.env.example`: as oito variáveis com valores de exemplo que não funcionam. — RF-02
- [x] `tests/test_readmes.py`: as tabelas com o mesmo número de linhas nos dois idiomas, com controle positivo (há tabelas). — RF-13
- [x] `CLAUDE.md`, `docs/stack.md` e `SECURITY.md`: o backup, a imagem por major, as ferramentas e os itens do "Não regredir" sobre cifra, segredos e chave privada. — RNF-01
- [x] `specs/README.md` e os três arquivos desta spec com `status: concluído`, e o `## Desvios` e as `## Notas de implementação` do `design.md` se houver o que pôr. — desvios e notas registrados no `design.md`
- [x] Portão de qualidade. — 228 passed, 3 skipped (o 0700, só em POSIX, e os 2 do ponta a ponta); ruff, ruff format e mypy verdes; zizmor sem achados
