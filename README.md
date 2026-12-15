# 🗄️ Cópia Fiel

**Português (Brasil)** · [English](README.en.md)

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
[![CI](https://img.shields.io/github/actions/workflow/status/ryanvmorais/copiafiel/ci.yml?label=CI&logo=githubactions&logoColor=white)](https://github.com/ryanvmorais/copiafiel/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-Apache%202.0-blue?logo=apache&logoColor=white)

**O Cópia Fiel faz o backup do Postgres do Railway para o Cloudflare R2, ou para outro armazenamento compatível com S3: cifrado com age e com a restauração provada a cada execução.**

> **Status:** em construção. O repositório tem a fundação do projeto, e a imagem ainda não foi publicada. O primeiro lançamento será a `1.0.0`.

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
```

Cada tecnologia da stack, e o motivo da escolha, está em [docs/stack.md](docs/stack.md). O que não é trivial é especificado em [specs/](specs/) antes de ser construído. O código e a documentação são em português.

Contribuições são bem-vindas: veja o [CONTRIBUTING.md](CONTRIBUTING.md). Para relatar uma vulnerabilidade no próprio Cópia Fiel, use o canal privado descrito no [SECURITY.md](SECURITY.md), nunca uma issue pública.

## Licença

[Apache-2.0](LICENSE).
