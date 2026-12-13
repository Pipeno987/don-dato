#!/bin/bash
# Prueba que el último respaldo se puede restaurar: lo carga en dos bases temporales, compara los conteos con
# su manifiesto y las borra. No toca las bases en uso.
#   docker compose exec mantencion bash /mantencion/probar_restauracion.sh
set -euo pipefail
ultimo=$(find /respaldos -mindepth 1 -maxdepth 1 -type d -name '20*' | sort | tail -1)
[ -n "$ultimo" ] || { echo "no hay respaldos"; exit 1; }
echo "respaldo: $ultimo"
cat "$ultimo/manifiesto.txt"

limpiar() { dropdb --if-exists prueba_restauracion_owui; dropdb --if-exists prueba_restauracion_rag; }
trap limpiar EXIT
limpiar

createdb prueba_restauracion_owui
pg_restore --no-owner --no-privileges -d prueba_restauracion_owui "$ultimo/openwebui.dump"
createdb prueba_restauracion_rag
psql -q -d prueba_restauracion_rag -c "CREATE EXTENSION vector"
pg_restore --no-owner --no-privileges -d prueba_restauracion_rag "$ultimo/rag.dump"

falla=0
comparar() {  # nombre, valor restaurado
  local esperado; esperado=$(grep "^$1:" "$ultimo/manifiesto.txt" | cut -d' ' -f2)
  if [ "$esperado" = "$2" ]; then echo "  $1: $2 ✓"; else echo "  $1: esperaba $esperado, restaurado $2 ✗"; falla=1; fi
}
comparar conversaciones "$(psql -d prueba_restauracion_owui -Atc 'SELECT count(*) FROM chat')"
comparar usuarios "$(psql -d prueba_restauracion_owui -Atc 'SELECT count(*) FROM "user"')"
comparar fragmentos_rag "$(psql -d prueba_restauracion_rag -Atc 'SELECT count(*) FROM rag.fragmentos')"
for rol in lector_llm rag_lector openwebui; do
  grep -q "CREATE ROLE $rol;" "$ultimo/roles.sql" && echo "  rol $rol ✓" || { echo "  rol $rol falta ✗"; falla=1; }
done
[ $falla -eq 0 ] && echo "RESTAURACIÓN OK" || { echo "RESTAURACIÓN CON DIFERENCIAS"; exit 1; }
