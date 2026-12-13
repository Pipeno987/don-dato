"""Crea (o actualiza) el esquema `rag` y el rol que lo lee. Idempotente; corre como admin.

Permisos antes de buscar:
  - Cada fragmento guarda en `grupos` quién puede verlo (p. ej. {todos} o {atencion_clientes}).
  - Seguridad por fila (RLS): el rol `rag_lector` solo ve las filas cuyos grupos se cruzan con
    `app.grupos`, que la aplicación fija por sesión según el usuario. Sin `app.grupos`, no ve nada.
    El filtro lo aplica Postgres dentro de la búsqueda vectorial: no hay fragmentos ajenos que filtrar después.
  - `lector_llm` (el rol del text-to-SQL) no tiene acceso al esquema: como el LLM escribe su SQL,
    podría fijarse `app.grupos` a sí mismo.
"""

from __future__ import annotations

import os

from psycopg import sql

from ingest.censo.cargar import pg_connect
from rag import ROOT  # noqa: F401  (carga .env)

DDL = """
CREATE SCHEMA IF NOT EXISTS rag;

CREATE TABLE IF NOT EXISTS rag.documentos (
    id        serial PRIMARY KEY,
    clave     text NOT NULL UNIQUE,            -- nombre de archivo o id estable (único entre dominios)
    titulo    text NOT NULL,
    tipo      text NOT NULL,                   -- pdf | variable | reclamo
    grupos    text[] NOT NULL,
    cargado   timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE rag.documentos IS 'Documentos indexados. No se guarda el texto original: solo los fragmentos enmascarados.';

CREATE TABLE IF NOT EXISTS rag.fragmentos (
    id            bigserial PRIMARY KEY,
    documento_id  int NOT NULL REFERENCES rag.documentos(id) ON DELETE CASCADE,
    pagina        int,
    orden         int NOT NULL,
    texto         text NOT NULL,               -- ya enmascarado
    grupos        text[] NOT NULL,
    pii_tapados   int NOT NULL DEFAULT 0,      -- cuántos datos personales se enmascararon
    embedding     vector(1024) NOT NULL,
    tsv           tsvector GENERATED ALWAYS AS (to_tsvector('spanish', texto)) STORED
);
COMMENT ON COLUMN rag.fragmentos.grupos IS 'Grupos que pueden ver el fragmento. Lo filtra la política RLS antes de buscar.';

-- Fase 6: un mismo equipo puede tener varios dominios (empresas); cada documento y fragmento sabe de cuál es.
ALTER TABLE rag.documentos ADD COLUMN IF NOT EXISTS dominio text NOT NULL DEFAULT 'censo';
ALTER TABLE rag.fragmentos ADD COLUMN IF NOT EXISTS dominio text NOT NULL DEFAULT 'censo';
CREATE INDEX IF NOT EXISTS fragmentos_dominio_idx ON rag.fragmentos (dominio);

CREATE INDEX IF NOT EXISTS fragmentos_embedding_idx ON rag.fragmentos USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS fragmentos_tsv_idx ON rag.fragmentos USING gin (tsv);
CREATE INDEX IF NOT EXISTS fragmentos_grupos_idx ON rag.fragmentos USING gin (grupos);

ALTER TABLE rag.fragmentos ENABLE ROW LEVEL SECURITY;
ALTER TABLE rag.documentos ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS por_grupo ON rag.fragmentos;
CREATE POLICY por_grupo ON rag.fragmentos FOR SELECT
    USING (grupos && string_to_array(nullif(current_setting('app.grupos', true), ''), ','));
DROP POLICY IF EXISTS por_grupo ON rag.documentos;
CREATE POLICY por_grupo ON rag.documentos FOR SELECT
    USING (grupos && string_to_array(nullif(current_setting('app.grupos', true), ''), ','));
"""


def main() -> None:
    user, password = os.environ["RAG_USER"], os.environ["RAG_PASSWORD"]
    lector = os.getenv("LECTOR_USER", "lector_llm")
    with pg_connect() as conn:
        conn.execute(DDL)
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (user,)).fetchone()
        verb = "ALTER" if exists else "CREATE"
        conn.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}")
                     .format(sql.Identifier(user), sql.Literal(password)))
        for stmt in (
            "GRANT CONNECT ON DATABASE {db} TO {u}",
            "GRANT USAGE ON SCHEMA rag TO {u}",
            "GRANT SELECT ON rag.documentos, rag.fragmentos TO {u}",
            "ALTER ROLE {u} SET default_transaction_read_only = on",
            "ALTER ROLE {u} SET statement_timeout = '30s'",
            "REVOKE ALL ON SCHEMA rag FROM {l}",
            "REVOKE ALL ON ALL TABLES IN SCHEMA rag FROM {l}",
        ):
            conn.execute(sql.SQL(stmt).format(db=sql.Identifier(os.getenv("POSTGRES_DB", "ia_local")),
                                              u=sql.Identifier(user), l=sql.Identifier(lector)))
        # rag_lector no lee las tablas del negocio (censo, fruticola…): esas van por lector_llm con sus áreas
        others = conn.execute("SELECT nspname FROM pg_namespace WHERE nspname NOT IN ('rag', 'public', "
                              "'information_schema') AND nspname NOT LIKE 'pg\\_%'").fetchall()
        for (schema,) in others:
            conn.execute(sql.SQL("REVOKE ALL ON SCHEMA {s} FROM {u}").format(s=sql.Identifier(schema),
                                                                           u=sql.Identifier(user)))
        # pg_hba / esquema public: el rol nuevo tampoco debe crear objetos
        conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM {u}").format(u=sql.Identifier(user)))
        conn.commit()
    print(f"Esquema rag listo; rol {user} con RLS por grupo; {lector} sin acceso a rag.")


if __name__ == "__main__":
    main()
