"""Prueba rápida de la Fase 0.

Verifica, en orden:
  1. Conexión a PostgreSQL y extensión pgvector.
  2. Que el rol del LLM puede leer pero no escribir.
  3. Que un contenedor llega a Ollama del host (vía ollama-proxy).
  4. Un embedding de bge-m3 guardado y buscado en pgvector.
  5. Una respuesta del LLM.

Uso:  uv run scripts/smoke_test.py
Sale con código 1 si algún paso falla.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

PG = dict(
    host=os.getenv("POSTGRES_HOST", "localhost"),
    port=int(os.getenv("POSTGRES_PORT", "5432")),
    dbname=os.getenv("POSTGRES_DB", "ia_local"),
)
ADMIN = dict(user=os.getenv("POSTGRES_USER", "admin"), password=os.environ["POSTGRES_PASSWORD"])
READER = dict(user=os.getenv("LECTOR_USER", "lector_llm"), password=os.environ["LECTOR_PASSWORD"])
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.6:35b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")

TEST_TABLE = "prueba_humo"
EMBED_DIM = 1024  # bge-m3

STEPS: list[tuple[str, object]] = []
results: list[tuple[str, bool, str]] = []


def step(name: str):
    """Decorador: registra el paso para ejecutarlo en orden desde main()."""

    def wrap(fn):
        STEPS.append((name, fn))
        return fn

    return wrap


def run_steps() -> None:
    for name, fn in STEPS:
        t0 = time.perf_counter()
        try:
            detail = fn() or ""
            ok = True
        except Exception as exc:  # noqa: BLE001 - queremos reportar cualquier falla
            detail = f"{type(exc).__name__}: {exc}"
            ok = False
        results.append((name, ok, detail))
        mark = "OK   " if ok else "FALLA"
        print(f"[{mark}] {name} ({time.perf_counter() - t0:.1f}s)\n        {detail}")


def embed(texts: list[str]) -> list[list[float]]:
    r = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": texts}, timeout=120)
    r.raise_for_status()
    return r.json()["embeddings"]


def to_pgvector(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


@step("1. PostgreSQL + pgvector")
def check_postgres():
    with psycopg.connect(**PG, **ADMIN) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        version = conn.execute("SHOW server_version").fetchone()[0]
        vec = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()[0]
        # Tabla de prueba: se borra al final del script.
        conn.execute(f"DROP TABLE IF EXISTS {TEST_TABLE}")
        conn.execute(
            f"CREATE TABLE {TEST_TABLE} (id serial PRIMARY KEY, texto text NOT NULL, embedding vector({EMBED_DIM}))"
        )
    return f"PostgreSQL {version}, pgvector {vec}"


@step("2. Rol del LLM: lee pero no escribe")
def check_reader_role():
    with psycopg.connect(**PG, **READER, autocommit=True) as conn:
        conn.execute(f"SELECT count(*) FROM {TEST_TABLE}").fetchone()
        attempts = (
            f"INSERT INTO {TEST_TABLE} (texto) VALUES ('no debería quedar')",
            "CREATE TABLE intento_escritura (x int)",
            "CREATE TEMP TABLE intento_temp (x int)",
        )
        # Se prueban las dos capas por separado:
        #   a) transacciones de solo lectura (default_transaction_read_only = on)
        #   b) falta de privilegios, aunque el rol desactive (a) en su sesión.
        layers = {}
        for layer, setup in (("solo lectura", None), ("privilegios", "SET default_transaction_read_only = off")):
            if setup:
                conn.execute(setup)
            errors = set()
            for sql in attempts:
                try:
                    conn.execute(sql)
                except psycopg.Error as exc:
                    errors.add(type(exc).__name__)
                else:
                    raise AssertionError(f"el rol lector pudo ejecutar ({layer}): {sql}")
            layers[layer] = "/".join(sorted(errors))
    detail = "; ".join(f"{k}: {v}" for k, v in layers.items())
    return f"{READER['user']} hace SELECT; INSERT/CREATE/TEMP bloqueados en ambas capas ({detail})"


@step("3. Un contenedor llega a Ollama del host")
def check_container_to_ollama():
    # Usa bash dentro del contenedor de Postgres (no trae curl): GET /api/version por /dev/tcp.
    script = (
        "exec 3<>/dev/tcp/host.docker.internal/11434 && "
        "printf 'GET /api/version HTTP/1.0\\r\\nHost: host.docker.internal\\r\\n\\r\\n' >&3 && "
        "cat <&3"
    )
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "db", "timeout", "10", "bash", "-c", script],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    if out.returncode != 0 or '"version"' not in out.stdout:
        raise RuntimeError(
            "sin respuesta de Ollama desde el contenedor en 10 s. ¿Está arriba ollama-proxy? "
            "¿Permite el firewall (ufw) el puerto 11434 desde las redes de Docker? (ver docs/BITACORA.md)"
        )
    body = out.stdout.split("\n\n", 1)[-1].strip()  # text=True normaliza \r\n a \n
    return f"db → host.docker.internal:11434 responde {body}"


@step("4. Embedding bge-m3 guardado y buscado en pgvector")
def check_embeddings():
    docs = [
        "La comuna de Santiago tiene más mujeres que hombres.",
        "Un hogar es un grupo de personas que comparten la vivienda y el presupuesto de alimentación.",
        "La vivienda rural se ubica fuera de los límites urbanos.",
    ]
    query = "¿Cómo se define un hogar en el censo?"
    vectors = embed(docs + [query])
    if len(vectors[0]) != EMBED_DIM:
        raise AssertionError(f"dimensión {len(vectors[0])}, se esperaba {EMBED_DIM}")
    with psycopg.connect(**PG, **ADMIN) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                f"INSERT INTO {TEST_TABLE} (texto, embedding) VALUES (%s, %s::vector)",
                [(t, to_pgvector(v)) for t, v in zip(docs, vectors)],
            )
            cur.execute(
                f"SELECT texto, 1 - (embedding <=> %s::vector) AS similitud FROM {TEST_TABLE} "
                "ORDER BY embedding <=> %s::vector LIMIT 1",
                (to_pgvector(vectors[-1]), to_pgvector(vectors[-1])),
            )
            best, sim = cur.fetchone()
    if best != docs[1]:
        raise AssertionError(f"el más cercano debió ser la definición de hogar; fue: {best!r}")
    return f"dim {EMBED_DIM}; «{query}» → «{best[:45]}…» (similitud coseno {sim:.3f})"


@step(f"5. Respuesta del LLM ({LLM_MODEL})")
def check_llm():
    t0 = time.perf_counter()
    r = httpx.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": LLM_MODEL,
            "messages": [{"role": "user", "content": "Responde solo con el número: ¿cuántas regiones tiene Chile?"}],
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_predict": 20},
        },
        timeout=300,
    )
    r.raise_for_status()
    data = r.json()
    answer = data["message"]["content"].strip()
    if not answer:
        raise AssertionError("respuesta vacía")
    tps = data["eval_count"] / (data["eval_duration"] / 1e9)
    return f"«{answer}» en {time.perf_counter() - t0:.1f}s ({tps:.0f} tok/s de generación)"


def cleanup():
    try:
        with psycopg.connect(**PG, **ADMIN) as conn:
            conn.execute(f"DROP TABLE IF EXISTS {TEST_TABLE}")
    except psycopg.Error:
        pass


if __name__ == "__main__":
    try:
        run_steps()
    finally:
        cleanup()
    failed = [name for name, ok, _ in results if not ok]
    print("\n" + ("Prueba rápida: TODO OK" if not failed else f"Prueba rápida: {len(failed)} paso(s) fallaron"))
    sys.exit(1 if failed else 0)
