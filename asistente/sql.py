"""Camino de los números: pregunta → SQL (capa semántica en el prompt) → Postgres con lector_llm → respuesta.

Toda respuesta muestra el SQL ejecutado y la tabla de resultados (principio 5: mostrar el trabajo).

Dominios con áreas (fruticola): la conexión fija app.areas con las áreas del usuario y PostgreSQL solo le deja
leer las tablas de esas áreas (seguridad por fila). El prompt muestra solo esas tablas, y si el SQL nombra otra
tabla del esquema se responde "no tienes acceso" sin ejecutarlo.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache

import httpx
import psycopg

from psycopg import sql as pgsql

from dominios.config import Domain, load
from rag import ROOT  # noqa: F401  (carga .env)
from semantica import generico
from semantica.contexto import build

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.6:35b")
MAX_ROWS = 200
SHOW_ROWS = 20

EXPLAIN_PROMPT = """Explicas en español, en 1 a 3 oraciones, el resultado de una consulta a {description}
Usa SOLO las cifras de la tabla de resultados; no inventes ni recalcules números. Escribe los números con
punto de miles y coma decimal (18.480.432; 94,3) y di la unidad (personas, kilos, cajas, USD, pesos) cuando la
columna la indique. Si la consulta asume algo ({example}), dilo en una frase. No repitas el SQL."""
NOT_IN_AREA = ("No encontré lo necesario para responder esta pregunta en los datos a los que tiene acceso tu área. "
               "Si necesitas esa información, consúltalo con el administrador.")
NO_AREAS = ("No tienes acceso a los datos de {name}: tu usuario no está en ningún área. Pide al administrador "
            "que te agregue a la que corresponde.")


def reader_conn(areas: list[str] | None = None) -> psycopg.Connection:
    """Rol del LLM: solo lectura, sin acceso al esquema rag, statement_timeout 30 s.

    areas: áreas del usuario en un dominio con permisos por área (las fija la aplicación, nunca el LLM)."""
    conn = psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"), port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ia_local"), user=os.getenv("LECTOR_USER", "lector_llm"),
        password=os.environ["LECTOR_PASSWORD"], autocommit=True,
        options=f"-c timezone={os.getenv('ZONA_HORARIA', 'America/Santiago')}")  # «hoy» según la empresa, no UTC
    if areas is not None:
        conn.execute(pgsql.SQL("SET app.areas = {}").format(pgsql.Literal(",".join(areas))))
    return conn


@lru_cache(maxsize=None)
def domain_tables(domain_key: str) -> tuple[str, ...]:
    d = load(domain_key)
    with reader_conn() as conn:  # pg_tables es visible para cualquier rol; no hace falta el administrador
        rows = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename",
                            (d.schema,)).fetchall()
    return tuple(r[0] for r in rows)


def allowed_tables(domain: Domain, areas: list[str] | None) -> list[str]:
    tables = list(domain_tables(domain.key))
    return tables if areas is None else domain.user_tables(areas, tables)


@lru_cache(maxsize=32)
def system_prompt(domain_key: str = "censo", areas: tuple[str, ...] | None = None) -> str:
    """Censo: contexto B de la Fase 2. Otros: semantica/generico.py con las tablas de las áreas del usuario.
    Para un mismo usuario es siempre igual: aprovecha la caché de prefijo."""
    d = load(domain_key)
    if d.context == "censo":
        return build("B", reader_conn)
    with reader_conn(list(areas or ())) as conn:
        return generico.build(d, conn, allowed_tables(d, list(areas or ())))


@dataclass
class SqlAnswer:
    question: str
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    text: str = ""
    error: str | None = None
    attempts: int = 0
    denied: bool = False
    timings: dict = field(default_factory=dict)


def chat(messages: list[dict], num_predict: int = 1024) -> str:
    r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=600, json={
        "model": LLM_MODEL, "stream": False, "think": False, "keep_alive": "60m",
        "options": {"temperature": 0, "num_predict": num_predict, "seed": 42}, "messages": messages})
    r.raise_for_status()
    return r.json()["message"]["content"]


def extract_sql(text: str) -> str | None:
    m = re.search(r"```(?:sql)?\s*(.+?)```", text, re.S | re.I)
    sql = m.group(1) if m else text
    m = re.search(r"\b(WITH|SELECT)\b.*", sql, re.S | re.I)
    if not m:
        return None
    # Sin comentarios: el modelo a veces agrega «; -- Asumiendo que…» después de la consulta.
    sql = re.sub(r"--[^\n]*|/\*.*?\*/", "", m.group(0), flags=re.S).strip().rstrip(";").strip()
    # Una sola sentencia. El rol ya es de solo lectura; esto evita además sentencias encadenadas.
    if ";" in re.sub(r"'[^']*'", "", sql):
        return None
    return sql


def forbidden_tables(sql: str, domain: Domain, allowed: list[str]) -> list[str]:
    """Tablas del esquema del dominio que el SQL nombra y el usuario no puede leer."""
    named = {m.lower() for m in re.findall(rf"\b{re.escape(domain.schema)}\.(\w+)", sql, re.I)}
    return sorted(t for t in named if t in domain_tables(domain.key) and t not in allowed)


def run(sql: str, areas: list[str] | None = None) -> tuple[list[str], list[tuple], bool]:
    with reader_conn(areas) as conn, conn.cursor() as cur:
        cur.execute(sql)
        rows = cur.fetchmany(MAX_ROWS + 1)
        cols = [d.name for d in cur.description or []]
    return cols, rows[:MAX_ROWS], len(rows) > MAX_ROWS


def fmt(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, bool):
        return "sí" if v else "no"
    if isinstance(v, int) or (isinstance(v, Decimal) and v.is_finite() and v.as_tuple().exponent >= 0):
        return f"{int(v):,}".replace(",", ".")   # la suma de enteros llega como Decimal sin decimales
    if isinstance(v, (float, Decimal)):
        return f"{float(v):,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(v)


def table(cols: list[str], rows: list[tuple], limit: int = SHOW_ROWS) -> str:
    if not cols:
        return ""
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(fmt(v) for v in r) + " |" for r in rows[:limit]]
    return "\n".join(lines)


def answer(question: str, domain: Domain | None = None, areas: list[str] | None = None) -> SqlAnswer:
    """areas: None si el dominio no filtra por área (censo); si no, las áreas del usuario (puede ser [])."""
    domain = domain or load("censo")
    out = SqlAnswer(question)
    if domain.restricted:
        areas = sorted(areas or [])
        if not areas:
            out.error = NO_AREAS.format(name=domain.name)
            out.denied = True
            return out
    else:
        areas = None
    allowed = allowed_tables(domain, areas)
    messages = [{"role": "system", "content": system_prompt(domain.key, tuple(areas) if areas is not None else None)},
                {"role": "user", "content": question}]
    t0 = time.perf_counter()
    for attempt in (1, 2):  # un reintento: se le muestra al modelo el error de Postgres
        out.attempts = attempt
        reply = chat(messages)
        out.sql = extract_sql(reply)
        if not out.sql:
            out.error = "El modelo no devolvió una consulta SELECT válida."
            # Con el esquema recortado por área, el modelo a veces explica en prosa que le faltan tablas.
            if domain.restricted and not re.search(r"\bselect\b", reply, re.I):
                out.error = NOT_IN_AREA
                out.denied = True
            break
        denied = forbidden_tables(out.sql, domain, allowed) if domain.restricted else []
        if denied:
            out.error = (f"Para responder haría falta consultar {', '.join(denied)}, y tu área no tiene acceso a "
                         "esa información.")
            out.denied = True
            break
        try:
            out.columns, out.rows, out.truncated = run(out.sql, areas)
            out.error = None
            break
        except psycopg.Error as e:
            out.error = str(e).strip().splitlines()[0][:300]
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": f"Esa consulta falló en PostgreSQL: {out.error}\n"
                                                     "Corrígela y devuelve solo la consulta."}]
    out.timings["sql_s"] = time.perf_counter() - t0
    if out.error:
        return out
    t1 = time.perf_counter()
    out.text = chat([
        {"role": "system", "content": EXPLAIN_PROMPT.format(
            description=domain.description, example=domain.assumption)},
        {"role": "user", "content": f"Pregunta: {question}\n\nSQL:\n{out.sql}\n\nResultados"
                                    f"{' (primeras filas)' if len(out.rows) > SHOW_ROWS else ''}:\n"
                                    f"{table(out.columns, out.rows)}"},
    ], num_predict=300).strip()
    out.timings["explicacion_s"] = time.perf_counter() - t1
    return out


def to_markdown(a: SqlAnswer, domain: Domain | None = None) -> str:
    domain = domain or load("censo")
    if a.denied:
        return a.error
    if a.error:
        body = (f"No pude responder esta pregunta con los datos: {a.error}\n\n"
                f"Prueba a reformularla con más detalle (qué se cuenta y {domain.rephrase_hint}).")
        if a.sql:
            body += f"\n\n<details>\n<summary>Último SQL intentado</summary>\n\n```sql\n{a.sql}\n```\n</details>"
        return body
    note = f"\n\n_Se muestran {SHOW_ROWS} de {len(a.rows)}{'+' if a.truncated else ''} filas._" if len(a.rows) > SHOW_ROWS else ""
    return (f"{a.text}\n\n**Cómo lo calculé** ({domain.source_label}):\n\n```sql\n{a.sql}\n```\n\n"
            f"<details>\n<summary>Resultado de la consulta</summary>\n\n{table(a.columns, a.rows)}{note}\n</details>")
