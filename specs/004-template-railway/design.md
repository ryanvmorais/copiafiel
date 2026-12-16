---
feature: Template do Railway que agenda o backup a partir da imagem publicada
status: concluído
date: 2026-12-15
related:
  - 004-template-railway/requirements.md
  - 003-publicacao/design.md
origin: concepção
---

# 004 — Template do Railway — Design

## Visão geral da abordagem

O template é um projeto do Railway com um serviço, o `copiafiel`, cuja origem é a imagem `ghcr.io/ryanvmorais/copiafiel:pg18`. O serviço é um cron diário (`0 3 * * *`, em UTC), não reinicia uma execução que falhou e acompanha a tag `pg18` pela atualização automática de imagem do Railway. A `DATABASE_URL` é obrigatória e sem valor no template, e a pessoa escreve no formulário a referência `${{Postgres.DATABASE_URL}}`, que a descrição da variável mostra; as outras variáveis são as da tabela de variáveis do README, com as mesmas obrigatórias e os mesmos padrões. Quem usa implanta o template dentro do projeto que já tem o PostgreSQL, preenche o formulário e dispara uma primeira execução para conferir o log.

O template vive no Railway, e o Railway não exporta a definição de um template como arquivo. O repositório guarda o contrato dele em dois lugares que já existem: a tabela de variáveis do README e o caminho do template no início rápido. Um teste sem rede amarra os dois ao programa: descobre as variáveis que o `configuracao.ler` consulta, separa as obrigatórias pelo comportamento e compara com a tabela, nos dois idiomas. Nada muda em `copiafiel/` nem em `docker/` (RNF-03). A criação e a publicação do template no painel são operação do mantenedor e não entram no repositório; a definição que elas produzem é conferida pela execução real do RF-07.

## Layout de módulos e componentes

| Arquivo | Muda | O que faz |
| --- | --- | --- |
| `README.md`, `README.en.md` | muda | O botão "Deploy on Railway"; o início rápido com os três caminhos (RF-06); a troca de major (RF-03) e de tag (RF-04) |
| `tests/test_template_railway.py` | novo | As variáveis lidas pelo programa contra a tabela dos dois READMEs; o botão e a imagem do caminho do template (RF-08) |
| `CLAUDE.md` | muda | A visão geral cita o template, e o "Não regredir" ganha a tabela de variáveis como contrato do template |
| `docs/stack.md` | muda | O template e a atualização automática de imagem do Railway na parte do agendador |

## Modelo de dados

O template, como fica no Railway (conferido no RF-07):

| Campo | Valor |
| --- | --- |
| Serviço | `copiafiel`, origem em imagem: `ghcr.io/ryanvmorais/copiafiel:pg18`, sem credencial de registro |
| Cron Schedule | `0 3 * * *` (UTC) |
| Restart policy | `Never` |
| Atualização automática da imagem | ligada, janela "Anytime" |
| `DATABASE_URL` | obrigatória, sem valor; a descrição traz a referência `${{Postgres.DATABASE_URL}}` |
| `AGE_RECIPIENTS`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | obrigatórias, sem valor |
| `S3_PREFIX` | opcional, vazio |
| `S3_REGION` | opcional, `auto` |

Cada variável leva como descrição a coluna "O que traz" da tabela do README em inglês, a língua do marketplace; a da `DATABASE_URL` diz, em vez do formato da URL, a referência a escrever e que `Postgres` é o nome do serviço do banco. O ADR-2 diz o que acontece com as três configurações do serviço (agenda, restart policy e atualização automática) se o template não as guardar.

## Componentes

### O template

Criado a partir de um projeto de teste com o serviço configurado como no modelo de dados e publicado no marketplace (decisão resolvida 5 dos requisitos). Entra num projeto existente pelo "+ New → Template" do canvas. O marketplace recusa publicar um template cuja variável referencia um serviço de fora dele, então a `DATABASE_URL` vem vazia, e quem usa escreve no formulário a referência `${{Postgres.DATABASE_URL}}`, com `Postgres`, o nome que o Railway dá ao banco criado pelo menu, ou o nome do seu serviço; a descrição da variável e o README dizem isso.

### O README

O início rápido passa a ter os passos comuns (o par de chaves e o bucket) e, depois, três caminhos de agendamento, nesta ordem:

1. **Template do Railway:** o botão, o que o formulário pede, como disparar a primeira execução (pelo painel ou por `railway cron run`) e o que conferir no log. Os passos que o ADR-2 transferir para o README entram aqui, logo depois de implantar.
2. **Fork construído no Railway:** o texto do passo 6 de hoje, com o `RAILWAY_DOCKERFILE_PATH`, para quem quer construir a imagem a partir do código.
3. **Outro agendador:** `docker run --rm --env-file .env ghcr.io/ryanvmorais/copiafiel:pgNN`, com as mesmas variáveis.

A troca de major (RF-03) e a escolha entre `pgNN` e `X.Y.Z-pgNN` (RF-04) ficam numa subseção do caminho do template: trocar a imagem do serviço em **Settings → Source**, e o que se perde com a tag fixa.

### O teste

`tests/test_template_railway.py` passa ao `configuracao.ler` um ambiente que anota cada nome consultado (por `get`, `[]` ou `in`). Com um ambiente válido completo, os nomes anotados, menos os do `AMBIENTE_MINIMO`, são as variáveis do programa; uma variável é obrigatória se, sem ela, o `ler` levanta `ErroDeConfiguracao`. O teste compara esse conjunto, e a separação entre obrigatórias e opcionais, com a tabela de variáveis de cada README. No mesmo arquivo: o botão aponta o mesmo endereço nos dois READMEs, no formato do ADR-5, e a imagem citada no caminho do template é uma `pgNN` com um Dockerfile em `docker/`.

## Interfaces

- **Imagem:** `ghcr.io/ryanvmorais/copiafiel:pg18` no template; `pgNN` e `X.Y.Z-pgNN` documentadas (spec 003, RF-02).
- **Botão:** `[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/<código>?utm_medium=integration&utm_source=button&utm_campaign=copiafiel)`, com o `<código>` que o Railway atribui ao publicar.
- **Tabela de variáveis do README:** colunas "Variável", "Obrigatória" ("sim" ou "não") e "O que traz" ("Variable", "Required", com "yes" ou "no", e "What it holds" no inglês); o nome da variável entre crases na primeira coluna. É o contrato que o teste lê.

## ADRs

### ADR-1 — O serviço nasce da imagem publicada, na tag `pg18`

**Decisão.** A origem do serviço do template é a imagem `ghcr.io/ryanvmorais/copiafiel:pg18`, a major do template oficial de PostgreSQL do Railway.
**Alternativas.** (a) origem no repositório, com um `railway.toml` na raiz declarando o Dockerfile, a agenda e a restart policy; (b) a tag fixa `X.Y.Z-pg18`.
**Porquê.** A imagem é a que passou pelos testes e tem a proveniência atestada (spec 003); a origem no repositório construiria a imagem na conta de quem usa, sem atestação, e um `railway.toml` na raiz só serviria a uma major. A `pgNN` leva as correções a quem não acompanha versões (decisão resolvida 4 dos requisitos).
**Trade-off.** A agenda e a restart policy não ficam declaradas em código; duas execuções podem rodar com versões diferentes, e o log mostra qual. A major padrão do menu de bancos não está na documentação do Railway e é confirmada no RF-07.

### ADR-2 — Configuração do serviço no template quando o Railway a guardar, passo no README quando não

**Decisão.** A agenda, a restart policy e a atualização automática ficam no serviço do projeto de onde o template é criado. Se o projeto implantado a partir do template não as trouxer, cada uma que faltar vira um passo curto do caminho do template no README, logo depois de implantar.
**Alternativas.** (a) conferir no Railway antes de aprovar o design; (b) documentar as três como passos de qualquer jeito.
**Porquê.** A documentação do Railway diz que o template guarda o start command e o healthcheck, mas não diz nada sobre agenda, restart policy ou atualização automática; a primeira etapa da implementação confere isso no projeto de teste que o RF-07 já exige, e a alternativa só muda texto.
**Trade-off.** O texto final do caminho do template só se fecha na implementação; o que mudar vai para `## Desvios`.

### ADR-3 — Atualização automática na janela "Anytime"

**Decisão.** O serviço acompanha a tag `pg18` com a atualização automática do Railway, na janela "Anytime".
**Alternativas.** (a) a janela "Night" (02:00 a 06:00 UTC); (b) "Weekends"; (c) sem atualização automática, com reimplantação manual.
**Porquê.** "Night" cai sobre a execução das 3h, "Weekends" atrasa uma correção de segurança em até uma semana, e a reimplantação manual depende de quem não acompanha versões.
**Trade-off.** Uma reimplantação que coincida com os minutos da execução a interrompe; o backup daquele dia fica para o seguinte, como numa falha comum, e o histórico de execuções mostra.

### ADR-4 — A tabela de variáveis do README é o contrato do template

**Decisão.** O repositório não ganha arquivo com a definição do template: a tabela de variáveis do README diz o que o formulário pede, e o caminho do template no início rápido diz o resto (imagem, agenda, referência).
**Alternativas.** (a) um arquivo versionado com a definição completa do template; (b) o texto do marketplace versionado e publicado pela CLI do Railway (`railway templates publish --readme-file`).
**Porquê.** O Railway não importa definição de template de arquivo; um segundo lugar com as mesmas variáveis seria mais um ponto para desatualizar, e a tabela já é lida por quem configura qualquer um dos três caminhos.
**Trade-off.** Uma diferença entre o template publicado e a tabela não é vista pelo CI; ela aparece na conferência do RF-07 e em cada mudança de variável, que o teste obriga a passar pela tabela.

### ADR-5 — O botão usa o formato oficial, com a campanha `copiafiel`

**Decisão.** O botão é a imagem `https://railway.com/button.svg` com o link `https://railway.com/new/template/<código>`, os parâmetros `utm_medium=integration&utm_source=button` e `utm_campaign=copiafiel`.
**Alternativas.** (a) o link `railway.com/deploy/<nome>` da página do marketplace; (b) um link de texto, sem a imagem.
**Porquê.** É o formato que a documentação de templates do Railway publica, e ela pede o nome do template no `utm_campaign`.
**Trade-off.** O endereço depende do código que o Railway atribui; se o template for recriado, os dois READMEs mudam juntos, e o teste exige que mudem.

### ADR-6 — O teste descobre as variáveis pelo comportamento do `ler`

**Decisão.** O teste envolve o ambiente num mapeamento que anota cada nome consultado e separa as obrigatórias tirando uma de cada vez.
**Alternativas.** (a) uma constante nova com as opcionais em `configuracao.py`; (b) ler o código-fonte do módulo atrás dos nomes; (c) comparar só a tupla `OBRIGATORIAS`.
**Porquê.** A (a) muda o pacote (RNF-03) e é mais uma lista para lembrar; a (b) depende de como o código está escrito; a (c) não veria uma opcional nova. O mapeamento anotado vê qualquer variável que o programa passe a ler, pela interface pública do módulo.
**Trade-off.** Uma variável lida fora do `configuracao.ler` escaparia; hoje, toda leitura do ambiente do programa passa por ele (spec 002).

## Impacto no código existente

- `README.md` e `README.en.md`: o início rápido é reorganizado (os passos 3 a 6 de hoje viram os três caminhos), o que muda o número de linhas e os títulos; o `test_readmes.py` continua exigindo os mesmos títulos e o mesmo número de linhas de tabela nos dois idiomas. O bloco de recuperação não muda.
- A implementação parte do README como a primeira versão publicada o deixar (com a imagem do registro e a verificação da atestação), não do texto de hoje.
- `CLAUDE.md` e `docs/stack.md`: só texto, como no layout.
- `copiafiel/`, `docker/`, os workflows e o `scripts/` não mudam.

## Riscos

| Risco | Mitigação |
| --- | --- |
| O template não guarda a agenda, a restart policy ou a atualização automática | ADR-2: o passo vai para o README, conferido no RF-07 |
| O menu de bancos do Railway cria outra major que a 18 | O RF-07 mostra a major no log; se for outra, a imagem do template muda antes de publicar, e a mensagem do RF-03 cobre quem tem banco antigo |
| O banco do projeto não se chama `Postgres`, e a referência não resolve | A descrição da variável e o README dizem para escrever o nome do serviço; a execução falha antes de conectar, nomeando a `DATABASE_URL` |
| A rede privada do Railway (`postgres.railway.internal`) recusa a conexão como a URL vem | O RF-07 roda exatamente esse caminho; a `DATABASE_URL` aceita os parâmetros da libpq para ajustar |
| O Railway muda o formato do botão ou do link | O teste do ADR-5 confere o formato dos dois READMEs; a mudança passa por ele |

## Estratégia de testes

**Pontos de encaixe:**

| Ponto | O que pega | O que deixa passar |
| --- | --- | --- |
| `configuracao.ler(ambiente)`, com o ambiente anotado | uma variável lida pelo programa que falta na tabela, uma linha da tabela que o programa não lê, a coluna "Obrigatória" errada, em qualquer dos dois idiomas | uma variável lida fora do `ler`; a descrição de cada variável no template publicado |
| Os dois READMEs, lidos como texto | o botão ausente ou com endereços diferentes, fora do formato do ADR-5; a imagem do caminho do template sem `pgNN`, com uma major sem Dockerfile ou com `latest` | se o template existe e aponta essa imagem |
| A execução real do RF-07, no Railway | a imagem pública sem credencial, a referência ao banco, a agenda, a restart policy, a atualização automática, a major padrão, a recuperação pelo bloco do README | |

**Unitários** (`pytest`, sem rede e sem espera): o ambiente válido do teste traz valores de exemplo como os do `_ambiente` do `test_configuracao.py`. A tabela é lida pelas linhas entre o título "Variáveis de ambiente" ("Environment variables") e o título seguinte.

**Testes negativos com controle positivo:**

- **Nenhuma variável fora da tabela.** O controle: o conjunto anotado contém as seis obrigatórias, o que prova que o `ler` rodou até o fim.
- **A imagem do caminho do template não é `latest`.** O controle: o teste encontra uma `ghcr.io/ryanvmorais/copiafiel:pgNN` nesse caminho, o que prova que leu a seção certa.

**Visto falhando:** cada guarda é sabotada uma vez, e o pull request registra a sabotagem: uma linha a menos na tabela do `README.en.md`; "não" no lugar de "sim" na coluna de uma obrigatória; uma leitura de `S3_TESTE` acrescentada ao `ler`, só localmente; o endereço do botão diferente num dos READMEs; `:latest` no lugar de `:pg18`.

## Desvios

1. **A janela "Anytime" se chama "As soon as ready" (ADR-3).** O diálogo de atualização automática do Railway renomeou as janelas ("Night" virou "Overnight"); "As soon as ready" grava a janela de todos os dias, das 0h às 24h, o mesmo comportamento da "Anytime" da documentação.
2. **O serviço com agenda não tem restart policy (ADR-2, RF-01).** O painel do serviço implantado diz que um serviço com Cron Schedule não tem restart policy, e a implantação registra `NEVER`, embora o editor do template mostre "On Failure" sem deixar trocar. A linha "Restart policy" do modelo de dados vale por isso, e nenhum passo foi para o README.
3. **O `S3_PREFIX` vazio não vira variável no serviço implantado (RF-02).** O template o pede como opcional; deixado em branco, o Railway não cria a variável, e o programa usa o padrão, o prefixo vazio.
4. **O caminho do fork volta ao README (RF-06).** Desde a `1.0.0`, o passo de agendar criava o serviço a partir da imagem publicada; esse caminho passou a ser o template, e o do fork, com o `RAILWAY_DOCKERFILE_PATH`, voltou com o texto que o README tinha antes da `1.0.0`, mais a observação de que a imagem construída assim não traz a atestação.
5. **O ícone do card é o logo oficial (ADR-5).** O marketplace pede o ícone por URL; o card usa a do `docs/images/copiafiel-postgres-backup-logo.svg`, que aparece sem distorção, e nenhum arquivo novo entrou no repositório.
6. **A versão que rodou aparece pelo digest (ADR-1, RF-04).** O trade-off do ADR-1 diz que o log mostra a versão, mas o log do programa traz a major da imagem, não a versão; o README manda comparar o digest da implantação no Railway com o das tags na página do pacote, e o critério do RF-04 foi ajustado.
7. **A tabela de credenciais diz qual chave secreta do R2 usar (RF-06).** A tela do token do R2 mostra o Token value junto da Secret Access Key, e a primeira execução do RF-07 parou no envio com o primeiro no lugar da segunda; a linha do R2 da tabela de credenciais ganhou a frase que distingue as duas, nos dois READMEs.

## Notas de implementação

**Etapa 0.** O `tests/test_template_railway.py` tem três testes: o controle positivo (as seis obrigatórias vistas pelo ambiente anotado) e a comparação com a tabela de cada README. O ambiente anotado também anota os nomes quando é percorrido, e o ambiente de exemplo traz `AWS_SECRET_ACCESS_KEY` e `PGPASSWORD`: um `ler` que copiasse o ambiente inteiro faria essas duas aparecerem como variáveis do programa, e o teste falharia. Sabotagens, cada uma desfeita a partir da cópia do arquivo:

| Sabotagem | Resultado |
| --- | --- |
| A linha do `S3_REGION` tirada da tabela do `README.en.md` | 1 falha, a do `README.en.md` |
| "não" na coluna do `DATABASE_URL` no `README.md` | 1 falha, a do `README.md` |
| Uma leitura de `S3_TESTE` acrescentada ao `ler` | 2 falhas, as dos dois READMEs |
| O `S3_BUCKET` aceito vazio pelo `ler` | 3 falhas, inclusive o controle positivo |

A suíte passou de 299 para 302 testes, em cerca de 5 s.

**Etapa 1.** O template foi gerado de um projeto de teste com um PostgreSQL criado pelo menu de bancos: a imagem `postgres-ssl:18`, servidor 18.7, a major do ADR-1. O gerador de templates levou junto o serviço do banco, deixou todas as variáveis obrigatórias, perdeu o padrão `auto` do `S3_REGION` e não copiou a agenda nem a atualização automática; o editor do template corrigiu cada um. O formulário interpreta Markdown nas descrições, por isso as que citam endereço ou referência os trazem entre crases, como a tabela do README. O que o template guarda, conferido num segundo projeto que já tinha o banco:

| Configuração | No serviço implantado |
| --- | --- |
| Imagem `ghcr.io/ryanvmorais/copiafiel:pg18`, sem credencial | sim |
| Cron Schedule `0 3 * * *` | sim, já preenchida no formulário |
| Atualização automática, todos os dias | sim |
| Restart policy | não se aplica a serviço com agenda (desvio 2) |
| `DATABASE_URL` | escrita no formulário, gravada como `${{Postgres.DATABASE_URL}}` |
| `S3_REGION` | `auto` |
| `AGE_RECIPIENTS`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_PREFIX` | sem valor na definição publicada, conferida antes da publicação (RNF-02) |

A execução do RF-07, a partir do template na forma em que foi publicado, com 2 tabelas e 6.000 linhas na origem: código 0 em 2 s, o objeto `…T19-42-36Z-3b3ac7.pg18.dump.age` com 39.329 bytes, e o bloco de recuperação do README, rodado na imagem `pg18` contra um Postgres 18 vazio, restaurou as duas tabelas com as mesmas contagens e a mesma soma de uma coluna numérica. Uma primeira execução com a chave errada do R2 (o Token value no lugar da Secret Access Key) parou no envio, com "nada foi enviado ao bucket", e virou uma frase da tabela de credenciais. A atualização automática manteve a `pg18` com a `pg19` no registro.

O `tests/test_template_railway.py` ganhou três testes: o botão, um por README, na subseção do template e com o mesmo endereço, no formato do ADR-5; e, por README, a imagem da subseção do template, sempre uma `pgNN` com Dockerfile em `docker/` (o controle positivo é a imagem encontrada na subseção). Sabotagens, cada uma desfeita a partir da cópia dos READMEs:

| Sabotagem | Resultado |
| --- | --- |
| Outro código de template no botão do `README.en.md` | 1 falha, a do botão |
| O botão sem a campanha nos dois READMEs | 1 falha, a do botão |
| O botão do `README.md` levado para a linha de instalação, fora do início rápido | 1 falha, a do botão |
| `:latest` no lugar de `:pg18` no `README.md` | 1 falha, a da imagem no `README.md` |
| A imagem tirada da subseção do `README.en.md` | 1 falha, a do controle positivo no `README.en.md` |
| `:pg15`, sem Dockerfile, no `README.md` | 1 falha, a da imagem no `README.md` |

A suíte passou de 321 para 324 testes, em cerca de 6 s.
