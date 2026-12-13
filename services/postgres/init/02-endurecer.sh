#!/bin/bash
# Fase 5 · Endurecimiento de la base. Idempotente: corre al crear el volumen y se puede repetir con
#   docker compose exec db bash /docker-entrypoint-initdb.d/02-endurecer.sh
#
#  - Límites para los roles de lectura: 30 s por consulta, 5 conexiones, archivos temporales acotados.
#  - Sin pg_sleep: una consulta no puede quedarse "colgada" a propósito.
#  - Sin set_config: el SQL del LLM no puede cambiar app.areas ni app.grupos (Fase 6).
#  - Base y rol propios para Open WebUI (usuarios, grupos, conversaciones), separados de ia_local.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v db="$POSTGRES_DB" -v lector="${LECTOR_USER:-lector_llm}" \
     -v owui_pw="${OPENWEBUI_DB_PASSWORD:?falta OPENWEBUI_DB_PASSWORD}" <<'SQL'
-- Roles de lectura (rag_lector lo crea rag/esquema.py; si aún no existe, repetir este script después)
SELECT set_config('endurecer.lector', :'lector', false);
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY[current_setting('endurecer.lector'), 'rag_lector'] LOOP
    IF r IS NOT NULL AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('ALTER ROLE %I CONNECTION LIMIT 5', r);
      EXECUTE format('ALTER ROLE %I SET statement_timeout = %L', r, '30s');
      EXECUTE format('ALTER ROLE %I SET idle_in_transaction_session_timeout = %L', r, '60s');
      EXECUTE format('ALTER ROLE %I SET temp_file_limit = %L', r, '2GB');
    END IF;
  END LOOP;
END $$;

REVOKE EXECUTE ON FUNCTION pg_sleep(double precision), pg_sleep_for(interval),
    pg_sleep_until(timestamp with time zone) FROM PUBLIC;

-- Fase 6: nadie salvo el administrador puede llamar a set_config. Los permisos por área (app.areas) y por grupo
-- (app.grupos) los fija la aplicación con SET; el SQL del LLM es un único SELECT y no podría cambiárselos.
REVOKE EXECUTE ON FUNCTION set_config(text, text, boolean) FROM PUBLIC;

-- Open WebUI: su propia base y su propio rol, sin acceso a ia_local
SELECT format('CREATE ROLE openwebui LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', :'owui_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'openwebui') \gexec
ALTER ROLE openwebui PASSWORD :'owui_pw' CONNECTION LIMIT 20;
SELECT 'CREATE DATABASE openwebui OWNER openwebui'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'openwebui') \gexec
REVOKE ALL ON DATABASE openwebui FROM PUBLIC;
GRANT CONNECT, CREATE, TEMPORARY ON DATABASE openwebui TO openwebui;
REVOKE CONNECT ON DATABASE :"db" FROM openwebui;
SQL

# En la base de Open WebUI, el esquema public es del rol openwebui (PostgreSQL 15+ ya no deja crear a PUBLIC).
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname openwebui \
     -c "ALTER SCHEMA public OWNER TO openwebui" -c "REVOKE ALL ON SCHEMA public FROM PUBLIC"
echo "endurecimiento aplicado"
