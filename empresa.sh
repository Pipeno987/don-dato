#!/usr/bin/env bash
# Prepara y mantiene los datos de TU empresa (Excel o CSV). Guía paso a paso: docs/DATOS_PROPIOS.md
#
#   ./empresa.sh crear "Ferretería El Tornillo"   crea la carpeta donde van las planillas
#   ./empresa.sh leer ferreteria_el_tornillo      mira las planillas y escribe la ficha (un Excel que tú corriges);
#                                                 si ya existe, agrega lo nuevo sin perder lo que escribiste
#   ./empresa.sh revisar ferreteria_el_tornillo   revisa la ficha y cada fila de las planillas; no toca la base
#   ./instalar.sh --dominio ferreteria_el_tornillo   instala todo (una sola vez)
#   ./empresa.sh cargar ferreteria_el_tornillo    aplica planillas nuevas o cambios en la ficha
#   ./empresa.sh usuarios ferreteria_el_tornillo  crea las cuentas de la hoja «Usuarios»
#   ./empresa.sh probar ferreteria_el_tornillo    hace las preguntas de la ficha y compara las respuestas
#
# En Mac todo corre en Docker y se instala con «./empresa.sh instalar ferreteria_el_tornillo». En Windows: empresa.cmd
#
# Nada de esto usa internet ni envía datos; lo único que se descarga, la primera vez, son programas.
set -euo pipefail
cd "$(dirname "$0")"
DOCKER_MODE=0; if [[ $(uname) == Darwin || -n ${DON_DATO_DOCKER:-} ]]; then DOCKER_MODE=1; fi
export PATH=$HOME/.local/bin:$PATH

case ${1:-} in
  crear|leer|revisar|cargar|usuarios|probar) [[ -n ${2:-} ]] || { echo "Falta el nombre de la empresa" >&2; exit 2; } ;;
  instalar)
    [[ -n ${2:-} ]] || { echo "Falta el nombre de la empresa" >&2; exit 2; }
    if [[ $DOCKER_MODE == 0 ]]; then echo "En Linux se instala con: ./instalar.sh --dominio $2" >&2; exit 2; fi ;;
  *) sed -n '2,/^set/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 2 ;;
esac

if [[ $DOCKER_MODE == 1 ]]; then exec bash escritorio/empresa.sh "$@"; fi

if ! command -v uv >/dev/null; then
  echo "Falta uv, el programa que corre Python (de Astral). Se instala en ~/.local/bin, solo para tu usuario."
  read -r -p "¿Instalarlo? [s/N] " r; [[ $r =~ ^[sS] ]] || exit 1
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
fi
if [[ -d .venv ]]; then
  run=(uv run -q python -m empresa)
else   # antes de instalar: solo lo necesario para leer planillas, sin bajar los modelos
  run=(uv run -q --no-project --python 3.12 --with 'openpyxl>=3.1.5' --with 'pyyaml>=6.0.4' --with 'python-dotenv>=1.0'
       --with 'psycopg[binary]>=3.2' python -m empresa)
fi
"${run[@]}" "$@"

if [[ $1 == cargar ]]; then
  docker=(docker); docker info >/dev/null 2>&1 || docker=(sudo docker)
  echo; echo "Actualizando el asistente…"
  # la imagen lleva las definiciones de la ficha; el reinicio rearma lo que el modelo sabe de las tablas
  "${docker[@]}" compose up -d --build asistente >/dev/null 2>&1 || { echo "No se pudo actualizar: docker compose up -d --build asistente" >&2; exit 1; }
  "${docker[@]}" compose restart asistente >/dev/null 2>&1
  uv run -q python services/open-webui/configurar.py
  uv run -q python -m empresa usuarios "$2"
  echo; echo "Listo. El asistente ya responde con los datos nuevos. Para comprobarlo: ./empresa.sh probar $2"
fi
