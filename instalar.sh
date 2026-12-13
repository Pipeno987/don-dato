#!/usr/bin/env bash
# Instalador de IA local para pymes en un equipo Debian 13 / Ubuntu 24.04 (x86_64).
#
# Deja corriendo el sistema completo para UNA empresa (dominios/<nombre>): Docker, Ollama con su modelo, la base,
# el asistente y Open WebUI. Se corre como usuario normal desde la carpeta del repositorio; pide sudo para lo que
# toca el sistema y muestra antes cada cambio. Se puede volver a correr: lo ya hecho se salta.
#
# Uso:
#   ./instalar.sh --dominio fruticola [--demo] [--modelos DIR] [--hf DIR] [--modelo NOMBRE] [--si]
#
#   --dominio NOMBRE   empresa a instalar (carpeta de dominios/). Obligatorio.
#   --demo             genera los datos ficticios del dominio (solo dominios de ejemplo, p. ej. fruticola)
#   --modelos DIR      carpeta de modelos de Ollama (blobs/ y manifests/) en un disco o USB: copia solo los que
#                      se usan, sin descargarlos de internet
#   --hf DIR           carpeta de Hugging Face (hub/) con el reranker y el detector de datos personales
#   --modelo NOMBRE    fuerza el modelo de lenguaje (por defecto lo elige según la RAM)
#   --si               no pregunta (para pruebas automáticas)
#
# Sin --modelos ni --hf, los modelos se descargan de internet (unos 25 GB con el modelo grande). Ningún dato de la
# empresa sale del equipo: solo se descargan programas y modelos.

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
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "Opción desconocida: $1" >&2; exit 2 ;;
  esac
done
[[ -n $DOMAIN && -f dominios/$DOMAIN/dominio.yml ]] || { echo "Falta --dominio (una carpeta de dominios/ con dominio.yml)" >&2; exit 2; }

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
[[ $LLM == qwen3.6:35b ]] && (( RAM_GB < 30 )) && falla "$LLM necesita 32 GB de RAM"
[[ -z $GPU ]] && info "Sin GPU: cada respuesta tardará minutos. Sirve solo para probar la instalación."
(( DISK_GB >= 40 )) || falla "se necesitan al menos 40 GB libres en el disco"

# ------------------------------------------------------------------------------------------- 2. Docker
paso "2. Docker"
if command -v docker >/dev/null && docker compose version >/dev/null 2>&1; then
  info "ya instalado: $(docker --version)"
else
  info "Se instalarán con apt: docker.io, docker-compose, docker-buildx (repositorios de $ID)."
  confirmar "¿Instalar Docker?" || falla "Docker es necesario"
  sudo apt-get update -q
  sudo apt-get install -y -q docker.io docker-compose docker-buildx curl zstd rsync python3
  sudo systemctl enable --now docker
fi
if ! id -nG "$USER" | grep -qw docker; then
  info "Se agrega $USER al grupo docker (vale desde la próxima sesión)."
  sudo usermod -aG docker "$USER"
fi
DOCKER=(docker); docker info >/dev/null 2>&1 || DOCKER=(sudo docker)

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
if [[ $LLM == qwen3.6:35b ]]; then CTX=32768; else CTX=16384; fi
WANT=$'[Service]\n# Sin servicios en la nube; modelos siempre cargados (la primera pregunta no espera la carga);\n# contexto para el prompt del asistente (capa semántica + esquema)\nEnvironment="OLLAMA_NO_CLOUD=1"\nEnvironment="OLLAMA_KEEP_ALIVE=-1"\nEnvironment="OLLAMA_CONTEXT_LENGTH='"$CTX"'"'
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
setenv() { grep -q "^$1=" .env && sed -i "s|^$1=.*|$1=$2|" .env || echo "$1=$2" >> .env; }
setenv LLM_MODEL "$LLM"
setenv DOMINIOS "$DOMAIN"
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
    HF_HUB_OFFLINE=0 uv run python -c "from huggingface_hub import snapshot_download as d; d('$repo_id')" >/dev/null
  fi
done

# el asistente corre como el usuario 10001 dentro del contenedor: debe poder leer los modelos (son públicos)
chmod -R a+rX "$HF_HOME" "$DATA_RAW_DIR"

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
if [[ -f dominios/$DOMAIN/carga.yml ]]; then
  uv run python -m ingest.planillas "$DOMAIN" || falla "las planillas no pasaron la validación (ver arriba)"
fi
if [[ -f dominios/$DOMAIN/documentos.jsonl ]]; then
  info "Indexando documentos (con datos personales enmascarados)"
  uv run python -m rag.ingesta "$DOMAIN"
fi
"${DOCKER[@]}" compose restart asistente >/dev/null   # rearma el contexto con las tablas ya cargadas

# ------------------------------------------------------------------------------------------- 9. Open WebUI
paso "9. Usuarios y modelo en Open WebUI"
for _ in $(seq 60); do curl -fs "http://localhost:${WEBUI_PORT:-3000}/health" >/dev/null && break; sleep 2; done
uv run python services/open-webui/configurar.py

paso "Listo"
info "Chat: http://localhost:${WEBUI_PORT:-3000}  (administrador: $WEBUI_ADMIN_EMAIL; clave en .env)"
info "Acceso desde otros equipos por VPN: docs/OPERACION.md §5 (Tailscale)."
info "Respaldos diarios en $RESPALDO_DIR: muévelos a un disco externo o NAS cifrado (docs/OPERACION.md §4)."
