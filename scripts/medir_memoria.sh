#!/usr/bin/env bash
# Uso de RAM y rendimiento del LLM y del reranker, para comparar con docs/HARDWARE.md.
#   bash scripts/medir_memoria.sh [modelo]          (por defecto qwen3.6:35b; ~10 min)
# Cuenta cuántos MiB se leen del disco del modelo en cada ronda: si el modelo cabe entero
# en la RAM, después de la primera ronda debería ser cerca de 0.
set -u
cd "$(dirname "$0")/.." || exit 1
MODELO=${1:-qwen3.6:35b}
# Carpeta de modelos de Ollama (OLLAMA_MODELS), para medir las lecturas de ese disco.
MODELOS=${OLLAMA_MODELS:-/usr/share/ollama/.ollama/models}
DEV=$(basename "$(findmnt -no SOURCE --target "$MODELOS")")
leido() { awk '{printf "%d", $3*512/1048576}' "/sys/class/block/$DEV/stat"; }

estado() {
  free -m | sed -n 1,3p
  grep -E "^(AnonPages|Shmem|Cached):" /proc/meminfo
  for c in /sys/class/drm/card*/device; do
    [ -f "$c/mem_info_vram_used" ] && echo "VRAM usada: $(( $(cat "$c/mem_info_vram_used") / 1048576 )) MiB"
  done
}

echo "# Estado inicial ($(date '+%F %T'), $(uptime -p))"
estado
echo "## Programas que más RAM usan (suma por nombre)"
ps -eo rss,comm --no-headers | awk '{s[$2]+=$1} END {for (k in s) if (s[k] > 150000) printf "%6.2f GB  %s\n", s[k]/1048576, k}' | sort -rn
echo "## Contenedores"
docker stats --no-stream --format '{{.Name}}  {{.MemUsage}}'
echo "## Modelos cargados en Ollama"
ollama ps

if pgrep -af "python -m eval"; then
  echo "Hay evaluaciones corriendo: la medición no sería válida. Espera a que terminen." >&2
  exit 1
fi

inicio=$(date '+%F %T')
echo
echo "# LLM ($MODELO), 3 rondas con los hilos por defecto"
for r in 1 2 3; do
  a=$(leido)
  uv run scripts/bench_ollama.py "$MODELO" 2>&1 | grep -E "carga en frío|^\| (frío|caché)"
  echo "ronda $r: $(( $(leido) - a )) MiB leídos del disco del modelo"
done
echo
echo "# LLM con 6 hilos"
a=$(leido)
uv run scripts/bench_ollama.py --hilos 6 "$MODELO" 2>&1 | grep -E "carga en frío|^\| (frío|caché)"
echo "$(( $(leido) - a )) MiB leídos del disco del modelo"

echo
echo "# Reranker con todos los núcleos y con 6 núcleos físicos"
uv run python scripts/bench_reranker.py 2>&1 | grep -E "CPU visibles|mediana"
taskset -c 0-5,12-17 uv run python scripts/bench_reranker.py 2>&1 | grep -E "CPU visibles|mediana"

echo
echo "# Control"
pgrep -af "python -m eval" && echo "AVISO: empezó una evaluación durante la medición"
echo "Cargas del modelo: $(journalctl -u ollama -q --no-pager --since "$inicio" | grep -c 'starting llama-server') (lo esperado son 2)"
echo "Solicitudes a /api/chat: $(journalctl -u ollama -q --no-pager --since "$inicio" | grep -c 'POST     "/api/chat"') (lo esperado son 12)"
echo
echo "# Estado final"
estado
