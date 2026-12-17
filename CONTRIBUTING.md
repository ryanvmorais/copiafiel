# Contribuindo com o Cópia Fiel

Obrigado pelo interesse em melhorar o Cópia Fiel. Ao participar, você concorda em seguir o [Código de Conduta](CODE_OF_CONDUCT.md).

Contribuições são bem-vindas: correções, um destino compatível com S3 que se comporte diferente, um texto que pode ficar mais claro e ideias novas. Se for algo grande, abra uma issue antes de escrever código, para combinarmos o caminho. Dúvida também pode ir numa issue, pelo formulário de ideia.

## Desenvolvimento

O projeto usa o [uv](https://docs.astral.sh/uv/). Os comandos para criar o ambiente, ligar o hook de pre-commit e rodar o portão de qualidade estão na seção [Desenvolvimento](README.md#desenvolvimento) do README.

## Antes de abrir um pull request

1. Faça um fork e crie uma branch a partir da `main`.
2. Rode o portão de qualidade inteiro e confira que ele está verde. O hook de pre-commit e o CI rodam a mesma sequência, e o pull request só entra com o CI verde.
3. Todo teste novo ou mudado precisa ter sido **visto falhando uma vez**: quebre de propósito a linha que ele protege, veja o teste falhar, desfaça. Diga no pull request o que você quebrou.
4. Abra o pull request descrevendo o que muda e por quê; o template já traz o checklist.

## Convenções

- **Idioma:** código, comentários, mensagens de commit e documentação são em português. O `README.en.md` é a tradução fiel do `README.md` e muda no mesmo pull request.
- **Commits:** [Conventional Commits](https://www.conventionalcommits.org/pt-br/) (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`, `chore:`). Os pull requests são integrados com squash.
- **Issues e PRs:** um bug ou uma ideia começa como issue; o PR que a resolve diz `Closes #N`, para a issue fechar no merge. Uma correção trivial pode ir direto para um PR.
- **CHANGELOG:** toda mudança que quem usa a imagem nota entra no `[Unreleased]` do [CHANGELOG.md](CHANGELOG.md) no mesmo pull request que a faz. O que conta como quebra de compatibilidade está em [docs/estabilidade.md](docs/estabilidade.md).
- **Mudanças de design:** funcionalidade nova é desenhada como spec em [specs/](specs/) antes da implementação (requirements, design, tasks).
- **Testes:** nenhum teste fala com a rede real, e nenhum espera de verdade (sleep, backoff, timeout).
- **Textos sobre vulnerabilidades:** descreva a falha, quem é atingido e a correção. Nunca inclua passo a passo de ataque, código de exploração nem dado real de vítima.

## Mudando um workflow

Um workflow novo ou alterado segue estas regras:

- toda Action fixada por **SHA completo**, com a versão num comentário (`# v7.0.1`), numa versão publicada há pelo menos 7 dias;
- `permissions:` no topo só de leitura, e cada job declara só o que usa;
- `timeout-minutes:` em todo job e `concurrency:` no workflow;
- texto que vem de fora (título de PR, nome de branch, corpo de issue) chega ao `run:` por variável de ambiente, nunca por `${{ }}` direto no comando;
- runner com versão fixa (`ubuntu-26.04`), nunca `ubuntu-latest`;
- todo `setup-uv` com `version: latest-known`, para o uv ser uma versão que a Action fixada já conhece; `tests/test_workflows.py` confere;
- o job do [zizmor](https://docs.zizmor.sh/) no CI passa sem achado.

## Mudando a imagem ou a publicação

Uma tag de versão publica as imagens no GHCR pelo `publicacao.yml`, e esse caminho não roda em pull request. Para que um erro nele apareça antes do lançamento, o CI de todo pull request faz o **ensaio da publicação**: constrói as quatro majors pelo `imagem.yml`, roda o teste de ponta a ponta e o Trivy em cada uma e, no job `Ensaio da publicação`, envia os mesmos arquivos OCI a um registro local, com as tags que a versão do `pyproject.toml` produziria, sem login e sem atestação. O último passo do job mostra o digest e os rótulos de cada tag `pgNN`: confira-os quando o pull request mudar o que entra na imagem (os Dockerfiles, o `docker/instalar.sh`, o pacote `copiafiel/`) ou o caminho de publicação.

Num pull request que toca o `imagem.yml`, o `publicacao.yml` ou o `scripts/publicacao.py`:

- toda decisão (que tag publica, que rótulos, se uma tag já existe com outro digest) fica no `scripts/publicacao.py`, testada sem rede por `tests/test_publicacao.py`; o YAML só encadeia os passos;
- nenhum workflow copia imagem fora do script (`skopeo copy`, `docker push`, `crane`, `oras`), e o script copia sempre com o digest preservado, para que o registro receba a imagem testada;
- as permissões de escrita (`packages`, `id-token` e `attestations: write`) ficam só no job `publicar`, e nenhum workflow usa segredo cadastrado;
- o login no GHCR grava a credencial no `~/.docker/config.json` (`--authfile`), o único arquivo que o `actions/attest` lê, e um passo a confere antes de enviar qualquer imagem;
- o login no GHCR e as atestações só rodam numa tag de versão; o `tests/test_workflows.py` confere o gatilho, as permissões e a ordem dos passos do `publicacao.yml`, e é ele que o pull request precisa manter verde.

## Relatando problemas de segurança

Não abra issue pública para vulnerabilidade no próprio Cópia Fiel: veja o [SECURITY.md](SECURITY.md).
