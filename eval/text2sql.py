"""Harness de evaluación text-to-SQL sobre el censo.

Para cada combinación modelo × contexto (A esquema, B semántica, C wren):
  pregunta → LLM (Ollama) → SQL → (C: Wren lo traduce a Postgres) → se ejecuta con
  el rol de solo lectura → se compara con el resultado del SQL correcto.

Mide: acierto por ejecución, tiempo al primer token (frío y con caché de prefijo),
tiempo total, tokens del prompt, SQL inválido y errores de ejecución.

Uso:
  uv run python -m eval.text2sql --modelos qwen3.5:9b qwen3.6:35b --contextos A B C
  uv run python -m eval.text2sql --modelos qwen3.5:9b --contextos B --think --votos 4
  uv run python -m eval.text2sql --preguntas s01 x01        # subconjunto
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx
import psycopg
import yaml
from dotenv import load_dotenv

from semantica.contexto import WREN_PROJECT, build

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
QUESTIONS_FILE = ROOT / "eval" / "preguntas_censo.yml"
RESULTS_DIR = ROOT / "eval" / "resultados"
MAX_ROWS = 1000


# ----------------------------------------------------------------------------- base de datos
def reader_conn() -> psycopg.Connection:
    """Conexión con el rol del LLM (solo lectura, statement_timeout 60 s)."""
    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"), port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ia_local"),
        user=os.getenv("LECTOR_USER", "lector_llm"), password=os.environ["LECTOR_PASSWORD"],
        autocommit=True,
    )


def run_sql(conn, sql: str) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchmany(MAX_ROWS + 1)


class WrenTranslator:
    """Traduce SQL escrito sobre los modelos de Wren a SQL de Postgres (sin LLM)."""

    def __init__(self) -> None:
        from wren.engine import WrenEngine

        mdl = (WREN_PROJECT / "target" / "mdl.json").read_text(encoding="utf-8")
        self.engine = WrenEngine(base64.b64encode(mdl.encode()).decode(), "postgres", {})

    def __call__(self, sql: str) -> str:
        return self.engine.dry_plan(sql)


# ----------------------------------------------------------------------------- comparación
def _norm(v):
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        return round(float(v), 1) + 0.0
    if isinstance(v, str):
        return v.strip().lower()
    return v


def _key(v) -> tuple:
    return (v is None, str(type(v)), v if v is not None else 0)


def same_result(gold: list[tuple], pred: list[tuple], ordered: bool) -> bool:
    """Mismas filas que el SQL correcto. Se aceptan columnas extra y decimales redondeados a 1 cifra."""
    if len(gold) != len(pred):
        return False
    if not gold:
        return True
    gold = [tuple(_norm(v) for v in r) for r in gold]
    pred = [tuple(_norm(v) for v in r) for r in pred]
    gcols, pcols = list(zip(*gold)), list(zip(*pred))
    mapping, used = [], set()
    for gc in gcols:
        target = sorted(gc, key=_key)
        match = next((k for k, pc in enumerate(pcols) if k not in used and sorted(pc, key=_key) == target), None)
        if match is None:
            return False
        mapping.append(match)
        used.add(match)
    projected = [tuple(r[k] for k in mapping) for r in pred]
    return projected == gold if ordered else Counter(projected) == Counter(gold)


# ----------------------------------------------------------------------------- LLM
def ask(model: str, system: str, question: str, think: bool, temperature: float) -> dict:
    payload = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
        "stream": True, "think": think, "keep_alive": "30m",
        "options": {"temperature": temperature, "num_predict": 6144 if think else 1024, "seed": 42 if temperature == 0 else None},
    }
    t0 = time.perf_counter()
    ttft = None
    content, thinking, final = [], [], {}
    with httpx.stream("POST", f"{OLLAMA_URL}/api/chat", json=payload, timeout=900) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line:
                continue
            chunk = json.loads(line)
            msg = chunk.get("message", {})
            if msg.get("thinking"):
                thinking.append(msg["thinking"])
                ttft = ttft or time.perf_counter() - t0
            if msg.get("content"):
                content.append(msg["content"])
                ttft = ttft or time.perf_counter() - t0
            if chunk.get("done"):
                final = chunk
    ns = 1e9
    return {
        "content": "".join(content), "thinking": "".join(thinking),
        "ttft_s": ttft, "total_s": time.perf_counter() - t0,
        "load_s": final.get("load_duration", 0) / ns,
        "prompt_tokens": final.get("prompt_eval_count", 0),
        "prompt_s": final.get("prompt_eval_duration", 0) / ns,
        "gen_tokens": final.get("eval_count", 0),
    }


def extract_sql(text: str) -> str | None:
    m = re.search(r"```(?:sql)?\s*(.+?)```", text, re.S | re.I)
    sql = m.group(1) if m else text
    m = re.search(r"\b(WITH|SELECT)\b.*", sql, re.S | re.I)
    if not m:
        return None
    return m.group(0).strip().rstrip(";").strip()


# ----------------------------------------------------------------------------- evaluación
def evaluate_answer(conn, translate, sql: str | None, golds: list[list[tuple]], ordered: bool) -> dict:
    out = {"sql": sql, "sql_pg": None, "error": None, "correct": False, "gold_index": None, "rows": None}
    if not sql:
        out["error"] = "sin SQL en la respuesta"
        return out
    try:
        out["sql_pg"] = translate(sql) if translate else sql
    except Exception as e:  # noqa: BLE001
        out["error"] = f"wren: {type(e).__name__}: {str(e)[:300]}"
        return out
    try:
        rows = run_sql(conn, out["sql_pg"])
    except psycopg.Error as e:
        out["error"] = f"postgres: {type(e).__name__}: {str(e).strip()[:300]}"
        return out
    out["rows"] = [list(map(lambda v: float(v) if isinstance(v, Decimal) else v, r)) for r in rows[:5]]
    for i, gold in enumerate(golds):
        if same_result(gold, rows, ordered):
            out["correct"], out["gold_index"] = True, i
            break
    out["_result_key"] = repr(sorted((tuple(_norm(v) for v in r) for r in rows), key=repr))
    return out


def run_config(model: str, kind: str, questions: list[dict], golds: dict, think: bool, votes: int, log) -> list[dict]:
    system = build(kind)
    translate = WrenTranslator() if kind == "C" else None
    ask(model, "Eres un asistente.", "Di OK.", think=False, temperature=0)  # carga el modelo (no se mide)
    results = []
    with reader_conn() as conn:
        for i, q in enumerate(questions):
            samples = []
            for v in range(votes):
                temp = 0.0 if votes == 1 else 0.7
                resp = ask(model, system, q["pregunta"], think, temp)
                ev = evaluate_answer(conn, translate, extract_sql(resp["content"]), golds[q["id"]], q.get("orden_importa", False))
                samples.append((resp, ev))
            # Voto por ejecución: gana el resultado más repetido entre las respuestas que se ejecutaron.
            keys = Counter(ev.get("_result_key") for _, ev in samples if ev.get("_result_key"))
            if keys:
                best_key = keys.most_common(1)[0][0]
                resp, ev = next((r, e) for r, e in samples if e.get("_result_key") == best_key)
            else:
                resp, ev = samples[0]
            row = {
                "modelo": model, "contexto": kind, "think": think, "votos": votes, "id": q["id"],
                "categoria": q["categoria"], "pregunta": q["pregunta"], "orden": i,
                "correcto": ev["correct"], "interpretacion": ev["gold_index"], "error": ev["error"],
                "sql": ev["sql"], "sql_pg": ev["sql_pg"] if kind == "C" else None, "filas": ev["rows"],
                "ttft_s": resp["ttft_s"], "total_s": sum(r["total_s"] for r, _ in samples),
                "prompt_tokens": resp["prompt_tokens"], "prompt_s": resp["prompt_s"], "gen_tokens": resp["gen_tokens"],
                "respuesta": resp["content"][:2000],
            }
            results.append(row)
            log(row)
            mark = "✓" if row["correcto"] else ("✗ " + (row["error"] or "resultado distinto"))[:90]
            print(f"  {q['id']} {mark}  ({row['total_s']:.1f}s, 1er token {row['ttft_s'] or 0:.1f}s)", flush=True)
    return results


def summarize(results: list[dict]) -> str:
    groups = defaultdict(list)
    for r in results:
        groups[(r["modelo"], r["contexto"], r["think"], r["votos"])].append(r)
    cats = ["simple", "territorio", "union", "trampa", "calle"]
    lines = [
        "| Modelo | Contexto | Thinking | Votos | Acierto | " + " | ".join(cats) +
        " | Error SQL | 1er token frío (s) | 1er token con caché (s) | Total medio (s) | Tokens prompt |",
        "|---" * (11 + len(cats)) + "|",
    ]
    for (model, kind, think, votes), rs in groups.items():
        acc = sum(r["correcto"] for r in rs)
        by_cat = []
        for c in cats:
            cr = [r for r in rs if r["categoria"] == c]
            by_cat.append(f"{sum(r['correcto'] for r in cr)}/{len(cr)}" if cr else "—")
        errors = sum(1 for r in rs if r["error"])
        cold = next((r["ttft_s"] for r in rs if r["orden"] == 0), None)
        warm = [r["ttft_s"] for r in rs if r["orden"] > 0 and r["ttft_s"]]
        lines.append(
            f"| {model} | {kind} | {'sí' if think else 'no'} | {votes} | **{acc}/{len(rs)}** ({100 * acc / len(rs):.0f}%) | "
            + " | ".join(by_cat)
            + f" | {errors} | {cold or 0:.1f} | {sum(warm) / max(len(warm), 1):.1f} | "
            f"{sum(r['total_s'] for r in rs) / len(rs):.1f} | {max(r['prompt_tokens'] for r in rs):,} |"
        )
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modelos", nargs="+", default=[os.getenv("LLM_MODEL", "qwen3.6:35b")])
    ap.add_argument("--contextos", nargs="+", default=["A", "B", "C"], choices=["A", "B", "C"])
    ap.add_argument("--think", action="store_true", help="activa el razonamiento (thinking) del modelo")
    ap.add_argument("--votos", type=int, default=1, help="muestras por pregunta con voto por ejecución")
    ap.add_argument("--preguntas", nargs="*", help="ids a evaluar (por defecto todas)")
    ap.add_argument("--etiqueta", default="", help="sufijo para la carpeta de resultados")
    args = ap.parse_args()

    questions = yaml.safe_load(QUESTIONS_FILE.read_text(encoding="utf-8"))["preguntas"]
    if args.preguntas:
        questions = [q for q in questions if q["id"] in set(args.preguntas)]
    golds = {}
    with reader_conn() as conn:
        for q in questions:
            sqls = q["sql_correcto"] if isinstance(q["sql_correcto"], list) else [q["sql_correcto"]]
            golds[q["id"]] = [run_sql(conn, s) for s in sqls]

    run_dir = RESULTS_DIR / (datetime.now().strftime("%Y%m%d-%H%M%S") + (f"-{args.etiqueta}" if args.etiqueta else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    log_file = (run_dir / "resultados.jsonl").open("a", encoding="utf-8")

    def log(row: dict) -> None:
        log_file.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        log_file.flush()

    all_results = []
    for model in args.modelos:
        for kind in args.contextos:
            print(f"\n== {model} · contexto {kind} · think={args.think} · votos={args.votos}", flush=True)
            all_results += run_config(model, kind, questions, golds, args.think, args.votos, log)
    table = summarize(all_results)
    (run_dir / "resumen.md").write_text(table + "\n", encoding="utf-8")
    print("\n" + table + f"\n\nResultados: {run_dir.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
