"""Contexto (prompt de sistema) de text-to-SQL para un dominio cualquiera (dominios/<d>/semantica.yml).

Orden pensado para la caché de prefijo de Ollama: primero lo que no depende del usuario (instrucciones,
convenciones) y al final lo que cambia según su área (tablas, contenido de tablas chicas y métricas).

Se arma con la conexión del rol del asistente con app.areas ya fijado: solo aparecen las tablas que esa área puede
leer y, dentro de ellas, las columnas que el rol tiene permitidas (sin RUT ni nombre).
"""

from __future__ import annotations

import yaml

from dominios.config import Domain

SMALL_TABLE_ROWS = 50   # tablas con hasta estas filas se muestran completas (maestros: clientes, cuarteles…)
MAX_VALUES = 15         # columnas de texto con hasta estos valores distintos se listan

INSTRUCTIONS = """Eres un analista de datos experto en SQL. Respondes preguntas en español sobre {description} \
escribiendo UNA consulta SQL de solo lectura (un único SELECT) sobre el esquema {schema} de PostgreSQL.
Responde solo con la consulta dentro de un bloque ```sql ... ```, sin explicación.
Escribe siempre el esquema delante de cada tabla ({schema}.tabla). Devuelve solo las columnas necesarias para \
responder, con nombres legibles, y redondea los resultados con decimales."""


def _covered(item: dict, tables: set[str]) -> bool:
    return set(item.get("tablas", [])) <= tables


def _tables(conn, schema: str) -> list[tuple[str, str]]:
    return conn.execute("""
        SELECT c.relname, coalesce(obj_description(c.oid, 'pg_class'), '')
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind = 'r' AND EXISTS (
              SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
              AND has_column_privilege(c.oid, a.attnum, 'SELECT'))
        ORDER BY c.oid""", (schema,)).fetchall()


def _columns(conn, schema: str, table: str) -> list[tuple[str, str, str]]:
    return conn.execute("""
        SELECT a.attname, format_type(a.atttypid, a.atttypmod), coalesce(col_description(c.oid, a.attnum), '')
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
        WHERE n.nspname = %s AND c.relname = %s AND has_column_privilege(c.oid, a.attnum, 'SELECT')
        ORDER BY a.attnum""", (schema, table)).fetchall()


def schema_section(conn, domain: Domain, allowed: list[str], date_ranges: bool = False) -> str:
    from psycopg import sql

    out = []
    for table, comment in _tables(conn, domain.schema):
        if table not in allowed:
            continue
        cols = _columns(conn, domain.schema, table)
        ident = sql.Identifier(domain.schema), sql.Identifier(table)
        n = conn.execute(sql.SQL("SELECT count(*) FROM {}.{}").format(*ident)).fetchone()[0]
        count = f"{n:,}".replace(",", ".")
        lines = [f"-- {comment} ({count} filas)", f"CREATE TABLE {domain.schema}.{table} ("]
        for name, typ, note in cols:
            extra = ""
            if n > SMALL_TABLE_ROWS and typ == "text":
                vals = conn.execute(sql.SQL("SELECT DISTINCT {} FROM {}.{} WHERE {} IS NOT NULL LIMIT %s").format(
                    sql.Identifier(name), *ident, sql.Identifier(name)), (MAX_VALUES + 1,)).fetchall()
                if len(vals) <= MAX_VALUES:
                    extra = " Valores: " + ", ".join(sorted(str(v[0]) for v in vals))
            if date_ranges and n and (typ == "date" or typ.startswith("timestamp")):
                first, last = conn.execute(sql.SQL("SELECT min({c})::date, max({c})::date FROM {}.{}").format(
                    *ident, c=sql.Identifier(name))).fetchone()
                if first:
                    extra = f" Hay datos desde {first} hasta {last}."
            text = (note + extra).strip()
            lines.append(f"  {name} {typ}," + (f" -- {text}" if text else ""))
        lines.append(");")
        if 0 < n <= SMALL_TABLE_ROWS:
            names = [c[0] for c in cols]
            rows = conn.execute(sql.SQL("SELECT {} FROM {}.{} ORDER BY 1").format(
                sql.SQL(", ").join(map(sql.Identifier, names)), *ident)).fetchall()
            lines.append(f"-- Contenido de {table} ({' | '.join(names)}):")
            lines += ["--   " + " | ".join("" if v is None else str(v) for v in r) for r in rows]
        out.append("\n".join(lines))
    return "\n\n".join(out)


def build(domain: Domain, conn, allowed: list[str]) -> str:
    spec = yaml.safe_load((domain.dir / "semantica.yml").read_text(encoding="utf-8"))
    tables = set(allowed)
    parts = [INSTRUCTIONS.format(description=domain.description, schema=domain.schema), "\n## Convenciones"]
    parts += [f"- {k}: {' '.join(v.split())}" for k, v in spec.get("convenciones", {}).items()]
    concepts = [(k, c) for k, c in spec.get("conceptos", {}).items() if _covered(c, tables)]
    if concepts:
        parts.append("\n## Conceptos")
        parts += [f"- {k}: {' '.join(c['definicion'].split())} → {c['sql']}" for k, c in concepts]
    parts.append(f"\n# Esquema (tablas a las que tienes acceso)\n{schema_section(conn, domain, allowed, bool(spec.get('rango_fechas')))}")
    metrics = [m for m in spec.get("metricas", []) if _covered(m, tables)]
    if metrics:
        parts.append("\n## Métricas aprobadas (úsalas tal cual para el cálculo; agrupa solo por lo que pide la "
                     "pregunta y agrega sus filtros)")
        for m in metrics:
            syn = f" (sinónimos: {', '.join(m['sinonimos'])})" if m.get("sinonimos") else ""
            parts.append(f"- {m['etiqueta']}{syn}: {' '.join(m['definicion'].split())}\n  {' '.join(m['sql'].split())}")
    return "\n".join(parts)
