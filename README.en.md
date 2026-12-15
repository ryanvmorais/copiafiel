# 🗄️ Cópia Fiel

[Português (Brasil)](README.md) · **English**

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
[![CI](https://img.shields.io/github/actions/workflow/status/ryanvmorais/copiafiel/ci.yml?label=CI&logo=githubactions&logoColor=white)](https://github.com/ryanvmorais/copiafiel/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-Apache%202.0-blue?logo=apache&logoColor=white)

**Cópia Fiel ("faithful copy", in Portuguese) backs up a Railway Postgres database to Cloudflare R2, or to any other S3-compatible storage: encrypted with age, with the restore proven on every run.**

> **Status:** under construction. The repository holds the project foundation, and the image has not been published yet. The first release will be `1.0.0`.

## Recover a backup

Recovery runs on the machine of whoever holds the age private key, with `rclone`, `age` and `pg_restore` installed. `pg_restore` is from the backup's major, which the object name carries (`.pg17.dump.age` is from 17), or from a newer one, and the target database exists and is empty. Set the bucket variables, with the same values as the backup (`S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` and, if the provider requires it, `S3_REGION`), plus these:

| Variable | What it holds |
| --- | --- |
| `BACKUP_OBJECT` | the object name in the bucket, such as `railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age` |
| `AGE_IDENTITY` | the path to the file with the age private key |
| `RESTORE_DATABASE_URL` | the URL of the empty database that receives the backup |

Then run, in bash:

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

The downloaded file stays encrypted, and the decrypted dump goes from `age` to `pg_restore` through a pipe, without touching the disk. CI runs this same block, read from the Portuguese README, on every change: the end-to-end test restores the backup the image has just made and compares the row counts and the text with the source's.

## Development

The project uses Python 3.13 or newer and [uv](https://docs.astral.sh/uv/), with no runtime dependencies. The quality gate runs before each commit through a versioned hook:

```bash
# Create the environment from uv.lock
uv sync

# Enable the pre-commit hook once per clone
git config core.hooksPath .githooks

# Lint (the hook and CI run the same four steps, in this order)
uv run ruff check .

# Check formatting
uv run ruff format --check .

# Check types (strict mode)
uv run mypy

# Run the tests with coverage
uv run pytest --cov
```

Each technology in the stack, and why it was chosen, is in [docs/stack.md](docs/stack.md). Anything non-trivial is specified in [specs/](specs/) before it is built. The code and documentation are in Portuguese.

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability in Cópia Fiel itself, use the private channel described in [SECURITY.md](SECURITY.md), never a public issue.

## License

[Apache-2.0](LICENSE).
