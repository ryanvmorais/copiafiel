# 🗄️ Cópia Fiel

**Português (Brasil)** · [English](README.en.md)

![Python](https://img.shields.io/badge/Python-3.13+-3776AB?logo=python&logoColor=white)
[![CI](https://img.shields.io/github/actions/workflow/status/ryanvmorais/copiafiel/ci.yml?label=CI&logo=githubactions&logoColor=white)](https://github.com/ryanvmorais/copiafiel/actions/workflows/ci.yml)
![license](https://img.shields.io/badge/license-Apache%202.0-blue?logo=apache&logoColor=white)

**O Cópia Fiel faz o backup do Postgres do Railway para o Cloudflare R2, ou para outro armazenamento compatível com S3: cifrado com age e com a restauração provada a cada execução.**

> **Status:** em construção. O repositório tem a fundação do projeto, e a imagem ainda não foi publicada. O primeiro lançamento será a `1.0.0`.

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
