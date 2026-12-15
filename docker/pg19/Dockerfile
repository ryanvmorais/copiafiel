# Imagem do copiafiel para uma major do PostgreSQL: a da pasta. Parte da imagem oficial dessa
# major, que traz o pg_dump, o pg_restore, o initdb e o pg_ctl da mesma versão do servidor, e
# acrescenta o python3 do Debian, o age e o rclone. Os quatro docker/pgNN/Dockerfile só diferem
# no FROM (tests/test_docker.py confere). Constrói-se da raiz do repositório:
#   docker build -f docker/pgNN/Dockerfile -t copiafiel:pgNN .

# A tag nomeia a major e o Debian 13 (trixie), cujo python3 é o piso do projeto; o digest fixa a
# imagem, e o Dependabot o atualiza.
FROM postgres:19-trixie@sha256:4ea94de574c17f0372722806c949757050fbb1cd7648410fe45d6bba275cc00e

# Roda como root: instala pacotes do Debian e grava em /usr/local/bin.
COPY --chmod=0755 docker/instalar.sh /tmp/instalar.sh
RUN /tmp/instalar.sh && rm /tmp/instalar.sh

WORKDIR /app
COPY copiafiel/ /app/copiafiel/

# O usuário da imagem base (UID 999): o initdb recusa rodar como root, e nada da execução
# precisa dele.
USER postgres

# Troca o entrypoint da imagem base, que sobe um servidor. Sem argumento, o serviço de cron roda o
# backup; o copiafiel chamado direto, sem subcomando, continua saindo com o código 2.
ENTRYPOINT ["python3", "-m", "copiafiel"]
CMD ["backup"]
