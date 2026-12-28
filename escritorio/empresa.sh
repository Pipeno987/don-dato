#!/usr/bin/env bash
# empresa.sh en Mac: los mismos comandos, pero todo corre en Docker. Lo llama ../empresa.sh. En Windows: ../empresa.cmd
# (si cambias uno, cambia el otro).
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || { echo "Docker no responde. Abre Docker Desktop, espera a que parta y repite el comando." >&2; exit 1; }
export EMPRESA_CARPETA=$PWD EMPRESA_COMANDO=./empresa.sh
if [[ $(uname) == Darwin ]]; then EMPRESA_RAM_GB=$(( $(sysctl -n hw.memsize) / 1073741824 ))
else   # Linux, para pruebas (DON_DATO_DOCKER=1): los archivos deben quedar a nombre de quien lo corre
  EMPRESA_RAM_GB=$(awk '/MemTotal/ {printf "%d", $2/1048576 + 0.5}' /proc/meminfo) EMPRESA_USUARIO=$(id -u):$(id -g)
  export EMPRESA_USUARIO
fi
export EMPRESA_RAM_GB

sola() { docker compose --progress quiet -f escritorio/herramienta.yml run --rm herramienta "$@"; }
todo() { docker compose --progress quiet -f escritorio/empresa.yml "$@"; }
conectada() { todo run --rm herramienta "$@"; }
aplicar() {   # carga los datos y deja el chat al día
  conectada datos "$1"
  todo exec -T db bash /docker-entrypoint-initdb.d/02-endurecer.sh >/dev/null   # permisos finales, ya con todos los roles
  echo; echo "Levantando el chat. La primera vez descarga cerca de 500 MB; después tarda 1 o 2 minutos."
  todo up -d --wait --force-recreate asistente
  todo up -d --wait
  conectada cuentas "$1"
}

if ! docker image inspect don-dato/asistente:empresa >/dev/null 2>&1; then
  echo "La primera vez se prepara el programa: descarga cerca de 1 GB y tarda varios minutos."
  docker compose -f escritorio/herramienta.yml build herramienta
fi
case $1 in
  crear|leer|revisar) sola "$@" ;;
  instalar) sola preparar "$2"; docker compose -f escritorio/empresa.yml build asistente; aplicar "$2"; conectada listo "$2" ;;
  cargar) sola instalada "$2"; aplicar "$2"; conectada listo "$2" ;;
  usuarios|probar) sola instalada "$2"; conectada "$@" ;;
esac
