#!/bin/bash
# Mantención diaria (Fase 5): respaldo + borrado por plazo. Corre en el contenedor «mantencion».
#
#   respaldo: base de Open WebUI (usuarios, grupos, conversaciones), esquema rag (documentos con datos
#             personales ya tapados) y roles de la base. El censo no se respalda: se recarga desde los
#             archivos del INE con `python -m ingest.censo.cargar` (~3 min).
#   plazos:   (se aplican antes del respaldo) conversaciones, valoraciones e historial de Open WebUI y registro de uso del asistente con más de
#             RETENCION_DIAS días; respaldos con más de RESPALDO_DIAS días.
#
# Uso:  mantencion.sh            espera a las 03:00 (o corre al tiro si el último respaldo tiene más de 24 h)
#       mantencion.sh ahora      una pasada y termina
set -euo pipefail

RETENCION_DIAS=${RETENCION_DIAS:-90}
RESPALDO_DIAS=${RESPALDO_DIAS:-14}
DESTINO=/respaldos
REGISTROS=/registros

log() { echo "$(date '+%F %T') $*"; }

respaldar() {
  local dir="$DESTINO/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$dir.tmp"
  pg_dump -d openwebui -Fc -f "$dir.tmp/openwebui.dump"
  pg_dump -d "$POSTGRES_DB" -n rag -Fc -f "$dir.tmp/rag.dump"
  pg_dumpall --roles-only -f "$dir.tmp/roles.sql"
  {
    echo "fecha: $(date -Iseconds)"
    echo "conversaciones: $(psql -d openwebui -Atc 'SELECT count(*) FROM chat')"
    echo "usuarios: $(psql -d openwebui -Atc 'SELECT count(*) FROM "user"')"
    echo "fragmentos_rag: $(psql -d "$POSTGRES_DB" -Atc 'SELECT count(*) FROM rag.fragmentos')"
  } > "$dir.tmp/manifiesto.txt"
  mv "$dir.tmp" "$dir"          # solo queda con su nombre final si todo salió bien
  log "respaldo listo: $dir ($(du -sh "$dir" | cut -f1))"
}

aplicar_plazos() {
  psql -d openwebui -v ON_ERROR_STOP=1 -q -v dias="$RETENCION_DIAS" <<'SQL'
BEGIN;
CREATE TEMP TABLE corte AS SELECT extract(epoch FROM now() - make_interval(days => :dias))::bigint AS s;
-- Las fechas de Open WebUI son epoch en segundos (algunas tablas podrían usar ms o ns: se normalizan)
CREATE FUNCTION pg_temp.seg(x bigint) RETURNS bigint LANGUAGE sql IMMUTABLE AS
  $$ SELECT CASE WHEN x > 100000000000000 THEN x / 1000000000 WHEN x > 100000000000 THEN x / 1000 ELSE x END $$;
CREATE TEMP TABLE viejas AS SELECT id FROM chat WHERE pg_temp.seg(updated_at) < (SELECT s FROM corte);
DELETE FROM chat_view_state WHERE chat_id IN (SELECT id FROM viejas);
DELETE FROM chatidtag WHERE chat_id IN (SELECT id FROM viejas);
DELETE FROM automation_run WHERE chat_id IN (SELECT id FROM viejas);
DELETE FROM chat WHERE id IN (SELECT id FROM viejas);      -- arrastra chat_message, chat_file y shared_chat
DELETE FROM feedback WHERE pg_temp.seg(updated_at) < (SELECT s FROM corte);
DELETE FROM prompt_history WHERE pg_temp.seg(created_at) < (SELECT s FROM corte);
SELECT format('conversaciones borradas por plazo (%s días): %s', :dias, count(*)) FROM viejas \gset
\echo :format
COMMIT;
SQL
  if [ -d "$REGISTROS" ]; then
    find "$REGISTROS" -maxdepth 1 -type f -name 'uso.jsonl*' -mtime +"$RETENCION_DIAS" -print -delete \
      | sed 's/^/registro borrado por plazo: /'
  fi
  find "$DESTINO" -mindepth 1 -maxdepth 1 -type d -name '20*' -mtime +"$RESPALDO_DIAS" -print -exec rm -rf {} + \
    | sed 's/^/respaldo antiguo borrado: /'
  find "$DESTINO" -mindepth 1 -maxdepth 1 -type d -name '*.tmp' -mmin +120 -exec rm -rf {} +   # restos fallidos
}

pasada() {
  log "inicio de la mantención"
  aplicar_plazos   # primero el borrado: el respaldo del día ya no incluye lo vencido
  respaldar
  log "fin de la mantención"
}

if [ "${1:-}" = "ahora" ]; then pasada; exit 0; fi

until pg_isready -q; do sleep 5; done
while true; do
  ultimo=$(find "$DESTINO" -mindepth 1 -maxdepth 1 -type d -name '20*' -mmin -1440 | head -1)
  if [ -z "$ultimo" ]; then
    pasada || log "ERROR: la mantención falló; se reintenta en una hora"
    sleep 3600
    continue
  fi
  proxima=$(date -d 'tomorrow 03:00' +%s)
  [ "$(date +%H)" -lt 3 ] && proxima=$(date -d 'today 03:00' +%s)
  # de a poco y mirando el reloj: si el equipo se suspende, un solo sleep largo se atrasa esas mismas horas
  while [ "$(date +%s)" -lt "$proxima" ]; do sleep 300; done
  pasada || log "ERROR: la mantención falló; se reintenta en una hora"
done
