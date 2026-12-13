#!/bin/bash
# Se ejecuta una sola vez, cuando el volumen de datos de Postgres está vacío.
# Crea la extensión pgvector y el rol de solo lectura que usará el LLM
# (principio 2: el LLM nunca escribe en la base).
set -euo pipefail

psql -v ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
     -v db="$POSTGRES_DB" -v admin="$POSTGRES_USER" \
     -v lector="$LECTOR_USER" -v lector_pw="$LECTOR_PASSWORD" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;

-- Rol de solo lectura para el LLM / WrenAI.
CREATE ROLE :"lector" LOGIN PASSWORD :'lector_pw'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

-- Primera capa: sin privilegios de escritura ni de crear objetos.
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO :"lector";
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"lector";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO :"lector";
ALTER DEFAULT PRIVILEGES FOR ROLE :"admin" IN SCHEMA public
    GRANT SELECT ON TABLES TO :"lector";

-- Segunda capa: toda transacción del rol es de solo lectura, con límite de tiempo.
ALTER ROLE :"lector" SET default_transaction_read_only = on;
ALTER ROLE :"lector" SET statement_timeout = '60s';
SQL

# Nota: cada esquema nuevo (p. ej. "censo" en la Fase 1) debe otorgar
# USAGE + SELECT + DEFAULT PRIVILEGES a este rol en su propio script.
