"""Velocidad base de Ollama con un prompt largo (~4.000 tokens), como el de text-to-SQL.

Mide, por modelo:
  - frío:   prompt nuevo (sin caché de prefijo) → tiempo al primer token real.
  - caché:  mismo prefijo largo, pregunta final distinta → efecto de la caché de prefijo.
  - velocidad de procesamiento del prompt y de generación (tok/s).

Uso:  uv run scripts/bench_ollama.py [modelo ...]     (por defecto: LLM_MODEL del .env)
      uv run scripts/bench_ollama.py --cpu --hilos 8 qwen3.6:35b   (solo CPU, como un VPS)
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")


def build_schema_prompt(target_tokens: int = 4000) -> str:
    """Esquema ficticio de tablas del censo, repetido hasta ~target_tokens (≈3,5 caracteres por token)."""
    block = []
    for i in range(1, 200):
        block.append(
            f"-- Tabla censo.tabla_{i}: variables del módulo {i} del cuestionario.\n"
            f"CREATE TABLE censo.tabla_{i} (id_vivienda bigint, id_hogar int, id_persona int, "
            f"region smallint, comuna int, area smallint, p{i}_codigo smallint, p{i}_descripcion text);\n"
            f"-- p{i}_codigo: código de la respuesta a la pregunta {i}; ver catálogo censo.cat_p{i}.\n"
        )
        if len("".join(block)) / 3.5 >= target_tokens:
            break
    return "".join(block)


EXTRA_OPTIONS: dict = {}  # --cpu / --hilos N (simular un VPS sin GPU)


def run(model: str, system: str, question: str) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
        "stream": True,
        "think": False,
        "options": {"temperature": 0, "num_predict": 128, **EXTRA_OPTIONS},
    }
    t0 = time.perf_counter()
    ttft = None
    final = {}
    with httpx.stream("POST", f"{OLLAMA_URL}/api/chat", json=payload, timeout=900) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            if ttft is None and chunk.get("message", {}).get("content"):
                ttft = time.perf_counter() - t0
            if chunk.get("done"):
                final = chunk
    ns = 1e9
    return {
        "ttft_s": ttft,
        "total_s": time.perf_counter() - t0,
        "load_s": final.get("load_duration", 0) / ns,
        "prompt_tokens": final.get("prompt_eval_count", 0),
        "prompt_tps": final.get("prompt_eval_count", 0) / max(final.get("prompt_eval_duration", 1) / ns, 1e-9),
        "gen_tokens": final.get("eval_count", 0),
        "gen_tps": final.get("eval_count", 0) / max(final.get("eval_duration", 1) / ns, 1e-9),
    }


def bench(model: str) -> None:
    schema = build_schema_prompt()
    # Carga el modelo (y descarta el tiempo de carga de las mediciones).
    warm = run(model, "Eres un asistente.", "Di hola.")
    print(f"\n## {model}  (carga en frío: {warm['load_s']:.1f}s)")
    # Prefijo único para que no lo encuentre en caché.
    system = f"Sesión {uuid.uuid4()}. Eres un experto en SQL de PostgreSQL. Esquema:\n{schema}"
    rows = [
        ("frío", run(model, system, "Escribe el SQL para contar personas por región en censo.tabla_1.")),
        ("caché", run(model, system, "Escribe el SQL para contar personas por comuna en censo.tabla_2.")),
    ]
    print("| caso | tokens prompt | 1er token (s) | prompt tok/s | gen tok/s | total (s) |")
    print("|---|---|---|---|---|---|")
    for name, m in rows:
        print(
            f"| {name} | {m['prompt_tokens']} | {m['ttft_s']:.1f} | {m['prompt_tps']:.0f} "
            f"| {m['gen_tps']:.1f} | {m['total_s']:.1f} |"
        )


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--cpu" in args:  # sin capas en GPU
        args.remove("--cpu")
        EXTRA_OPTIONS["num_gpu"] = 0
    if "--hilos" in args:  # limita los hilos de CPU, como en un VPS chico
        i = args.index("--hilos")
        EXTRA_OPTIONS["num_thread"] = int(args[i + 1])
        del args[i : i + 2]
    models = args or [os.getenv("LLM_MODEL", "qwen3.6:35b")]
    for m in models:
        bench(m)
