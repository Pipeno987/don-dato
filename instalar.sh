#!/usr/bin/env bash
# Instalador de IA local para pymes en un equipo Debian 13 / Ubuntu 24.04 (x86_64).
#
# Deja corriendo el sistema completo para UNA empresa (dominios/<nombre>): Docker, Ollama con su modelo, la base,
# el asistente y Open WebUI. Se corre como usuario normal desde la carpeta del repositorio; pide sudo para lo que
# toca el sistema y muestra antes cada cambio. Se puede volver a correr: lo ya hecho se salta.
#
# Uso:
#   ./instalar.sh --dominio NOMBRE [--demo] [--modelos DIR] [--hf DIR] [--modelo NOMBRE] [--si]
#
#   --dominio NOMBRE   qué instalar (carpeta de dominios/). Obligatorio. Hay dos ejemplos:
#                        fruticola   empresa con datos ficticios (con --demo, los genera)
#                        censo       Censo 2024 de Chile, datos reales (los descarga del INE, ~480 MB)
#                      Para usar tus propios datos, primero prepárala con ./empresa.sh (docs/DATOS_PROPIOS.md)
#   --demo             genera los datos ficticios de la frutícola
#   --modelos DIR      carpeta de modelos de Ollama (blobs/ y manifests/) en un disco o USB: copia solo los que
#                      se usan, sin descargarlos de internet
#   --hf DIR           carpeta de Hugging Face (hub/) con el reranker y el detector de datos personales
#   --modelo NOMBRE    fuerza el modelo de lenguaje (por defecto lo elige según la RAM)
#   --si               no pregunta (para pruebas automáticas)
#
# Si los puertos 3000 (chat) o 5432 (base) están ocupados:  WEBUI_PORT=3001 POSTGRES_PORT=5433 ./instalar.sh …
#
# Sin --modelos ni --hf, los modelos se descargan de internet (unos 27 GB con el modelo grande, 11 GB con el chico). Ningún dato de la
# empresa sale del equipo: solo se descargan programas y modelos.

if [[ $(uname) != Linux ]]; then
  echo "instalar.sh es para Linux. En Mac, con tus datos: ./empresa.sh instalar <empresa> (guía: docs/DATOS_PROPIOS.md);" >&2
  echo "para probar las demos: demo/README.md" >&2
  exit 2
fi
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
REPO=$PWD

DOMAIN="" DEMO=0 MODELS_DIR="" HF_DIR="" LLM="" YES=0
while [[ $# -gt 0 ]]; do
  case $1 in
    --dominio) DOMAIN=$2; shift 2 ;;
    --demo) DEMO=1; shift ;;
    --modelos) MODELS_DIR=$(readlink -f "$2"); shift 2 ;;
    --hf) HF_DIR=$(readlink -f "$2"); shift 2 ;;
    --modelo) LLM=$2; shift 2 ;;
    --si) YES=1; shift ;;
    -h|--help) sed -n '2,/^$/p' "$0"; exit 0 ;;
    *) echo "Opción desconocida: $1" >&2; exit 2 ;;
  esac
done
[[ -n $DOMAIN && -f dominios/$DOMAIN/dominio.yml ]] || {
  echo "Falta --dominio, o esa empresa no existe en dominios/." >&2
  echo "  Con datos ficticios (frutícola):   ./instalar.sh --dominio fruticola --demo" >&2
  echo "  Con datos reales (Censo 2024):     ./instalar.sh --dominio censo" >&2
  echo "  Con los datos de tu empresa:       primero ./empresa.sh (guía: docs/DATOS_PROPIOS.md)" >&2
  exit 2
}
# Una instalación, un conjunto de datos: las demos traen usuarios de prueba y no deben quedar junto a datos de una empresa.
BEFORE=$(sed -n 's/^DOMINIOS=//p' .env 2>/dev/null || true)
if [[ -n $BEFORE && $BEFORE != "$DOMAIN" ]]; then
  echo "Aquí ya está instalado «$BEFORE», y cada instalación atiende un solo conjunto de datos." >&2
  if [[ $BEFORE == fruticola || $BEFORE == censo ]]; then
    echo "Para reemplazar esa demo (borra sus datos, sus usuarios y sus conversaciones):" >&2
    echo "  docker compose down -v && rm .env && ./instalar.sh --dominio $DOMAIN" >&2
  else
    echo "No es una demo: puede tener usuarios y conversaciones reales. Usa otro equipo, o lee antes docs/OPERACION.md §4" >&2
    echo "(respaldos) y §8 si quieres reemplazarlo." >&2
  fi
  exit 2
fi

paso() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
info() { printf '   %s\n' "$*"; }
falla() { printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
confirmar() {  # confirmar "pregunta"  → 0 si sí
  [[ $YES == 1 ]] && return 0
  read -r -p "   $1 [s/N] " r; [[ $r =~ ^[sS] ]]
}
EMBED=bge-m3

# ------------------------------------------------------------------------------------------- 1. el equipo
paso "1. Revisando el equipo"
[[ $(uname -m) == x86_64 ]] || falla "solo se probó en x86_64"
. /etc/os-release; info "Sistema: $PRETTY_NAME"
[[ $ID == debian || $ID == ubuntu ]] || falla "solo Debian o Ubuntu"
[[ -d /run/systemd/system ]] || falla "se necesita systemd (en WSL2: systemd=true en /etc/wsl.conf)"
grep -qi microsoft /proc/version && info "WSL2: no se ha probado; puede fallar."
[[ $EUID != 0 ]] || falla "córrelo como usuario normal con sudo, no como root"
grep -qw avx2 /proc/cpuinfo || falla "el procesador no tiene AVX2 (Ollama sería demasiado lento)"
CORES=$(nproc); RAM_GB=$(awk '/MemTotal/ {printf "%d", $2/1024/1024 + 0.5}' /proc/meminfo)
GPU=$(lspci 2>/dev/null | grep -Ei 'vga|3d|display' | grep -Eiow 'nvidia|amd|ati|intel' | head -1 | tr a-z A-Z || true)
DISK_GB=$(df -BG --output=avail "$REPO" | tail -1 | tr -dc 0-9)
info "Procesador: $CORES hilos · RAM: $RAM_GB GB · GPU: ${GPU:-ninguna} · disco libre: $DISK_GB GB"
if [[ -z $LLM ]]; then
  if (( RAM_GB >= 30 )); then LLM=qwen3.6:35b; else LLM=qwen3.5:9b; fi
fi
info "Modelo de lenguaje: $LLM"
(( RAM_GB >= 15 )) || falla "se necesitan al menos 16 GB de RAM"
[[ $LLM == *:35b* ]] && (( RAM_GB < 30 )) && falla "$LLM necesita 32 GB de RAM"
[[ -z $GPU ]] && info "Sin GPU: cada respuesta tardará minutos. Sirve solo para probar la instalación."
# modelos (27 u 11 GB) + imágenes de Docker, Ollama con ROCm o CUDA, entorno de Python, datos y respaldos
if [[ $LLM == *:35b* ]]; then NEED_GB=50; else NEED_GB=35; fi
if [[ -f .env ]]; then NEED_GB=10; fi   # reinstalación: lo pesado ya está descargado
if [[ $DOMAIN == censo ]]; then NEED_GB=$((NEED_GB + 7)); fi   # 18,5 millones de personas en la base, más las descargas
(( DISK_GB >= NEED_GB )) || falla "se necesitan al menos $NEED_GB GB libres en el disco"
if [[ ! -f .env ]]; then
  for v in WEBUI_PORT:3000 POSTGRES_PORT:5432; do
    name=${v%:*}; port=${!name:-${v#*:}}
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      falla "el puerto $port ya está en uso. Elige otro, por ejemplo: $name=$((port + 1)) $0 …"
    fi
  done
fi

# ------------------------------------------------------------------------------------------- 2. Docker
paso "2. Docker"
missing=()
for t in curl:curl zstd:zstd rsync:rsync python3:python3 lspci:pciutils; do
  command -v "${t%:*}" >/dev/null || missing+=("${t#*:}")
done
if (( ${#missing[@]} )); then
  info "Se instalan con apt las herramientas que faltan: ${missing[*]}"
  sudo apt-get update -q
  sudo apt-get install -y -q "${missing[@]}"
fi
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  info "ya instalado: $(docker --version)"
else
  # En Ubuntu 24.04 «docker-compose» es la versión 1, sin el comando «docker compose»; la 2 es docker-compose-v2.
  # En Debian 13 «docker-compose» ya es la versión 2.
  sudo apt-get update -q
  if apt-cache show docker-compose-v2 >/dev/null 2>&1; then COMPOSE=docker-compose-v2; else COMPOSE=docker-compose; fi
  info "Se instalarán con apt: docker.io, $COMPOSE, docker-buildx (repositorios de $ID)."
  confirmar "¿Instalar Docker?" || falla "Docker es necesario"
  sudo apt-get install -y -q docker.io "$COMPOSE" docker-buildx
  sudo systemctl enable --now docker
fi
if ! id -nG "$USER" | grep -qw docker; then
  info "Se agrega $USER al grupo docker (vale desde la próxima sesión)."
  sudo usermod -aG docker "$USER"
fi
DOCKER=(docker); docker info >/dev/null 2>&1 || DOCKER=(sudo docker)
"${DOCKER[@]}" compose version >/dev/null 2>&1 || falla "falta Docker Compose v2 (el comando «docker compose»)"

# ------------------------------------------------------------------------------------------- 3. Ollama
paso "3. Ollama"
if command -v ollama >/dev/null; then
  info "ya instalado: $(ollama --version 2>&1 | tail -1)"
else
  info "Se instalará con el instalador oficial de ollama.com (detecta la GPU e instala ROCm o CUDA)."
  confirmar "¿Instalar Ollama?" || falla "Ollama es necesario"
  curl -fsSL https://ollama.com/install.sh | sh
fi
DROPIN=/etc/systemd/system/ollama.service.d/ia-local.conf
# El prompt del asistente llega a ~9.000 tokens: el contexto por omisión de Ollama (4.096 sin GPU) lo rechaza.
if [[ $LLM == *:35b* ]]; then CTX=32768; else CTX=16384; fi
WANT=$'[Service]\n# Sin servicios en la nube; modelos siempre cargados (la primera pregunta no espera la carga);\n# contexto para el prompt del asistente (capa semántica + esquema)\nEnvironment="OLLAMA_NO_CLOUD=1"\nEnvironment="OLLAMA_KEEP_ALIVE=-1"\nEnvironment="OLLAMA_CONTEXT_LENGTH='"$CTX"'"'
# La caché de prompts del motor crece hasta 8 GB por omisión y le quita la RAM al modelo (DECISIONES §16).
WANT+=$'\n# Tope de la caché de prompts, en MiB\nEnvironment="LLAMA_ARG_CACHE_RAM=2048"'
# RX 7600 (gfx1102): el ROCm 7.2.1 que trae Ollama falla con flash attention («3333…»); se usa el código de gfx1100
# (ggml-org/llama.cpp#34186, DECISIONES §16).
if grep -qs 'gfx_target_version 110002' /sys/class/kfd/kfd/topology/nodes/*/properties; then
  WANT+=$'\n# RX 7600: evita una falla de ROCm 7.2.1 (DECISIONES §16)\nEnvironment="HSA_OVERRIDE_GFX_VERSION=11.0.0"'
fi
if [[ "$(sudo cat $DROPIN 2>/dev/null)" != "$WANT" ]]; then
  info "Configuración del servicio: $DROPIN (sin nube, modelos siempre cargados, contexto de $CTX tokens)"
  sudo mkdir -p "$(dirname $DROPIN)"
  printf '%s\n' "$WANT" | sudo tee $DROPIN >/dev/null
  sudo systemctl daemon-reload && sudo systemctl restart ollama
fi
for _ in $(seq 30); do curl -fs http://127.0.0.1:11434/api/version >/dev/null && break; sleep 1; done
curl -fs http://127.0.0.1:11434/api/version >/dev/null || falla "Ollama no responde en 127.0.0.1:11434"

# Carpeta de modelos del servicio (la de OLLAMA_MODELS si está fijada, si no la del usuario ollama)
OLLAMA_DIR=$(systemctl show ollama -p Environment --value | tr ' ' '\n' | sed -n 's/^OLLAMA_MODELS=//p')
OLLAMA_DIR=${OLLAMA_DIR:-/usr/share/ollama/.ollama/models}
copy_model() {  # copy_model nombre:tag  → copia manifiesto y blobs desde MODELS_DIR
  local name=${1%%:*} tag=${1#*:}; [[ $tag == "$1" ]] && tag=latest
  local man=manifests/registry.ollama.ai/library/$name/$tag
  [[ -f $MODELS_DIR/$man ]] || return 1
  python3 - "$MODELS_DIR/$man" > /tmp/ia-local-blobs <<'EOF'
import json, sys
m = json.load(open(sys.argv[1]))
for d in [m["config"]["digest"]] + [l["digest"] for l in m["layers"]]:
    print("blobs/" + d.replace(":", "-"))
EOF
  echo "$man" >> /tmp/ia-local-blobs
  sudo rsync -a --files-from=/tmp/ia-local-blobs "$MODELS_DIR/" "$OLLAMA_DIR/"
  sudo chown -R ollama:ollama "$OLLAMA_DIR" 2>/dev/null || true
}
for m in "$LLM" "$EMBED"; do
  if ollama list | awk 'NR>1 {print $1}' | grep -qx "${m}$( [[ $m == *:* ]] || echo ':latest')"; then
    info "$m: ya está"
  elif [[ -n $MODELS_DIR ]] && copy_model "$m"; then
    info "$m: copiado desde $MODELS_DIR"
  else
    info "$m: descargando (puede tardar)"; ollama pull "$m"
  fi
done
sudo systemctl restart ollama
for _ in $(seq 30); do curl -fs http://127.0.0.1:11434/api/version >/dev/null && break; sleep 1; done
ollama list | grep -q "^${LLM%%:*}" || falla "el modelo $LLM no quedó disponible"

# ------------------------------------------------------------------------------------------- 4. cortafuegos
paso "4. Cortafuegos"
if command -v ufw >/dev/null && sudo ufw status | grep -q "Status: active"; then
  if sudo ufw status | grep -q "11434.*172.16.0.0/12"; then info "regla para Ollama: ya está"
  else
    info "ufw activo: se permite a los contenedores (172.16.0.0/12) llegar a Ollama en 172.17.0.1:11434"
    sudo ufw allow in from 172.16.0.0/12 to 172.17.0.1 port 11434 proto tcp comment 'Ollama para contenedores Docker'
  fi
else
  info "ufw no está activo: no se cambia nada"
fi

# ------------------------------------------------------------------------------------------- 5. .env
paso "5. Configuración (.env)"
if [[ -f .env ]]; then
  info ".env ya existe: no se toca (salvo modelo y dominio)"
else
  # solo .env queda privado (600); el resto de las carpetas lo leen contenedores con otro usuario
  (umask 077; python3 - "$DOMAIN") <<'EOF'
import re, secrets, sys
from pathlib import Path

s = Path(".env.example").read_text(encoding="utf-8")
# cada clave "cambiar…" pasa a ser un secreto aleatorio distinto
s = re.sub(r"^([A-Z_]+(?:PASSWORD|_KEY|_SECRET))=cambiar\S*$", lambda m: f"{m.group(1)}={secrets.token_urlsafe(24)}", s, flags=re.M)
repo = Path.cwd()
for key, value in {"HF_HOME": repo / "data" / "huggingface", "RESPALDO_DIR": repo / "data" / "respaldos",
                   "DATA_RAW_DIR": repo / "data" / "raw"}.items():
    s = re.sub(rf"^{key}=.*$", f"{key}={value}", s, flags=re.M)
Path(".env").write_text(s, encoding="utf-8")
EOF
  info ".env creado con claves aleatorias (permisos 600). La clave del administrador está en WEBUI_ADMIN_PASSWORD."
fi
setenv() {
  local v; v=$(printf '%s' "$2" | sed 's/[&|\\]/\\&/g')   # el nombre de la empresa puede traer &
  if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$v|" .env; else echo "$1=$2" >> .env; fi
}
yml() { sed -n "s/^$1: *//p" "dominios/$DOMAIN/dominio.yml" | head -1; }
setenv LLM_MODEL "$LLM"
setenv DOMINIOS "$DOMAIN"
# el censo se instala solo con datos del INE; los reclamos ficticios son para las evaluaciones del piloto
if [[ $DOMAIN == censo ]]; then setenv DOMINIO_VARIANTE solo_reales; fi
setenv WEBUI_NOMBRE "\"IA local · $(yml nombre)\""
setenv WEBUI_MODELO "$(yml modelo_id)"
if [[ -n ${POSTGRES_PORT:-} ]]; then setenv POSTGRES_PORT "$POSTGRES_PORT"; fi
if [[ -n ${WEBUI_PORT:-} ]]; then
  setenv WEBUI_PORT "$WEBUI_PORT"
  sed -i -E "s|^(WEBUI_ORIGENES=\"?)http://localhost:[0-9]*|\1http://localhost:$WEBUI_PORT|" .env
fi
# con la VPN, WEBUI_ORIGENES trae dos direcciones separadas por «;»: sin comillas, bash lo toma como dos comandos
sed -i 's|^WEBUI_ORIGENES=\([^"].*;.*\)$|WEBUI_ORIGENES="\1"|' .env
set -a; . ./.env; set +a
mkdir -p "$HF_HOME" "$RESPALDO_DIR" "$DATA_RAW_DIR"
chmod 700 "$RESPALDO_DIR"   # respaldos: solo el dueño (el contenedor de mantención escribe como root)

# ------------------------------------------------------------------------------------------- 6. Python y modelos de apoyo
paso "6. Python (uv) y modelos de apoyo"
export PATH=$HOME/.local/bin:$PATH
if ! command -v uv >/dev/null; then
  info "Se instalará uv (gestor de Python de Astral) en ~/.local/bin, solo para este usuario."
  confirmar "¿Instalar uv?" || falla "uv es necesario para cargar datos"
  curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
fi
uv sync -q
for repo_id in BAAI/bge-reranker-v2-m3 urchade/gliner_multi_pii-v1 microsoft/mdeberta-v3-base; do
  dir=models--${repo_id//\//--}
  if [[ -d $HF_HOME/hub/$dir/snapshots ]]; then info "$repo_id: ya está"
  elif [[ -n $HF_DIR && -d $HF_DIR/hub/$dir ]]; then
    rsync -a "$HF_DIR/hub/$dir" "$HF_HOME/hub/"; info "$repo_id: copiado desde $HF_DIR"
  else
    info "$repo_id: descargando"
    # de mdeberta GLiNER solo usa la configuración y el tokenizador (4 MB); sus pesos pesan 3,4 GB
    if [[ $repo_id == microsoft/mdeberta-v3-base ]]; then ONLY="['*.json', 'spm.model']"; else ONLY=None; fi
    HF_HUB_OFFLINE=0 uv run python -c "from huggingface_hub import snapshot_download as d; d('$repo_id', allow_patterns=$ONLY)" >/dev/null
  fi
done

# el asistente corre como el usuario 10001 dentro del contenedor: debe poder leer los modelos (son públicos)
chmod -R a+rX "$HF_HOME" "$DATA_RAW_DIR"

if [[ -f data/$DOMAIN/ficha.xlsx ]]; then   # empresa propia: si algo falta, mejor saberlo antes de levantar todo
  info "Revisando la ficha y las planillas de la empresa"
  INSTALANDO=1 uv run python -m empresa revisar "$DOMAIN" || falla "hay que corregir la ficha o las planillas (ver arriba)"
fi

# ------------------------------------------------------------------------------------------- 7. servicios
paso "7. Servicios (docker compose)"
"${DOCKER[@]}" compose up -d --build --quiet-pull 2>&1 | grep -v -E '^ *(#|=>)' | tail -5
for _ in $(seq 90); do
  st=$("${DOCKER[@]}" compose ps --format '{{.Service}} {{.Health}}' | awk '$2 != "" && $2 != "healthy"' | wc -l)
  [[ $st == 0 ]] && break; sleep 2
done
"${DOCKER[@]}" compose ps --format '   {{.Service}}: {{.Status}}'

# ------------------------------------------------------------------------------------------- 8. datos
paso "8. Datos de $DOMAIN"
if [[ $DEMO == 1 && -f dominios/$DOMAIN/generar_datos.py ]]; then
  info "Generando datos ficticios"; uv run python -m "dominios.$DOMAIN.generar_datos"
fi
if [[ $DOMAIN == censo ]]; then
  uv run python -m ingest.censo.descargar || falla "no se pudieron bajar los datos del INE (ver arriba)"
  info "Cargando 18,5 millones de personas (varios minutos) y comparando con las cifras oficiales"
  uv run python -m ingest.censo.cargar || falla "la carga del censo no pasó la validación (ver arriba)"
fi
if [[ -f dominios/$DOMAIN/carga.yml ]]; then
  uv run python -m ingest.planillas "$DOMAIN" || falla "las planillas no pasaron la validación (ver arriba)"
fi
if [[ -f dominios/$DOMAIN/documentos.jsonl || $DOMAIN == censo ]]; then
  info "Indexando documentos (con datos personales enmascarados)"
  uv run python -W ignore -m rag.ingesta "$DOMAIN"
else
  uv run python -m rag.esquema >/dev/null   # vacío: lo esperan el asistente y los respaldos
fi
# recién ahora existe el rol rag_lector y se le pueden aplicar todos los límites
"${DOCKER[@]}" compose exec -T db bash /docker-entrypoint-initdb.d/02-endurecer.sh >/dev/null
"${DOCKER[@]}" compose restart asistente >/dev/null   # rearma el contexto con las tablas ya cargadas

# ------------------------------------------------------------------------------------------- 9. Open WebUI
paso "9. Usuarios y modelo en Open WebUI"
for _ in $(seq 60); do curl -fs "http://localhost:${WEBUI_PORT:-3000}/health" >/dev/null && break; sleep 2; done
uv run python services/open-webui/configurar.py
if [[ -f data/$DOMAIN/ficha.xlsx ]]; then uv run python -m empresa usuarios "$DOMAIN"; fi

paso "Listo"
info "Chat: http://localhost:${WEBUI_PORT:-3000}  (administrador: $WEBUI_ADMIN_EMAIL; clave en .env)"
CONFIG=dominios/$DOMAIN/dominio.yml
if [[ -n ${DOMINIO_VARIANTE:-} && -f dominios/$DOMAIN/dominio.$DOMINIO_VARIANTE.yml ]]; then CONFIG=dominios/$DOMAIN/dominio.$DOMINIO_VARIANTE.yml; fi
mapfile -t KEYS < <(sed -n 's/.*clave: *\(PRUEBA_[A-Z_]*\).*/\1/p' "$CONFIG")
if (( ${#KEYS[@]} )); then
  info "Usuarios de prueba (la clave de cada uno está en .env):"
  for k in "${KEYS[@]}"; do e=${k}_EMAIL; info "  ${!e}  →  ${k}_PASSWORD"; done
  info "Para ver una clave: grep ${KEYS[0]} .env"
fi
if [[ -f data/$DOMAIN/ficha.xlsx ]]; then
  info "Comprueba las respuestas con las preguntas de tu ficha:  ./empresa.sh probar $DOMAIN"
fi
info "Acceso desde otros equipos por VPN: docs/OPERACION.md §5 (Tailscale)."
info "Respaldos diarios en $RESPALDO_DIR: muévelos a un disco externo o NAS cifrado (docs/OPERACION.md §4)."
