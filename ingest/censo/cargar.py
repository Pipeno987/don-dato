"""Carga completa del Censo 2024 en el esquema `censo` (borra y recrea).

Pasos:
  1. Lee el diccionario del INE (xlsx).
  2. Crea las tablas viviendas, hogares y personas (tipos y comentarios desde el diccionario).
  3. Carga los CSV de DATA_RAW_DIR con COPY; si solo está el zip del INE, lo lee sin descomprimirlo en disco.
  4. Pasa a NULL los códigos especiales de las variables de cantidad (-99, -66).
  5. Llaves, llaves foráneas e índices por región y comuna.
  6. Territorios, variables y catálogo (código → etiqueta, con conteo oficial).
  7. Permisos para el rol del LLM y ANALYZE.
  8. Ejecuta la validación (ingest/censo/validar.py).

Los archivos los baja ingest.censo.descargar.

Uso:  uv run python -m ingest.censo.cargar
"""

from __future__ import annotations

import os
import sys
import time
import zipfile
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from ingest.censo.diccionario import TEXT_VARS, read_territories, read_variables

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("DATA_RAW_DIR", ROOT / "data/raw"))
DICTIONARY = DATA_DIR / "diccionario_variables_censo2024.xlsx"
TABLES = ("viviendas", "hogares", "personas")  # orden de carga (por las llaves foráneas)
READER = os.getenv("LECTOR_USER", "lector_llm")

TABLE_COMMENTS = {
    "viviendas": "Censo 2024 (INE): una fila por vivienda censada (particular, colectiva u operativo calle).",
    "hogares": "Censo 2024 (INE): una fila por hogar. Llave (id_vivienda, id_hogar).",
    "personas": "Censo 2024 (INE): una fila por persona censada. Llave (id_vivienda, id_hogar, id_persona).",
}
PRIMARY_KEYS = {
    "viviendas": ("id_vivienda",),
    "hogares": ("id_vivienda", "id_hogar"),
    "personas": ("id_vivienda", "id_hogar", "id_persona"),
}
FOREIGN_KEYS = {
    "hogares": ("(id_vivienda)", "censo.viviendas (id_vivienda)"),
    "personas": ("(id_vivienda, id_hogar)", "censo.hogares (id_vivienda, id_hogar)"),
}


def pg_connect() -> psycopg.Connection:
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ia_local"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.environ["POSTGRES_PASSWORD"],
        autocommit=True,
    )


def source(table: str) -> Path | None:
    """El CSV del INE o, si no está, su zip."""
    return next((p for ext in ("csv", "zip") if (p := DATA_DIR / f"{table}_censo2024.{ext}").exists()), None)


def open_csv(table: str):
    path = source(table)
    if path.suffix == ".zip":
        return zipfile.ZipFile(path).open(f"{table}_censo2024.csv")   # revisa la integridad (CRC) al leerlo entero
    return path.open("rb")


def csv_header(table: str) -> list[str]:
    with open_csv(table) as fh:
        return fh.readline().decode("utf-8").strip().split(";")


def sql_type(column: str) -> str:
    if column == "id_vivienda":
        return "integer"
    if column in TEXT_VARS:
        return "text"
    return "smallint"


def quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def log(msg: str, t0: float | None = None) -> None:
    suffix = f" ({time.perf_counter() - t0:.0f}s)" if t0 is not None else ""
    print(f"· {msg}{suffix}", flush=True)


def create_schema(conn, variables) -> None:
    conn.execute("DROP SCHEMA IF EXISTS censo CASCADE")
    conn.execute("CREATE SCHEMA censo")
    conn.execute("COMMENT ON SCHEMA censo IS 'Microdatos del Censo de Población y Vivienda 2024 (INE, publicados el 4-dic-2025)'")
    for table in TABLES:
        cols = csv_header(table)
        missing = [c for c in cols if c not in variables[table]]
        if missing:
            raise RuntimeError(f"{table}: columnas sin entrada en el diccionario: {missing}")
        ddl = ",\n  ".join(f"{c} {sql_type(c)}" for c in cols)
        conn.execute(f"CREATE TABLE censo.{table} (\n  {ddl}\n)")
        conn.execute(f"COMMENT ON TABLE censo.{table} IS {quote(TABLE_COMMENTS[table])}")
        for c in cols:
            v = variables[table][c]
            note = f"{v.description}. Universo: {v.universe or '—'}."
            if v.kind == "cantidad":
                note += " Códigos -99/-66 cargados como NULL."
            elif v.kind == "categorica":
                note += " Etiquetas en censo.catalogo."
            conn.execute(f"COMMENT ON COLUMN censo.{table}.{c} IS {quote(note)}")


def load_table(conn, table: str, variables) -> int:
    with open_csv(table) as fh, conn.cursor() as cur:
        with cur.copy(f"COPY censo.{table} FROM STDIN WITH (FORMAT csv, DELIMITER ';', HEADER true, NULL '')") as cp:
            while block := fh.read(1 << 20):
                cp.write(block)
        rows = cur.rowcount
    quantity = [v.name for v in variables[table].values() if v.kind == "cantidad"]
    if quantity:
        sets = ", ".join(f"{c} = CASE WHEN {c} < 0 THEN NULL ELSE {c} END" for c in quantity)
        where = " OR ".join(f"{c} < 0" for c in quantity)
        cur = conn.execute(f"UPDATE censo.{table} SET {sets} WHERE {where}")
        log(f"{table}: {cur.rowcount:,} filas con códigos especiales en variables de cantidad → NULL")
    return rows


def create_keys_and_indexes(conn) -> None:
    for table in TABLES:
        cols = ", ".join(PRIMARY_KEYS[table])
        conn.execute(f"ALTER TABLE censo.{table} ADD PRIMARY KEY ({cols})")
    for table, (cols, ref) in FOREIGN_KEYS.items():
        conn.execute(f"ALTER TABLE censo.{table} ADD FOREIGN KEY {cols} REFERENCES {ref}")
    for table in TABLES:
        for col in ("region", "comuna"):
            conn.execute(f"CREATE INDEX ON censo.{table} ({col})")


def load_dictionary_tables(conn, variables, territories) -> None:
    conn.execute("""
        CREATE TABLE censo.regiones (
          region smallint PRIMARY KEY, nombre text NOT NULL);
        CREATE TABLE censo.provincias (
          provincia smallint PRIMARY KEY, nombre text NOT NULL,
          region smallint NOT NULL REFERENCES censo.regiones);
        CREATE TABLE censo.comunas (
          comuna smallint PRIMARY KEY, nombre text NOT NULL,
          provincia smallint NOT NULL REFERENCES censo.provincias,
          region smallint NOT NULL REFERENCES censo.regiones);
        CREATE TABLE censo.territorios_especificos (
          codigo integer PRIMARY KEY, nombre text NOT NULL);
        CREATE TABLE censo.variables (
          tabla text, variable text, descripcion text NOT NULL, universo text, rango text,
          tipo text NOT NULL CHECK (tipo IN ('llave','territorio','cantidad','categorica')),
          PRIMARY KEY (tabla, variable));
        CREATE TABLE censo.catalogo (
          tabla text, variable text, codigo text, etiqueta text NOT NULL,
          es_rango boolean NOT NULL, conteo_oficial bigint,
          PRIMARY KEY (tabla, variable, codigo),
          FOREIGN KEY (tabla, variable) REFERENCES censo.variables);
        COMMENT ON TABLE censo.regiones IS 'Regiones de Chile (código INE 1–16).';
        COMMENT ON TABLE censo.provincias IS 'Provincias (código = región*10 + n).';
        COMMENT ON TABLE censo.comunas IS 'Comunas (código = provincia*100 + n). 346 comunas.';
        COMMENT ON TABLE censo.territorios_especificos IS
          'Códigos de comunas, regiones y países usados en lugar de nacimiento, residencia hace 5 años, nacionalidad y lugar de trabajo (*_esp).';
        COMMENT ON TABLE censo.variables IS 'Diccionario de variables del INE: descripción, universo y tipo de cada columna.';
        COMMENT ON TABLE censo.catalogo IS
          'Código → etiqueta de cada variable, con el conteo oficial del INE. codigo ''NA'' = no aplica (NULL en la tabla); -99 = no respuesta; -66 = anonimizado.';
    """)
    with conn.cursor() as cur:
        with cur.copy("COPY censo.regiones FROM STDIN") as cp:
            for r in territories["region"]:
                cp.write_row(r)
        with cur.copy("COPY censo.provincias FROM STDIN") as cp:
            for r in territories["provincia"]:
                cp.write_row(r)
        with cur.copy("COPY censo.comunas FROM STDIN") as cp:
            for r in territories["comuna"]:
                cp.write_row(r)
        with cur.copy("COPY censo.territorios_especificos FROM STDIN") as cp:
            for r in territories["especifico"]:
                cp.write_row(r)
        with cur.copy("COPY censo.variables FROM STDIN") as cp:
            for table in TABLES:
                for v in variables[table].values():
                    cp.write_row((table, v.name, v.description, v.universe, v.value_range, v.kind))
        with cur.copy("COPY censo.catalogo FROM STDIN") as cp:
            for table in TABLES:
                for v in variables[table].values():
                    for c in v.categories:
                        cp.write_row((table, v.name, c.code, c.label, c.is_range, c.count))


def grant_reader(conn) -> None:
    conn.execute(f"GRANT USAGE ON SCHEMA censo TO {READER}")
    conn.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA censo TO {READER}")


def main() -> int:
    missing = [t for t in TABLES if not source(t)] + ([] if DICTIONARY.exists() else ["diccionario"])
    if missing:
        print(f"Falta en {DATA_DIR}: {', '.join(missing)}. Descárgalo con: python -m ingest.censo.descargar",
              file=sys.stderr)
        return 1
    t_all = time.perf_counter()
    variables = read_variables(DICTIONARY)
    territories = read_territories(DICTIONARY)
    with pg_connect() as conn:
        create_schema(conn, variables)
        log("esquema censo creado")
        for table in TABLES:
            t0 = time.perf_counter()
            rows = load_table(conn, table, variables)
            log(f"{table}: {rows:,} filas cargadas", t0)
        t0 = time.perf_counter()
        create_keys_and_indexes(conn)
        log("llaves, llaves foráneas e índices", t0)
        load_dictionary_tables(conn, variables, territories)
        log("territorios, variables y catálogo")
        grant_reader(conn)
        t0 = time.perf_counter()
        conn.execute("VACUUM ANALYZE censo.viviendas")
        conn.execute("VACUUM ANALYZE censo.hogares")
        conn.execute("VACUUM ANALYZE censo.personas")
        conn.execute("ANALYZE")
        size = conn.execute(
            "SELECT pg_size_pretty(sum(pg_total_relation_size(c.oid))) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'censo' AND c.relkind = 'r'"
        ).fetchone()[0]
        log(f"VACUUM ANALYZE; tamaño del esquema: {size}", t0)
    log("carga completa", t_all)

    from ingest.censo.validar import main as validate
    return validate()


if __name__ == "__main__":
    sys.exit(main())
