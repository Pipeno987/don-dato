"""Permisos de un dominio para el rol del asistente (lector_llm), según dominios/<dominio>/dominio.yml.

  - SELECT por columna: las de `columnas_ocultas` (RUT, nombre…) no se le otorgan; un SELECT * falla.
  - Seguridad por fila en cada tabla: el rol solo ve filas si alguno de sus grupos (`app.areas`, que fija el
    asistente por sesión con SET) tiene la tabla en `areas`. Sin app.areas no ve nada.
  - El LLM no puede cambiar app.areas: su SQL es un único SELECT (no SET) y set_config no se puede ejecutar
    en la base (02-endurecer.sh lo revoca a PUBLIC).

Lo llama ingest/planillas.py dentro de la transacción de carga. También se puede correr solo:
  uv run python -m dominios.permisos fruticola
"""

from __future__ import annotations

import os
import sys

import yaml
from psycopg import sql

from ingest.censo.cargar import ROOT, pg_connect


def spec(domain: str) -> dict:
    return yaml.safe_load((ROOT / "dominios" / domain / "dominio.yml").read_text(encoding="utf-8"))


def table_areas(d: dict, tables: list[str]) -> dict[str, list[str]]:
    out = {t: [] for t in tables}
    for area, allowed in d["areas"].items():
        for t in tables if allowed == "todas" else allowed:
            if t not in out:
                raise ValueError(f"dominio.yml: el área {area} menciona la tabla {t}, que no existe")
            out[t].append(area)
    return out


def apply(conn, domain: str) -> None:
    d = spec(domain)
    schema, reader = d["esquema"], os.getenv("LECTOR_USER", "lector_llm")
    tables = [r[0] for r in conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename", (schema,)).fetchall()]
    hidden = d.get("columnas_ocultas") or {}
    ident = sql.Identifier
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident(schema), ident(reader)))
    conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}").format(ident(schema), ident(reader)))
    for table, areas in table_areas(d, tables).items():
        cols = [r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
            "ORDER BY ordinal_position", (schema, table)).fetchall()]
        visible = [c for c in cols if c not in hidden.get(table, [])]
        conn.execute(sql.SQL("GRANT SELECT ({}) ON {}.{} TO {}").format(
            sql.SQL(", ").join(map(ident, visible)), ident(schema), ident(table), ident(reader)))
        conn.execute(sql.SQL("ALTER TABLE {}.{} ENABLE ROW LEVEL SECURITY").format(ident(schema), ident(table)))
        conn.execute(sql.SQL("DROP POLICY IF EXISTS por_area ON {}.{}").format(ident(schema), ident(table)))
        conn.execute(sql.SQL(
            "CREATE POLICY por_area ON {}.{} FOR SELECT TO {} USING "
            "(string_to_array(nullif(current_setting('app.areas', true), ''), ',') && {}::text[])"
        ).format(ident(schema), ident(table), ident(reader), sql.Literal(areas)))


def main() -> int:
    domain = sys.argv[1] if len(sys.argv) > 1 else "fruticola"
    with pg_connect() as conn:
        with conn.transaction():
            apply(conn, domain)
    print(f"Permisos del dominio {domain} aplicados")
    return 0


if __name__ == "__main__":
    sys.exit(main())
