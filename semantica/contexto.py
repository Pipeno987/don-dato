"""Contextos (prompt de sistema) para text-to-SQL sobre el censo.

  A · esquema    Tablas del esquema censo con los comentarios de columna del diccionario.
                 Línea base: lo que se obtiene apuntando un LLM a la base documentada.
  B · semantica  A + lista de códigos de cada variable categórica + convenciones,
                 conceptos y métricas de semantica/censo.yml. SQL directo a Postgres.
  C · wren       Modelos de WrenAI (con columnas _etiqueta, nombres de territorio y
                 vistas de conceptos) + reglas y métricas de knowledge/. El SQL se escribe
                 sobre los modelos y Wren lo traduce a Postgres.

El contexto va siempre primero y en el mismo orden para aprovechar la caché de prefijo.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from ingest.censo.cargar import ROOT, pg_connect

SEMANTIC_FILE = ROOT / "semantica" / "censo.yml"
WREN_PROJECT = ROOT / "semantica" / "wren"
MAIN_TABLES = ("personas", "hogares", "viviendas")
MAX_INLINE_CODES = 30

INSTRUCTIONS = """Eres un analista de datos experto en SQL. Respondes preguntas en español sobre el Censo de \
Población y Vivienda 2024 de Chile escribiendo UNA consulta SQL de solo lectura (un único SELECT).
Responde solo con la consulta dentro de un bloque ```sql ... ```, sin explicación.
Devuelve solo las columnas necesarias para responder; usa nombres legibles cuando la pregunta pida un territorio."""


def _schema_ddl(conn, with_codes: bool) -> str:
    """CREATE TABLE de las tablas del censo con comentarios del diccionario."""
    codes: dict[tuple[str, str], list[str]] = {}
    if with_codes:
        for tabla, variable, codigo, etiqueta in conn.execute(
            "SELECT tabla, variable, codigo, etiqueta FROM censo.catalogo WHERE NOT es_rango AND codigo <> 'NA' "
            "ORDER BY tabla, variable, codigo"
        ).fetchall():
            codes.setdefault((tabla, variable), []).append(f"{codigo}={etiqueta}")
    rows = conn.execute("""
        SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), col_description(c.oid, a.attnum),
               obj_description(c.oid, 'pg_class')
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
        WHERE n.nspname = 'censo' AND c.relkind = 'r'
        ORDER BY array_position(ARRAY['personas','hogares','viviendas','regiones','provincias','comunas',
                                      'territorios_especificos','variables','catalogo'], c.relname::text), a.attnum
    """).fetchall()
    out, current = [], None
    for table, col, typ, comment, tcomment in rows:
        if table != current:
            if current:
                out.append(");\n")
            out.append(f"-- {tcomment or ''}\nCREATE TABLE censo.{table} (")
            current = table
        line = f"  {col} {typ},"
        note = (comment or "").strip()
        opts = codes.get((table, col))
        if opts and len(opts) <= MAX_INLINE_CODES:
            note = (note + " Códigos: " + "; ".join(opts)).strip()
        if note:
            line += f" -- {note}"
        out.append(line)
    out.append(");")
    return "\n".join(out)


def _semantic_sections(spec: dict, for_wren: bool) -> str:
    strip = (lambda s: s.replace("censo.", "")) if for_wren else (lambda s: s)
    lines = ["## Convenciones"]
    for k, v in spec["convenciones"].items():
        text = v if isinstance(v, str) else "; ".join(f"{c} = {d}" for c, d in v.items())
        lines.append(f"- {k}: {' '.join(text.split())}")
    lines.append("\n## Conceptos")
    for k, c in spec["conceptos"].items():
        line = f"- {k}: {' '.join(c['definicion'].split())} → {strip(c['sql'])}"
        if c.get("advertencia"):
            line += f" (OJO: {' '.join(c['advertencia'].split())})"
        lines.append(line)
    lines.append("\n## Métricas aprobadas (úsalas tal cual; se pueden agrupar por region, comuna, area, sexo…)")
    for m in spec["metricas"]:
        if m.get("sql"):
            sql = " ".join(m["sql"].split())
        else:
            sql = f"SELECT {' '.join(m['expresion'].split())} FROM censo.{m['tabla']}"
            if m.get("filtro"):
                sql += f" WHERE {m['filtro']}"
        syn = f" (sinónimos: {', '.join(m['sinonimos'])})" if m.get("sinonimos") else ""
        lines.append(f"- {m['etiqueta']}{syn}: {' '.join(m['definicion'].split())}\n  {strip(sql)}")
    return "\n".join(lines)


def _region_codes(conn) -> str:
    rows = conn.execute("SELECT region, nombre FROM censo.regiones ORDER BY region").fetchall()
    return ("## Códigos de región (columna region)\n" + "; ".join(f"{r}={n}" for r, n in rows) +
            "\nLas comunas se buscan por nombre en censo.comunas (comuna, nombre, provincia, region).")


def _wren_models() -> str:
    mdl = json.loads((WREN_PROJECT / "target" / "mdl.json").read_text(encoding="utf-8"))
    out = []
    for m in mdl["models"]:
        desc = (m.get("properties") or {}).get("description", "")
        out.append(f"MODEL {m['name']} -- {desc}")
        for c in m["columns"]:
            if c.get("relationship"):
                continue
            note = (c.get("properties") or {}).get("description", "")
            calc = " [calculada]" if c.get("isCalculated") else ""
            out.append(f"  {c['name']} {c['type']}{calc}" + (f" -- {note}" if note else ""))
        out.append("")
    for v in mdl.get("views", []):
        desc = (v.get("properties") or {}).get("description", "")
        out.append(f"VIEW {v['name']} -- {desc}\n  = {v['statement']}\n")
    return "\n".join(out)


def build(kind: str, connect=pg_connect) -> str:
    """Arma el contexto A, B o C. `connect` abre la conexión: basta un rol de solo lectura (lector_llm)."""
    spec = yaml.safe_load(SEMANTIC_FILE.read_text(encoding="utf-8"))
    with connect() as conn:
        if kind == "A":
            body = _schema_ddl(conn, with_codes=False)
            extra = ("Las variables categóricas vienen codificadas: las etiquetas están en "
                     "censo.catalogo (tabla, variable, codigo text, etiqueta).")
            return f"{INSTRUCTIONS}\nDialecto: PostgreSQL.\n\n# Esquema\n{body}\n\n{extra}"
        if kind == "B":
            body = _schema_ddl(conn, with_codes=True)
            return (f"{INSTRUCTIONS}\nDialecto: PostgreSQL.\n\n# Esquema\n{body}\n\n# Capa semántica\n"
                    f"{_semantic_sections(spec, for_wren=False)}\n\n{_region_codes(conn)}")
        if kind == "C":
            rules = ("Escribe SQL sobre los MODELOS y VISTAS de abajo, sin esquema (FROM personas, no censo.personas). "
                     "Las columnas *_etiqueta y *_nombre ya traen el texto: puedes filtrar con sexo_etiqueta = 'Mujer' o "
                     "comuna_nombre = 'Temuco'. Para unir personas con hogares usa id_vivienda e id_hogar; con viviendas, "
                     "id_vivienda.")
            return (f"{INSTRUCTIONS}\n{rules}\n\n# Modelos semánticos (WrenAI)\n{_wren_models()}\n# Capa semántica\n"
                    f"{_semantic_sections(spec, for_wren=True)}\n\n{_region_codes(conn).replace('censo.', '')}")
    raise ValueError(kind)


if __name__ == "__main__":
    for k in ("A", "B", "C"):
        text = build(k)
        print(f"Contexto {k}: {len(text):,} caracteres ≈ {len(text) / 3.3:,.0f} tokens")
