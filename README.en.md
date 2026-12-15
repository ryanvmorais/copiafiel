# 🗄️ Cópia Fiel

[Português (Brasil)](README.md) · **English**

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
[![CI](https://img.shields.io/github/actions/workflow/status/ryanvmorais/copiafiel/ci.yml?label=CI&logo=githubactions&logoColor=white)](https://github.com/ryanvmorais/copiafiel/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-Apache%202.0-blue?logo=apache&logoColor=white)

**Cópia Fiel ("faithful copy", in Portuguese) backs up a Railway Postgres database to Cloudflare R2, or to any other S3-compatible storage: encrypted with age, with the restore proven on every run.**

> **Status:** under construction. The repository holds the project foundation, and the image has not been published yet. The first release will be `1.0.0`.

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
