---
feature: Template do Railway que agenda o backup a partir da imagem publicada
status: concluído
date: 2026-12-15
related:
  - 002-backup/requirements.md
  - 003-publicacao/requirements.md
origin: concepção
---

# 004 — Template do Railway

## Contexto e problema

A spec 002 entregou o backup, e a 003, a publicação de uma imagem por major do PostgreSQL em `ghcr.io/ryanvmorais/copiafiel`, com as tags `X.Y.Z-pgNN` e `pgNN`. Hoje, para agendar o backup no Railway, o README pede um fork do repositório, a variável `RAILWAY_DOCKERFILE_PATH` com o Dockerfile da major, as oito variáveis do backup preenchidas à mão e a agenda escrita em **Settings**. São quatro passos no painel antes da primeira execução, e o fork precisa ser mantido em dia para receber as correções.

O Railway implanta serviços a partir de uma imagem do GHCR e oferece templates: um projeto pronto que se implanta de uma vez, com a origem do serviço, as variáveis e as referências a outros serviços já definidas. Um template do Cópia Fiel, apontado para a imagem publicada, troca o fork e a construção por um formulário com as variáveis do backup.

O Railway só puxa imagem de registro privado com credencial e no plano Pro; o template depende, portanto, do pacote público no GHCR, que existe a partir da primeira versão publicada. Nem o template nem o Railway rodam no CI, porque nenhum teste fala com a rede real: o aceite desta spec inclui uma execução real, descrita no RF-07. A spec é acompanhada pela issue [#16](https://github.com/ryanvmorais/copiafiel/issues/16).

## Objetivos

- Quem tem um projeto no Railway com PostgreSQL agenda o backup diário pelo template, sem fork, sem construir imagem e sem copiar a URL do banco.
- O serviço criado pelo template recebe as correções de cada versão publicada da sua major sem que a pessoa edite o template.
- Quem prefere construir a própria imagem ou usa outro agendador continua com um caminho documentado.
- Um template desatualizado em relação ao programa (variável nova, renomeada ou removida) aparece num teste do repositório, e não na primeira execução de quem usa.

## Não-objetivos

- Mudar o programa, os Dockerfiles ou o caminho de publicação: o template usa a imagem como a 003 a publica.
- Um template por major: há um template, da major que o Railway cria por padrão, e a troca da imagem para outra major é documentada.
- Criar o PostgreSQL junto com o backup: o template entra num projeto que já tem o banco.
- Gerar o par de chaves do age no Railway: a chave privada nunca passa pelo servidor (spec 002), e o par continua sendo gerado na máquina de quem vai recuperar.
- Retenção, notificação ou painel próprios: continuam com a regra de ciclo de vida do bucket e com o histórico de execuções do Railway.
- Templates para outras plataformas.

## Personas

- **Quem mantém um projeto no Railway:** como responsável por um banco no Railway, quero ligar o backup ao meu Postgres preenchendo um formulário, para ter uma cópia diária fora do provedor sem aprender a construir imagens nem manter um fork.
- **Quem audita o que roda com a URL do banco:** como responsável por um banco sensível, quero continuar construindo a imagem a partir do código que li, para não depender da imagem publicada.

## Requisitos funcionais

### O template

### RF-01 — Agendar o backup a partir do template

- **Given** um projeto do Railway com um serviço PostgreSQL da major do template
  **When** a pessoa implanta o template nesse projeto e preenche as variáveis pedidas
  **Then** o projeto ganha um serviço com origem na imagem `ghcr.io/ryanvmorais/copiafiel:pgNN` dessa major, que roda uma vez por dia às 3h UTC, sem fork, sem construção de imagem e sem credencial de registro.
- **Given** o serviço criado pelo template
  **When** a execução agendada termina
  **Then** o processo sai com o código do programa (spec 002), e o Railway não reinicia uma execução que falhou: a próxima é a da agenda seguinte.

### RF-02 — As variáveis do template

- **Given** o formulário do template
  **When** a pessoa o abre
  **Then** a `DATABASE_URL` é pedida como obrigatória e sem valor, e a descrição dela traz a referência a escrever, `${{Postgres.DATABASE_URL}}`, com o nome do serviço PostgreSQL do projeto, nunca o valor copiado (o marketplace recusa um template cuja variável referencia um serviço de fora dele); `AGE_RECIPIENTS`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID` e `S3_SECRET_ACCESS_KEY` são pedidas como obrigatórias; `S3_PREFIX` e `S3_REGION` vêm opcionais, com os padrões do programa; e cada variável traz uma descrição de uma linha coerente com a tabela de variáveis do README.
- **Given** o template e as variáveis que o programa lê
  **When** o programa ganha, renomeia ou deixa de ler uma variável
  **Then** um teste do repositório falha até a descrição do template e o README acompanharem.

### RF-03 — Banco de outra major

- **Given** um projeto cujo PostgreSQL é de outra major que a do template
  **When** a primeira execução roda
  **Then** ela falha antes do dump, com a mensagem que nomeia a imagem da major certa (spec 002), e o README explica como trocar a imagem do serviço para a `pgNN` do banco.

### RF-04 — Versões novas e versão fixa

- **Given** o serviço criado pelo template, na tag `pgNN`
  **When** uma versão nova é publicada e a `pgNN` passa a apontar para ela
  **Then** o README diz como a imagem nova chega ao serviço no Railway e onde ver qual versão rodou: o digest da imagem na implantação do Railway, que a página do pacote no GHCR liga à tag `X.Y.Z-pgNN` (o log do programa não traz a versão, e esta spec não muda o programa, RNF-03).
- **Given** quem quer uma versão que não muda
  **When** lê o README
  **Then** encontra como trocar a imagem do serviço para a tag fixa `X.Y.Z-pgNN`, e o que perde com isso (as correções chegam só quando a tag é trocada à mão).

### A documentação

### RF-05 — Botão no README

- **Given** o `README.md` e o `README.en.md`
  **When** alguém lê o início rápido
  **Then** encontra um botão "Deploy on Railway" que abre o template, com o mesmo endereço nos dois arquivos.

### RF-06 — Três caminhos no início rápido

- **Given** o início rápido do README
  **When** alguém escolhe como agendar
  **Then** encontra, nesta ordem: o template do Railway; um serviço do Railway construído a partir de um fork, com o `RAILWAY_DOCKERFILE_PATH`, para quem quer construir a própria imagem; e a imagem publicada num outro agendador, com as mesmas variáveis.
- **Given** o caminho do template
  **When** a pessoa o segue
  **Then** os passos dela são só gerar o par de chaves do age, criar o bucket com a credencial e a trava, implantar o template e conferir o log da primeira execução, sem clonar o repositório nem instalar o Docker.

### Aceite

### RF-07 — Uma execução real a partir do template

- **Given** o template publicado e um projeto de teste no Railway com um PostgreSQL da major do template e um bucket real
  **When** o template é implantado nesse projeto e uma execução roda
  **Then** ela termina com o código 0 e o objeto cifrado no bucket, e esse objeto volta pelo bloco de recuperação do README.
- **Given** essa execução
  **When** o pull request que entrega a spec é aberto
  **Then** ele registra o resultado (código de saída, tamanho e nome do objeto sem o prefixo, resultado da recuperação), sem segredo, URL de banco, endpoint de conta ou nome de projeto.

### Testes

### RF-08 — Suíte de testes sem rede

- **Given** a suíte unitária
  **When** ela roda
  **Then** confere, sem rede: que os dois READMEs apontam o mesmo template; que a imagem citada no caminho do template é uma `pgNN` de major suportada, nunca `latest`; e que as variáveis descritas para o template são as que o programa lê, com as mesmas obrigatórias (RF-02).

## Requisitos não funcionais

### RNF-01 — Sem credencial de registro

O template não depende do plano Pro do Railway nem de credencial de registro: a imagem vem do pacote público. Critério: o serviço criado pelo template não tem credencial de registro configurada, e a execução do RF-07 baixa a imagem assim.

### RNF-02 — A URL do banco só por referência

O template nunca guarda a URL do banco nem um segredo do armazenamento: a `DATABASE_URL` é uma referência ao serviço PostgreSQL do projeto, escrita pela pessoa no formulário, e as chaves do armazenamento ficam vazias até a pessoa preenchê-las. Critério: a definição do template, conferida no RF-07, tem a `DATABASE_URL`, a `S3_ACCESS_KEY_ID` e a `S3_SECRET_ACCESS_KEY` sem valor, e o serviço implantado tem a `DATABASE_URL` como referência.

### RNF-03 — O pacote e a imagem não mudam

O template não exige mudança no programa nem na imagem, e nenhuma versão nova é publicada por causa dele. Critério: a entrega desta spec não muda os arquivos de `copiafiel/` nem de `docker/`, e a suíte unitária das specs 002 e 003 passa sem alteração.

## Perguntas em aberto

Nenhuma.

## Decisões resolvidas

Decisões de projeto de 2026-12-15, na revisão dos requisitos:

1. **Um template do Railway com a imagem publicada:** é o caminho do público que o README declara na primeira linha, e a 003 deixou a imagem pronta para ele; o fork e a construção viram alternativa.
2. **Spec escrita antes da primeira versão, entregue depois dela:** o template depende do pacote público, e o desenho pode ser fechado antes, para não segurar a primeira versão nem criar dependência circular entre a tag e o template.
3. **Um template só, da major padrão do Railway:** quatro templates quadruplicariam a manutenção no painel, e a imagem da major errada já falha com a mensagem que nomeia a certa (RF-03).
4. **A tag `pgNN` no template:** o público do template é quem não acompanha versões, e uma correção de segurança precisa chegar até ele; a `pgNN` só se move depois das atestações das quatro majors (spec 003). A versão fixa fica documentada para quem prefere a reprodutibilidade.
5. **Publicado no marketplace do Railway:** é onde quem procura backup para o Railway encontra o projeto; o botão do README aponta para o mesmo template.
6. **Aceite por execução real:** o template e o Railway ficam fora do CI, e a promessa do produto, a restauração provada, só se confirma no lugar onde o template roda.
7. **Três caminhos no início rápido:** quem audita o que roda com a URL do banco pode preferir construir a imagem a partir do código, e quem usa outro agendador continua atendido.
8. **Sem reinício automático da execução que falhou:** uma configuração errada ou a major errada (código 1) falhariam de novo, e o código 3 já enviou o arquivo cifrado; repetir na hora só gastaria recursos e encheria o bucket. A falha fica visível no histórico de execuções, e a próxima tentativa é a da agenda.
