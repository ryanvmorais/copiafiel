# Política de segurança

## O que recebe correção

Só a versão mais recente recebe correção de segurança: ela entra na `main` e sai numa imagem nova.

| O quê                         | Suportado |
| ----------------------------- | --------- |
| a `main` e a imagem mais nova | sim       |
| imagens anteriores e forks    | não       |

## Como relatar uma vulnerabilidade

Relate problemas de segurança no próprio Cópia Fiel **em privado**, pelos avisos de segurança do GitHub: abra a aba **Security and quality** do repositório e escolha **Report a vulnerability**, ou vá direto ao [formulário de relato privado](https://github.com/ryanvmorais/copiafiel/security/advisories/new). Não abra issue nem pull request público para isso.

Inclua o necessário para reproduzir: a versão da imagem ou o commit, o arquivo e a linha, o que esperava e o que aconteceu, e o impacto que você enxerga. Se precisar demonstrar o problema, use um banco e um bucket seus, criados para o teste, nunca dados reais.

Nós nos comprometemos a **confirmar o recebimento em até 7 dias** e a enviar uma primeira avaliação em até 14.

## Política de divulgação

Seguimos a divulgação coordenada. A correção é preparada em privado, publicada, e só então o aviso é divulgado; o prazo máximo é de **90 dias** a partir do relato, menos quando a correção ficar pronta antes. Damos o crédito ao relator no aviso, a menos que ele peça para não aparecer.

## Escopo

O Cópia Fiel lida com o que há de mais sensível num projeto: a URL de conexão do banco, as credenciais do armazenamento e o próprio conteúdo do banco. Ele cifra o dump com a chave pública do age antes de enviá-lo, e a chave privada nunca precisa estar onde ele roda.

**Relate aqui** (vulnerabilidade no próprio Cópia Fiel):

- um dump, ou parte dele, que chegue ao armazenamento sem cifra, ou que fique em claro no contêiner depois da execução;
- uma senha ou chave de acesso que apareça no log, numa mensagem de erro ou num arquivo;
- um caminho em que a chave privada do age passe a ser necessária no contêiner;
- um caminho em que o conteúdo do dump, na prova de restauração, rode como superusuário ou alcance as credenciais do programa;
- uma execução que apague ou sobrescreva um objeto que já estava no bucket;
- um workflow que dê a um pull request vindo de fork acesso a segredo ou a uma permissão de escrita;
- uma Action que não esteja fixada por SHA completo;
- uma dependência ou uma imagem publicada com vulnerabilidade conhecida que a verificação do CI deixe passar.

**Não é vulnerabilidade no Cópia Fiel:**

- uma falha no PostgreSQL, no age, no rclone ou na imagem base do Debian: relate a quem mantém o projeto afetado;
- a configuração da sua conta no Railway ou no armazenamento (um bucket público, uma credencial com mais permissão do que a documentação pede): se a documentação induzir ao erro, abra uma issue comum.
