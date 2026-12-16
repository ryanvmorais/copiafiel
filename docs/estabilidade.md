# Estabilidade e versões

Desde a `1.0.0`, o Cópia Fiel segue o [Versionamento Semântico](https://semver.org/lang/pt-BR/). Cada versão tem tag no GitHub e quatro imagens no GHCR, uma por major do PostgreSQL, e o [CHANGELOG](../CHANGELOG.md) traz o que mudou; desde a `1.0.1`, cada uma tem também um Release no GitHub e as atestações das imagens. Este arquivo diz em que um agendador, um script ou quem recupera um backup pode confiar de uma versão para a outra, e o que pode mudar sem aviso.

## O contrato

Os itens desta tabela só mudam de forma incompatível numa versão major.

| Parte | O que fica garantido | Onde está descrito |
| --- | --- | --- |
| Tags da imagem | A tag `X.Y.Z-pgNN` nunca muda de conteúdo depois de publicada, e a `pgNN` aponta para a versão mais nova daquela major. Não existe tag `latest`, porque cada imagem só faz backup de um servidor da própria major | [Spec 003, RF-02](../specs/003-publicacao/requirements.md) |
| Linha de comando | A imagem roda o backup sem argumentos (o comando padrão é `backup`); o subcomando `backup` e a opção `--version` continuam existindo, e a chamada sem subcomando sai com o código 2 | [Códigos de saída](../README.md#códigos-de-saída) |
| Variáveis de ambiente | Os nomes das oito variáveis, quais são obrigatórias, os valores padrão (`S3_PREFIX` vazio e `S3_REGION` igual a `auto`) e os separadores aceitos em `AGE_RECIPIENTS`. A configuração vem só de variáveis de ambiente, nunca de argumentos | [Variáveis de ambiente](../README.md#variáveis-de-ambiente) |
| Códigos de saída | O 0, o 1, o 2 e o 3 mantêm o significado, e só o 0 diz que o dump, a prova, a cifra e o envio deram certo. Um código novo nunca reaproveita um antigo | [Códigos de saída](../README.md#códigos-de-saída) |
| Nome do objeto | O formato `<S3_PREFIX><banco>/<AAAA-MM-DDTHH-MM-SSZ>-<6 hex>.pg<NN>.dump.age`, com a data em UTC e a troca dos caracteres de fora da lista por `_` | [Nome do objeto](../README.md#nome-do-objeto) |
| Arquivo enviado | Um dump no formato custom do `pg_dump`, cifrado com o age para as chaves de `AGE_RECIPIENTS`. Um backup feito por qualquer versão `1.x` abre com o bloco da recuperação do README | [Recuperar um backup](../README.md#recuperar-um-backup) |
| Acesso ao bucket | O programa só grava objetos novos: nunca lê, lista nem apaga o bucket, e por isso funciona com uma credencial só de gravação e com a trava do bucket | [Segurança](../README.md#segurança-credencial-mínima-e-trava-do-bucket) |
| Garantias de segurança | O dump nunca sai do contêiner sem cifra, a chave privada do age nunca é necessária onde o backup roda, e nenhuma senha ou chave aparece no log | [SECURITY.md](../SECURITY.md) |

## O que cada versão pode mudar

- **Major:** quebra um item do contrato, como tirar ou renomear uma variável, mudar o significado de um código de saída, mudar o nome do objeto ou o formato do arquivo de modo que a recuperação descrita na versão anterior não o abra, ou passar a exigir do bucket mais do que a gravação.
- **Minor:** acrescenta sem quebrar, como uma variável opcional ou a imagem de uma major nova do PostgreSQL, ou deixa de publicar a imagem de uma major que chegou ao fim de vida no PostgreSQL (veja a depreciação, abaixo).
- **Patch:** corrige, ou atualiza o que vem dentro da imagem (a versão menor do PostgreSQL, os pacotes do Debian, o age e o rclone), sem mudar o contrato.

## O que fica fora do contrato

Estes podem mudar em qualquer versão. Quando um deles muda de um jeito que quem usa nota, o CHANGELOG diz isso em "Alterado".

- **O texto do log.** As linhas de cada etapa, as mensagens de erro e a ajuda da linha de comando podem ser reescritas. Um script ou um alerta lê o código de saída, nunca o texto.
- **O que vem dentro da imagem.** As versões do Debian, do Python, do age, do rclone e a versão menor do PostgreSQL, o usuário que roda o programa e os caminhos dentro do contêiner.
- **Os módulos Python.** O Cópia Fiel é um programa, não uma biblioteca: o pacote `copiafiel` não é API, e nada nele é público além do que a linha de comando mostra.
- **O resto do repositório.** Os scripts, os workflows e os testes servem ao desenvolvimento e à publicação.

## Depreciação

Quando um item do contrato precisa sair ou mudar:

1. Uma versão minor o lista em "Obsoleto" no CHANGELOG, com o que usar no lugar, e ele continua funcionando; quando dá, o log avisa a cada execução que o usa.
2. Ele sai ou muda só na major seguinte, listado em "Removido" ou "Alterado" com o prefixo **Quebra de compatibilidade:**.

Uma correção de segurança pode pular o primeiro passo quando manter o comportamento antigo deixaria a falha aberta; o CHANGELOG diz isso em "Segurança".

A imagem de uma major do PostgreSQL deixa de sair numa versão minor, depois do fim de vida dessa major no PostgreSQL, anunciada em "Obsoleto" na minor anterior. As tags já publicadas continuam no registro, e a `pgNN` dela fica parada na última versão que a publicou.

## Quando uma versão sai

Uma versão leva o que chegou à `main`, num de dois ritmos:

- **Assim que a correção fica pronta:** uma vulnerabilidade numa versão publicada (pelo canal privado do [SECURITY.md](../SECURITY.md)), uma atualização da imagem base que corrige uma vulnerabilidade de severidade alta ou crítica, e uma versão que quebrou ou trouxe uma regressão.
- **Num ciclo de quatro semanas:** o resto, como a imagem base com digest novo, as correções sem urgência e as melhorias, espera no `[Unreleased]` do CHANGELOG e sai junto, no máximo quatro semanas depois de a mais antiga chegar à `main`. Uma versão minor com funcionalidade nova pode sair quando a spec dela termina e leva o que estava esperando.

Uma mudança só de ferramenta de desenvolvimento, de CI ou de documentação não gera versão sozinha: ela sai com a seguinte.
