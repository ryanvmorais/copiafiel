# Stack

Mapa das tecnologias que sustentam o Cópia Fiel: o que cada uma faz, por que foi escolhida e o que estudar para mexer no projeto. Não é exaustivo: o `uv.lock` tem o grafo completo de dependências. As versões citadas são só a major e o piso do runtime; a versão exata está no lock.

O repositório tem hoje a fundação do projeto: o pacote Python com a linha de comando mínima, o portão de qualidade e o CI.

## Linguagem e packaging

### Python 3.13+

**O que é:** a linguagem do programa, só com a biblioteca padrão, sem dependência de runtime.

**Por que esta:** o piso 3.13 é o `python3` do Debian 13 (trixie), com correção de segurança até 2029-10. A alternativa era Bash, descartada por ser mais frágil para testar e tratar erro; só a biblioteca padrão mantém o programa sem cadeia de dependências.

**Estudar:** `argparse`, `pathlib`, `subprocess.run` (argumentos em lista, sem shell, como nos hooks), `tomllib`.

**Docs:** <https://docs.python.org/3.13/library/>

### uv 0.13

**O que é:** gerenciador de projeto e de dependências Python: cria o ambiente, resolve versões e grava o `uv.lock`.

**Por que este, e não pip:** `pyproject.toml` com lock reprodutível numa ferramenta só, e o `exclude-newer = "7 days"` aplica o cooldown de uma semana a toda versão nova, o mesmo do Dependabot. O projeto é uma aplicação (`package = false`): o uv não o empacota, e o pacote roda sem ser instalado.

**Estudar:** `uv sync --locked`, `uv lock`, `uv run`, `uvx`, `[dependency-groups]`, `exclude-newer`.

**Docs:** <https://docs.astral.sh/uv/>

## Ferramentas de qualidade

### ruff 0.17

**O que é:** linter e formatador em uma ferramenta só, rápido, que cobre as regras de estilo, imports, segurança básica (`S`) e docstrings.

**Por que este, e não black + flake8:** uma ferramenta, uma configuração; o `ruff format` substitui o black.

**Estudar:** `ruff check`, `ruff format`, `select`/`ignore` no `pyproject.toml`, `per-file-ignores`, convenção de docstring do Google.

**Docs:** <https://docs.astral.sh/ruff/>

### mypy 2 (strict)

**O que é:** verificador de tipos estático; o modo `strict` exige anotação em tudo.

**Por que este:** os testes, scripts e hooks também são tipados, e o tipo pega cedo o erro de contrato entre funções.

**Estudar:** anotações de tipo, `strict`, `TypedDict`/`dataclass`, `Protocol`, códigos de erro habilitados no `pyproject.toml`.

**Docs:** <https://mypy.readthedocs.io/en/stable/>

### pytest 9 e pytest-cov 7

**O que é:** o framework de testes e o medidor de cobertura (com ramos).

**Por que estes, e não unittest:** `assert` do próprio Python, fixtures e parametrização. Nenhum teste usa a rede.

**Estudar:** fixtures (`tmp_path`, `monkeypatch`), `parametrize`, simulação de `subprocess`, `pytest --cov`, `filterwarnings = error`.

**Docs:** <https://docs.pytest.org/en/stable/> e <https://pytest-cov.readthedocs.io/en/latest/>

## CI e segurança

### GitHub Actions

**O que é:** a automação do repositório: roda lint, tipos, testes e as verificações de segurança a cada PR.

**Por que esta:** o código vive no GitHub; as ações são fixadas por SHA (o Dependabot sobe o SHA e o comentário da versão juntos) e o `zizmor` confere isso.

**Estudar:** `on:`, `permissions` mínimas, `uses:` fixado por SHA, jobs e cache, injeção de expressão em `run:`.

**Docs:** <https://docs.github.com/en/actions>

### CodeQL

**O que é:** análise estática de segurança do GitHub, que procura padrões de vulnerabilidade no código Python e nos workflows.

**Por que este:** grátis em repositório público e integrado ao GitHub; complementa o `S` do ruff com análise de fluxo de dados.

**Estudar:** o workflow `codeql.yml`, a aba Security > Code scanning, o que é um alerta e como triar.

**Docs:** <https://codeql.github.com/docs/>

### zizmor

**O que é:** auditor de workflows do GitHub Actions: aponta ação sem pin, permissão excessiva e injeção de expressão.

**Por que este:** os workflows têm acesso ao repositório; um erro ali vira vetor de ataque. Roda com `uvx`, sem entrar como dependência.

**Estudar:** as regras principais (`unpinned-uses`, `template-injection`, `excessive-permissions`) e como ler o relatório.

**Docs:** <https://docs.zizmor.sh/>

### pip-audit

**O que é:** confere se alguma dependência travada no `uv.lock` tem CVE conhecida.

**Por que este:** roda sobre o grafo travado (exportado do lock), sem resolver nada de novo, a cada PR e uma vez por semana; um filtro reprova só a partir de uma severidade mínima.

**Estudar:** `uv export`, `pip-audit --requirement`, leitura de um aviso (CVE, versão corrigida).

**Docs:** <https://github.com/pypa/pip-audit>

### Dependabot

**O que é:** serviço do GitHub que abre PRs de atualização das dependências (`uv`) e das ações do GitHub.

**Por que este:** integrado ao repositório; usa cooldown de 7 dias e um PR por ecossistema, e as atualizações de segurança ignoram o cooldown.

**Estudar:** `.github/dependabot.yml` (`cooldown`, `groups`), diferença entre atualização de versão e de segurança.

**Docs:** <https://docs.github.com/en/code-security/dependabot>

## O que deliberadamente não está na stack

- **Bash:** testar e tratar erro em script shell é frágil; o Python orquestra as ferramentas.
- **black, flake8 e pip:** o ruff e o uv os substituem.

## Peças menores

| Peça | Para que serve |
| --- | --- |
| `.githooks/pre-commit` | confere o projeto antes de cada commit |
| `.python-version` | fixa o Python local no piso (3.13) |
| `.gitattributes` | normaliza fim de linha |
| GitHub dependency-review | barra PR que traz dependência vulnerável |
