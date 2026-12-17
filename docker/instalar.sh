#!/usr/bin/env bash
#
# Prepara a imagem oficial do PostgreSQL para o copiafiel: aplica as correções do Debian, instala o
# que ela não traz (o python3 e os certificados do Debian, o age e o rclone) e apaga o gosu, que
# só o entrypoint original usa. Roda como root, uma vez, no `RUN` dos quatro
# docker/pgNN/Dockerfile. O age e o rclone vêm das releases oficiais, com o SHA-256 conferido
# contra o valor escrito aqui: um hash diferente faz a construção da imagem falhar.
#
# Fica em shell, e não em Python, porque é ele que instala o python3 da imagem.
#
# Versões fora do Dependabot: ao subir uma, troque a versão e o hash juntos, depois da espera de
# 7 dias do projeto, conferindo o hash no SHA256SUMS da release (rclone) ou no digest do asset na
# página da release (age, que não publica SHA256SUMS).

set -euo pipefail

readonly AGE_VERSAO="v1.4.0"
readonly AGE_SHA256="63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd"
readonly RCLONE_VERSAO="v1.76.1"
readonly RCLONE_SHA256="76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31"

# Onde os executáveis ficam: já está no PATH da imagem.
readonly DESTINO="/usr/local/bin"

#######################################
# Aplica as correções do Debian, instala os pacotes sem recomendações e apaga as listas do apt.
# A imagem oficial é construída de tempos em tempos, e uma correção de segurança do Debian pode
# sair depois dela: o upgrade a traz em toda construção. Os certificados servem ao download daqui
# e ao rclone, que fala HTTPS com o bucket.
# Arguments:
#   Nenhum.
#######################################
instalar_pacotes() {
  apt-get update
  apt-get upgrade -y
  apt-get install -y --no-install-recommends \
    ca-certificates \
    python3
  rm -rf /var/lib/apt/lists/*
}

#######################################
# Baixa um arquivo e confere o SHA-256 dele.
# O download usa o python3 recém-instalado, para a imagem não ganhar o curl só para isso.
# Arguments:
#   A URL, o caminho de destino e o SHA-256 esperado.
# Returns:
#   Diferente de 0 quando o download falha ou o hash diverge.
#######################################
baixar_conferido() {
  local url
  local arquivo
  local esperado
  url="$1"
  arquivo="$2"
  esperado="$3"

  python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' \
    "${url}" "${arquivo}"
  echo "${esperado}  ${arquivo}" | sha256sum --check --strict
}

#######################################
# Instala o age e o age-keygen.
# Globals:
#   AGE_VERSAO, AGE_SHA256 e DESTINO.
# Arguments:
#   A pasta de trabalho.
#######################################
instalar_age() {
  local trabalho
  local pacote
  trabalho="$1"
  pacote="${trabalho}/age.tar.gz"

  baixar_conferido \
    "https://github.com/FiloSottile/age/releases/download/${AGE_VERSAO}/age-${AGE_VERSAO}-linux-amd64.tar.gz" \
    "${pacote}" "${AGE_SHA256}"
  tar -xzf "${pacote}" -C "${trabalho}"
  install -m 0755 "${trabalho}/age/age" "${trabalho}/age/age-keygen" "${DESTINO}/"
}

#######################################
# Instala o rclone.
# O pacote é um zip, aberto pelo zipfile do python3, sem instalar o unzip.
# Globals:
#   RCLONE_VERSAO, RCLONE_SHA256 e DESTINO.
# Arguments:
#   A pasta de trabalho.
#######################################
instalar_rclone() {
  local trabalho
  local pacote
  local pasta
  trabalho="$1"
  pacote="${trabalho}/rclone.zip"
  pasta="rclone-${RCLONE_VERSAO}-linux-amd64"

  baixar_conferido \
    "https://github.com/rclone/rclone/releases/download/${RCLONE_VERSAO}/${pasta}.zip" \
    "${pacote}" "${RCLONE_SHA256}"
  python3 -m zipfile -e "${pacote}" "${trabalho}"
  install -m 0755 "${trabalho}/${pasta}/rclone" "${DESTINO}/"
}

#######################################
# Apaga o gosu da imagem base.
# Só o entrypoint original o usa, para descer de root a postgres; a imagem do copiafiel troca o
# entrypoint e já roda como postgres. Fora, o binário não carrega as falhas do Go com que foi
# compilado.
# Globals:
#   DESTINO.
# Arguments:
#   Nenhum.
#######################################
remover_gosu() {
  rm "${DESTINO}/gosu"
}

# Os pacotes do Debian primeiro (o python3 baixa o resto), depois o age e o rclone numa pasta de
# trabalho que sai no fim, e por último a versão de cada ferramenta.
main() {
  local trabalho

  instalar_pacotes
  remover_gosu
  trabalho="$(mktemp -d)"
  instalar_age "${trabalho}"
  instalar_rclone "${trabalho}"
  rm -rf "${trabalho}"

  # Cada ferramenta responde antes de a imagem existir.
  python3 --version
  age --version
  rclone version
}

main "$@"
