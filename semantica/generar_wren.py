"""Genera el proyecto WrenAI (MDL) del censo a partir de la base y de semantica/censo.yml.

La fuente de verdad sigue siendo:
  - censo.variables / censo.catalogo (diccionario oficial del INE, cargado en la Fase 1)
  - semantica/censo.yml (conceptos y métricas)
Este script escribe semantica/wren/ (no editar a mano) y lo compila con `wren context build`.

Qué agrega Wren sobre las tablas:
  - Columnas calculadas `<variable>_etiqueta` con la etiqueta de cada código (CASE).
  - `region_nombre`, `provincia_nombre`, `comuna_nombre` vía relaciones con los territorios.
  - Vistas para los conceptos que suelen contarse mal (hogares_particulares, viviendas_censadas).
  - Reglas y métricas en knowledge/ (las usa el prompt del contexto C).

Uso:  uv run python -m semantica.generar_wren
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from ingest.censo.cargar import ROOT, pg_connect

SEMANTIC_FILE = ROOT / "semantica" / "censo.yml"
PROJECT = ROOT / "semantica" / "wren"
MAIN_TABLES = ("personas", "hogares", "viviendas")
MAX_LABELS = 30  # variables con más categorías (p. ej. países) no llevan columna _etiqueta
TERRITORY_MODELS = {
    "regiones": ("region", "Regiones de Chile (16)."),
    "provincias": ("provincia", "Provincias de Chile (56)."),
    "comunas": ("comuna", "Comunas de Chile (346)."),
}
VIEWS = {
    "hogares_particulares": (
        "SELECT * FROM hogares WHERE tipo_operativo = 2",
        "Hogares oficiales del censo (6.596.527): solo viviendas particulares. Usar para contar o promediar hogares.",
    ),
    "viviendas_censadas": (
        "SELECT * FROM viviendas WHERE tipo_operativo IN (2, 3)",
        "Viviendas censadas oficiales (7.642.716): particulares y colectivas, sin el operativo calle.",
    ),
}
PG_TO_WREN = {"smallint": "SMALLINT", "integer": "INTEGER", "bigint": "BIGINT", "text": "VARCHAR", "boolean": "BOOLEAN"}


def sql_literal(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def label_case(column: str, categories: list[tuple[str, str]], is_text: bool) -> str:
    whens = " ".join(
        f"WHEN {sql_literal(code) if is_text else int(code)} THEN {sql_literal(label)}" for code, label in categories
    )
    return f"CASE {column} {whens} END"


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def main() -> int:
    spec = yaml.safe_load(SEMANTIC_FILE.read_text(encoding="utf-8"))
    with pg_connect() as conn:
        columns = conn.execute("""
            SELECT c.table_name, c.column_name, c.data_type, v.descripcion, v.universo, v.tipo
            FROM information_schema.columns c
            JOIN censo.variables v ON v.tabla = c.table_name AND v.variable = c.column_name
            WHERE c.table_schema = 'censo' AND c.table_name = ANY(%s)
            ORDER BY c.table_name, c.ordinal_position
        """, (list(MAIN_TABLES),)).fetchall()
        labels: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for tabla, variable, codigo, etiqueta in conn.execute("""
            SELECT tabla, variable, codigo, etiqueta FROM censo.catalogo
            WHERE NOT es_rango AND codigo <> 'NA' ORDER BY tabla, variable, codigo
        """).fetchall():
            labels.setdefault((tabla, variable), []).append((codigo, etiqueta))

    if PROJECT.exists():
        shutil.rmtree(PROJECT)
    (PROJECT / "knowledge" / "rules").mkdir(parents=True)
    (PROJECT / "knowledge" / "metrics").mkdir(parents=True)
    write_yaml(PROJECT / "wren_project.yml", {
        "schema_version": 5, "name": "censo2024", "version": "1.0",
        "catalog": "wren", "schema": "public", "data_source": "postgres",
    })

    relationships = []
    for table in MAIN_TABLES:
        cols = []
        for t, name, dtype, desc, universe, kind in columns:
            if t != table:
                continue
            col = {"name": name, "type": PG_TO_WREN[dtype],
                   "properties": {"description": f"{desc}. Universo: {universe or '—'}."}}
            if kind == "cantidad":
                col["properties"]["description"] += " Códigos -99/-66 cargados como NULL."
            cols.append(col)
            cats = labels.get((table, name), [])
            if kind == "categorica" and 0 < len(cats) <= MAX_LABELS:
                cols.append({
                    "name": f"{name}_etiqueta", "type": "VARCHAR", "is_calculated": True,
                    "expression": label_case(name, cats, dtype == "text"),
                    "properties": {"description": f"Etiqueta de {name}: " + " | ".join(l for _, l in cats)},
                })
        for model, (key, _) in TERRITORY_MODELS.items():
            rel = f"{table}_{model}"
            relationships.append({"name": rel, "models": [table, model], "join_type": "MANY_TO_ONE",
                                  "condition": f"{table}.{key} = {model}.{key}"})
            cols.append({"name": f"{key}_ref", "type": model, "relationship": rel})
            cols.append({"name": f"{key}_nombre", "type": "VARCHAR", "is_calculated": True,
                         "expression": f"{key}_ref.nombre",
                         "properties": {"description": f"Nombre de la {key}."}})
        write_yaml(PROJECT / "models" / table / "metadata.yml", {
            "name": table,
            "table_reference": {"catalog": "", "schema": "censo", "table": table},
            "columns": cols,
            "properties": {"description": f"Censo 2024: una fila por {table[:-1] if table != 'personas' else 'persona'}."},
        })

    for model, (key, desc) in TERRITORY_MODELS.items():
        cols = [{"name": key, "type": "SMALLINT"}, {"name": "nombre", "type": "VARCHAR"}]
        if model in ("provincias", "comunas"):
            cols.append({"name": "region", "type": "SMALLINT"})
        if model == "comunas":
            cols.append({"name": "provincia", "type": "SMALLINT"})
        write_yaml(PROJECT / "models" / model / "metadata.yml", {
            "name": model, "table_reference": {"catalog": "", "schema": "censo", "table": model},
            "primary_key": key, "columns": cols, "properties": {"description": desc},
        })

    for name, (statement, desc) in VIEWS.items():
        write_yaml(PROJECT / "views" / name / "metadata.yml",
                   {"name": name, "statement": statement, "properties": {"description": desc}})
    write_yaml(PROJECT / "relationships.yml", {"relationships": relationships})

    # Conocimiento: reglas (convenciones + conceptos) y métricas, reescritas para los modelos de Wren.
    rules = ["# Reglas del censo 2024", ""]
    for k, v in spec["convenciones"].items():
        text = v if isinstance(v, str) else "; ".join(f"{c}: {d}" for c, d in v.items())
        rules.append(f"- **{k}**: {text.strip()}")
    rules += ["", "## Conceptos", ""]
    for k, c in spec["conceptos"].items():
        line = f"- **{k}**: {c['definicion'].strip()} SQL: `{c['sql'].replace('censo.', '')}`"
        if c.get("advertencia"):
            line += f" OJO: {c['advertencia'].strip()}"
        rules.append(line)
    (PROJECT / "knowledge" / "rules" / "censo.md").write_text("\n".join(rules) + "\n", encoding="utf-8")
    for m in spec["metricas"]:
        sql = m.get("sql") or (
            f"SELECT {m['expresion']} FROM {m['tabla']}" + (f" WHERE {m['filtro']}" if m.get("filtro") else "")
        )
        body = [f"# {m['etiqueta']}", "", m["definicion"].strip(), "", f"```sql\n{sql.replace('censo.', '').strip()}\n```"]
        if m.get("sinonimos"):
            body.insert(3, "Sinónimos: " + ", ".join(m["sinonimos"]))
        (PROJECT / "knowledge" / "metrics" / f"{m['nombre']}.md").write_text("\n".join(body) + "\n", encoding="utf-8")

    wren = ROOT / ".venv" / "bin" / "wren"
    for cmd in (["context", "validate"], ["context", "build"]):
        out = subprocess.run([str(wren), *cmd, "--path", str(PROJECT)], capture_output=True, text=True)
        print(out.stdout.strip().splitlines()[-1] if out.stdout.strip() else "", out.stderr.strip()[-500:])
        if out.returncode != 0:
            return out.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
