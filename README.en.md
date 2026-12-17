# <img align="absmiddle" alt="Cópia Fiel logo: a mold and the piece that fits into it" src="docs/images/copiafiel-postgres-backup-title-logo.svg" width="40"> Cópia Fiel

[Português (Brasil)](README.md) · **English**

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
[![CI](https://img.shields.io/github/actions/workflow/status/ryanvmorais/copiafiel/ci.yml?label=CI&logo=githubactions&logoColor=white)](https://github.com/ryanvmorais/copiafiel/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/ryanvmorais/copiafiel?logo=github&logoColor=white)](https://github.com/ryanvmorais/copiafiel/releases)
[![Image](https://img.shields.io/badge/ghcr.io-copiafiel-2496ED?logo=docker&logoColor=white)](https://github.com/ryanvmorais/copiafiel/pkgs/container/copiafiel)
![license](https://img.shields.io/badge/license-Apache%202.0-blue?logo=apache&logoColor=white)

**Cópia Fiel ("faithful copy", in Portuguese) backs up a Railway Postgres database to Cloudflare R2, or to any other S3-compatible storage: encrypted with age, with the restore proven on every run.**

**Install:** on Railway, the **Deploy on Railway** button in the [quick start](#quick-start) deploys the backup into the database's project; with another scheduler, `docker pull ghcr.io/ryanvmorais/copiafiel:pg17`, with your database's major in place of 17.

![Cópia Fiel: a terminal runs the pg17 image with docker run, the log shows the proof with 3 tables and 1,540 rows matching the source, and the recovery with rclone, age and pg_restore ends with a count of 1540 in the restored copy](docs/images/copiafiel-postgres-backup-restore-terminal-demo.svg)

_A real run of the pg17 image against the end-to-end test database (3 tables, 1,540 rows): the backup, one line per step (the log is in Portuguese), then this README's [recovery](#recover-a-backup), with the sum of the counts in the restored copy._

The backup your database provider takes lives in the same account as the database, and almost nobody checks that it comes back. A dump can come out truncated, depend on an extension the new server lacks, or stop halfway for lack of disk, and the defect only shows up on the day of the incident, when the copy is the only way out. Testing the restore by hand, every week, is the kind of chore nobody keeps up.

It is made for whoever maintains a project with PostgreSQL, on Railway or anywhere that runs a scheduled container, and wants a daily copy outside the provider, readable only by whoever holds the key and already proven to come back.

> **Status:** stable since `1.0.0`. The variables, the exit codes, the object name and the image tags only change incompatibly in a major release, as the [stability contract](docs/estabilidade.md) says (in Portuguese).

## What it does

On every run, Cópia Fiel answers one question: **if the database vanished now, would this copy bring it back?** It takes the dump, restores that dump into a temporary Postgres inside the container itself, compares the counts, and only then calls the run a success.

| What can go wrong | How it catches it |
| --- | --- |
| The dump does not restore | Restores every dump into a temporary Postgres, stopping at the first error |
| Part of the data is missing | Compares the rows of each table with the source's, counted in the same snapshot as the dump |
| The dump is from another major | Checks the server's major before the dump and refuses a different one, naming the image to use |
| The bucket leaks | Encrypts with the age public key; the private key never goes into the container |
| Someone with the credential deletes the backups | Never reads or deletes the bucket: writes with a unique name, and the bucket lock prevents deletion |
| A password shows up in the log | Masks the password and the keys throughout the log, including the tools' errors |
| The plaintext dump stays on disk | The dump goes by pipe to age and to the restore, and the run's directory is deleted at the end, even on failure or when the scheduler interrupts it |

### What you can rely on

- **Only exit code 0 is a good backup.** The dump, the proof, the encryption and the upload all succeeded; any other outcome exits with another code, and the scheduler shows the failure.
- **The proof fails, the copy goes up anyway.** A dump that restores with an error is still worth more than none: the encrypted file goes to the bucket, and the run exits with code 3.
- **Nothing leaves the container in plaintext.** The dump only leaves the container encrypted, and the private key is never needed where it runs.
- **No old backup is touched.** The program only writes new objects, with the date, the time and a random suffix in the name.
- **The recovery steps run in CI.** Each major's end-to-end test runs the [recovery](#recover-a-backup) block of the README.

## Security: minimum credential and bucket lock

The container holds the bucket credential, and whoever steals it may try to delete the backups. Two measures close that door: the credential with the least permission the provider offers, and the **bucket lock**, which prevents deleting and overwriting objects for the retention period, whatever the credential. Cópia Fiel never reads, lists or deletes the bucket, so it works with both.

| Provider | Minimum credential | Bucket lock |
| --- | --- | --- |
| Cloudflare R2 | R2 API token with the Object Read & Write permission, scoped to the backup bucket (R2 has no write-only level); the secret key is the Secret Access Key, 64 characters long, not the Token value | Bucket lock: in the bucket's **Settings**, a rule under **Bucket lock rules** with retention by age; it takes precedence over lifecycle rules |
| Backblaze B2 | Application key restricted to the bucket, with Write Only access (`writeFiles`) and the option to list bucket names, which B2 asks for the S3 API | Object Lock with default retention on the bucket; for default retention, enable Object Lock when creating the bucket |
| AWS S3 | IAM user with only `s3:PutObject` on `arn:aws:s3:::<bucket>/*` | Object Lock with default retention, which requires bucket versioning; governance mode already stops the backup credential, and compliance does not yield even to the root account |

Pair the lock with a lifecycle rule that deletes objects after the period: the lock keeps anyone from deleting them earlier, and the rule keeps the cost under control. Cópia Fiel does not delete old backups.

## Quick start

1. **Generate the age key pair** on the machine of whoever will recover, and keep the private key off the server (in a password manager and an offline copy). The command shows the public key, `age1...`:

   ```bash
   age-keygen -o copiafiel.key
   ```

2. **Create the bucket, the lock and the credential** at your provider, following the [table above](#security-minimum-credential-and-bucket-lock).

Then choose where to schedule it: the Railway template, a fork built on Railway or another scheduler.

### On Railway, with the template

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/copia-fiel?utm_medium=integration&utm_source=button&utm_campaign=copiafiel)

Without cloning the repository or installing Docker:

1. **Deploy the template into the database's project.** On the button above, pick the project that has the PostgreSQL under **Deploy to**; on the project canvas, the same template is under **+ New → Template**, named Cópia Fiel.
2. **Fill in the form.** In `DATABASE_URL`, write the reference `${{Postgres.DATABASE_URL}}`, with the database service's name in place of `Postgres` if it has another one; the other variables are those in the [table](#environment-variables). The schedule comes filled in: `0 3 * * *`, every day at 3 a.m., in UTC.
3. **Run it once and check the log.** Trigger an off-schedule run with **Run now** on the **Cron Runs** tab of the `copiafiel` service, or with `railway cron run --service copiafiel`. The log ends with `[resumo] backup concluído`, and the object shows up in the bucket.

The service starts with the image `ghcr.io/ryanvmorais/copiafiel:pg18`, the PostgreSQL major that Railway's database menu creates, and with image auto updates: when a new release comes out, `pg18` points to it, and Railway redeploys the service. To know which release ran, compare the image digest in the Railway deployment with the tags' on the [package page](https://github.com/ryanvmorais/copiafiel/pkgs/container/copiafiel). A scheduled service has no restart policy on Railway: a run that fails waits for the next one, and if a run is still going when the next one is due, Railway skips the next one.

**Database on another major.** The major is the first number of `SHOW server_version;`. If it is not 18, the first run fails before the dump and names the right image: change the service's image under **Settings → Source** to the database's major, such as `ghcr.io/ryanvmorais/copiafiel:pg17` (there are `pg16`, `pg17`, `pg18` and `pg19`).

**Pinned release.** Each release also has a tag that never changes content, such as `1.0.1-pg18`. To pin one, change the service's image to it under **Settings → Source** and turn off auto updates under **Configure Auto Updates**: fixes only arrive when you change the tag by hand.

### On Railway, from a fork

To build your own image from the code: create a Railway service from your fork of this repository, set the variable `RAILWAY_DOCKERFILE_PATH=docker/pg17/Dockerfile`, with your database's major, and the backup variables (the database URL by reference, `DATABASE_URL=${{Postgres.DATABASE_URL}}`), and write the schedule under **Settings**, in **Cron Schedule**, in UTC: `0 3 * * *` runs every day at 3 a.m. An image built this way does not carry the provenance attestation of the published images.

### With another scheduler

1. **Pull the image for your database's major.** The major is the first number of `SHOW server_version;` (16, 17, 18 or 19). The `pg17` tag points to the newest Cópia Fiel release for 17, even when it is a new major; `1.0.1-pg17` pins this release and never changes content, so you choose when to upgrade:

   ```bash
   docker pull ghcr.io/ryanvmorais/copiafiel:pg17
   ```

   Since `1.0.1`, each image carries a provenance attestation, which ties the digest to the workflow and the commit of this repository that built it, and an SBOM. To check the provenance with the [GitHub CLI](https://cli.github.com/), already signed in (`gh auth login`):

   ```bash
   gh attestation verify oci://ghcr.io/ryanvmorais/copiafiel:pg17 --repo ryanvmorais/copiafiel
   ```

2. **Fill in the variables** from [.env.example](.env.example), which lists all eight, with sample values:

   ```bash
   curl -fsSL -o .env https://raw.githubusercontent.com/ryanvmorais/copiafiel/main/.env.example
   ```

3. **Run it once and check the log.** The run ends with `[resumo] backup concluído` and exit code 0, and the object shows up in the bucket:

   ```bash
   docker run --rm --env-file .env ghcr.io/ryanvmorais/copiafiel:pg17
   ```

4. **Schedule** the same command in your scheduler, with the same variables.

## Reference

The variables, the object name and the exit codes in this section are part of the versioning contract: they only change in an incompatible way in a major version, as [docs/estabilidade.md](docs/estabilidade.md) describes (in Portuguese).

### Environment variables

Configuration comes only from environment variables, never from arguments, so the password does not appear in the process list or in the scheduler's history. A missing required variable makes the run fail before connecting to the database, naming the variable, never the value.

| Variable | Required | What it holds |
| --- | --- | --- |
| `DATABASE_URL` | yes | The source database URL, such as `postgresql://user:password@host:5432/database?sslmode=require` |
| `AGE_RECIPIENTS` | yes | One or more age public keys, `age1...`, separated by spaces, commas or line breaks |
| `S3_ENDPOINT` | yes | The S3 endpoint: `https://<account>.r2.cloudflarestorage.com` (R2), `https://s3.<region>.backblazeb2.com` (B2), `https://s3.<region>.amazonaws.com` (AWS) |
| `S3_BUCKET` | yes | The bucket name |
| `S3_ACCESS_KEY_ID` | yes | The credential's access key |
| `S3_SECRET_ACCESS_KEY` | yes | The credential's secret key |
| `S3_PREFIX` | no | A folder in the bucket, ending in `/`, such as `production/`; it goes into the name as given, and is empty by default |
| `S3_REGION` | no | The bucket's region; `auto` by default, R2's value. B2 and AWS need the real region |

A second public key in `AGE_RECIPIENTS`, with its private key kept offline, guards against losing the first one: the file opens with either. `DATABASE_URL` accepts libpq connection parameters, such as `sslmode`, `sslrootcert` and `connect_timeout`; an unknown parameter makes the run fail instead of silently changing the connection.

### Object name

```text
<S3_PREFIX><database>/<YYYY-MM-DDTHH-MM-SSZ>-<6 hex>.pg<NN>.dump.age
production/railway/2026-12-15T03-00-07Z-4f1a9c.pg17.dump.age
```

The date and time are in UTC, and the six random hexadecimal characters make two runs in the same second produce different names. In the database name, every character outside `A-Z`, `a-z`, `0-9`, `_`, `.` and `-` becomes `_`: the database `vendas çã` goes in the folder `vendas___`.

### Exit codes

| Code | When |
| --- | --- |
| 0 | The dump, the proof, the encryption and the upload succeeded |
| 1 | Failed without uploading a file: configuration, major, dump, encryption, upload or interruption. On an interruption during the upload, the file may have reached the bucket, and the log says so |
| 2 | Wrong command-line usage, including no subcommand |
| 3 | The encrypted file was uploaded, but the restore proof failed |

The log says at which step the run failed and whether any file reached the bucket. When the proof fails, the `pg_restore` error goes to the log with the password and the keys masked, and it may carry a piece of the data, such as the row that did not restore.

### Disk space and time

The plaintext dump never touches the disk: it goes by pipe to `age` and to the restore. What takes space, in the temporary directory (the one in `TMPDIR`, `/tmp` by default), is the encrypted file, the size of the dump, which the custom format already compresses, and the temporary Postgres data directory, which takes about the size of the restored database. To estimate, run on the source:

```sql
SELECT pg_size_pretty(pg_database_size(current_database()));
```

and leave at least twice that value free, plus 1 GB for the temporary Postgres WAL. Out of space, the proof fails, and the run exits with code 3 if the encrypted file reached the bucket, or with 1 if it did not. On Railway, a service's ephemeral disk goes up to 100 GB.

The proof restores the whole database on every run, and the dump moves at the restore's pace; the count reads each source table once. Schedule it outside peak hours.

```text
[versão] copiafiel 1.0.1
[origem] servidor 17.12, imagem pg17, banco railway
[dump] 5.462.890 bytes em 3 s
[prova] 3 tabelas, 1.250.000 linhas, contagens iguais à origem
[envio] railway/2026-12-17T14-55-19Z-47d06e.pg17.dump.age, 5.465.877 bytes
[resumo] backup concluído em 4 s
```

_Real output of the pg17 image against a test database larger than the one in the demo at the top, with 1.25 million rows in three tables (the log is in Portuguese): the dump, the proof, the encryption and the upload in 4 s._

### Extensions

The image carries the extensions of the official PostgreSQL package (contrib), such as `pg_trgm`, `pgcrypto`, `hstore`, `citext`, `uuid-ossp`, `postgres_fdw` and `pg_stat_statements`.

The proof restores and counts with a role that is not a superuser: what the dump runs during the restore stays inside the temporary database. Before it, the superuser of the temporary Postgres creates the extensions the source has in the `public` schema, with the image's own scripts. Comments and publications are left out of the proof, because they hold no data; the uploaded file carries everything.

The proof fails with code 3, and the log names the error, when the database uses an extension from outside the image, such as PostGIS or pgvector, an extension only a superuser creates outside the `public` schema, a `postgres_fdw` server or another object only a superuser creates outside an extension, such as an event trigger, a C function or an operator class. The encrypted file still reaches the bucket.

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

## Cópia Fiel and other tools

| | Cópia Fiel | [Railway template](https://github.com/railwayapp-templates/postgres-s3-backups) | [postgres-backup-s3](https://github.com/eeshugerman/postgres-backup-s3) | [railway-postgres-backups](https://github.com/Kjudeh/railway-postgres-backups) |
| --- | --- | --- | --- | --- |
| Restore proof | Restores every dump into a temporary Postgres, inside the container itself, stopping at the first error, and compares the rows of each table with the source's | Does not restore; only checks that the compressed file is not empty | Does not restore; ships a script to restore by hand | A separate service restores the latest backup once a day, by default, without stopping on SQL errors, and checks the number of tables, without comparing with the source |
| Encryption | Always, with the age public key; the private key never goes to the server | None | Optional, with GPG and a passphrase: the same passphrase encrypts and decrypts | Optional, with openssl and a passphrase; the verification does not check the encrypted files |
| Old backups | Never reads, lists or deletes the bucket: the credential only writes | Does not delete: the credential only uploads | Deletes the ones older than `BACKUP_KEEP_DAYS`, if set: the credential lists and deletes | Deletes the ones older than 7 days, by default: the credential lists and deletes |
| Postgres major | One image per major (16 to 19); checks the server's and refuses a different one | Client 16 by default, changeable at build time; does not check the server | One image per major (12 to 16); does not check the server | Client 18, fixed; does not check the server |
| Status | Active | Archived | Archived | Active |

_Comparison checked against each project's README and code in December 2026._

Use railway-postgres-backups if you want built-in retention and webhook alerts, with the verification in a separate service. For a Postgres older than 16, postgres-backup-s3 has images for 12 to 15, but it is archived. What Cópia Fiel does not do is in [Scope and limitations](#scope-and-limitations).

## Scope and limitations

Cópia Fiel does one thing: the logical dump of a database, proven and encrypted. For each limit, what to do.

- **The server's global roles and permissions are not included.** The dump holds the whole database of the URL, every schema, but not the roles, which require a superuser that managed databases rarely grant; the proof restores without owners or privileges. _Instead:_ keep the creation of the roles in a versioned script of your project.
- **One image per major.** The image's `pg_dump` only backs up a server of the same major. _Instead:_ when you upgrade the database's major, switch the service's image.
- **`linux/amd64` only.** The installed `age` and `rclone` are for that architecture. _Instead:_ on an Apple Silicon Mac, pass `--platform linux/amd64` to `docker pull` and `docker run`, which run the image emulated.
- **No point-in-time recovery.** It is one dump per run, with no WAL archiving (PITR). _Instead:_ schedule it as often as the loss you accept, or use your database provider's PITR.
- **No retention or notifications of its own.** _Instead:_ the bucket's lifecycle rule deletes the old ones, and the scheduler shows the run that failed.
- **The providers are not tested in CI.** The end-to-end test uploads to a local S3 (versitygw), and the credentials and locks in the table follow each provider's official documentation. _Instead:_ make one backup with the [quick start](#quick-start) and [recover](#recover-a-backup) it once against your bucket.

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

# Build the image for one major (16 to 19)
docker build -f docker/pg17/Dockerfile -t copiafiel:pg17 .

# Run that image's end-to-end test (needs Docker)
COPIAFIEL_PONTA_A_PONTA=1 COPIAFIEL_MAJOR=17 uv run pytest tests/ponta_a_ponta
```

Each technology in the stack, and why it was chosen, is in [docs/stack.md](docs/stack.md). Anything non-trivial is specified in [specs/](specs/) before it is built. The code and documentation are in Portuguese.

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability in Cópia Fiel itself, use the private channel described in [SECURITY.md](SECURITY.md), never a public issue.

## License

[Apache-2.0](LICENSE).
