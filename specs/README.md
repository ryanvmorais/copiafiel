# Specs

O Cópia Fiel é desenvolvido por specs: toda funcionalidade que não é trivial é descrita aqui antes de ser construída, em três documentos (requisitos, design e tarefas). As specs são Markdown comum, legíveis sem nenhuma ferramenta específica.

## Índice

Cada linha do índice traz o número com o link, o escopo da spec, a entrega (o marco `v0.x` dela) e o status. Até a `1.0.0`, cada spec entrega um marco `v0.x`, que é rótulo do histórico, sem tag nem imagem publicada. Uma spec entregue depois da `1.0.0` que não muda o pacote nem a imagem não gera versão, e a entrega dela é `—`.

| Spec                                        | Escopo                                                                                 | Entrega | Status       |
| ------------------------------------------- | -------------------------------------------------------------------------------------- | ------- | ------------ |
| [001](001-fundacao/requirements.md)         | Fundação: portão local, CI, trilha de segurança, guardas do Claude Code e documentação | `v0.1`  | concluído    |
| [002](002-backup/requirements.md)           | Backup cifrado com a restauração provada a cada execução                               | `v0.2`  | concluído    |
| [003](003-publicacao/requirements.md)       | Publicação das imagens no GHCR, com proveniência e SBOM atestados                      | `v0.3`  | concluído    |
| [004](004-template-railway/requirements.md) | Template do Railway que agenda o backup a partir da imagem publicada                   | —       | concluído    |

## Convenções

- **Pasta:** `specs/NNN-nome-curto/`, com `NNN` sequencial de três dígitos e o nome em kebab-case, estável depois de criado.
- **Arquivos:** `requirements.md` (o quê e por quê), `design.md` (como) e `tasks.md` (a quebra executável).
- **Primeira spec:** a `001-fundacao` é a fundação do repositório (portão de qualidade, CI, trilha de segurança, comunidade e documentação); as funcionalidades começam na 002. A 001 é também a referência de formato para as próximas specs.
- **Frontmatter** igual nos três arquivos:

  ```yaml
  ---
  feature: <título de uma linha>
  status: rascunho | aprovado | em andamento | concluído
  date: AAAA-MM-DD
  related:
    - NNN-outra/requirements.md
  origin: concepção | engenharia reversa
  ---
  ```

  As chaves ficam em inglês e a data em ISO 8601: são estrutura, lida por qualquer ferramenta.

- **Critério de aceite:** cada requisito funcional é um `### RF-NN` com cenários Given/When/Then; os não funcionais são `### RNF-NN` com um critério verificável. As decisões de design são `### ADR-N` (Decisão, Alternativas, Porquê, Trade-off).
- **Rastreabilidade:** toda tarefa cita o requisito ou o ADR que atende (`— RF-03`), e toda etapa termina no portão de qualidade, com o resultado anotado.
- **Testes:** todo teste novo ou mudado é visto falhando uma vez antes do commit (quebre a linha que ele protege, rode, desfaça), e o pull request diz o que foi quebrado.
- **Idioma:** português, como o resto do projeto.

## Fluxo

```text
requisitos ──► design ──► tarefas ──► implementação
     ok            ok          ok          portão verde
```

Nenhuma fase começa sem a aprovação da anterior. O que mudar durante a implementação vai para a seção `## Desvios` do `design.md`; o texto aprovado não é reescrito. Uma spec concluída muda por correção factual, por adendo no fim dos próprios arquivos ou por uma spec nova que aponte a antiga em `related:`.

## Notas de manutenção

- O nome do job `Qualidade` do CI é check obrigatório da `main`: renomeá-lo trava todo pull request até a proteção da branch acompanhar.
- O cooldown de 7 dias vale em quatro lugares que precisam andar juntos: o `[tool.uv] exclude-newer`, o `--exclude-newer` dos `uvx` nos workflows, o `cooldown` do Dependabot e o `version: latest-known` do setup-uv.
