"""Evaluación de punta a punta (Fase 4): las 50 preguntas hechas desde el chat de Open WebUI.

Pregunta como lo haría una persona: inicia sesión en Open WebUI con un usuario de prueba y usa su API
de chat (la misma que usa la interfaz), con el modelo «asistente-censo». Se evalúa lo que ve el usuario:

  - 30 preguntas de cifras (eval/preguntas_censo.yml): la respuesta debe mostrar el SQL; ese SQL se ejecuta
    con el rol de solo lectura y se compara con el SQL correcto (mismo criterio de la Fase 2).
  - 20 preguntas de metodología (eval/preguntas_rag.yml): la respuesta debe traer «Fuentes» y al menos una
    de ellas debe ser el documento y la página correctos; además se revisan los términos clave.
  - Permisos (p01–p04) con analista (ve reclamos) y visita (no los ve), sin datos personales en la respuesta.
  - Acceso directo al asistente sin pasar por Open WebUI: sin clave o sin identidad firmada, se rechaza.

Uso:  uv run python -m eval.chat            (~15 min; requiere `docker compose up -d` y configurar.py)
      uv run python -m eval.chat --preguntas s01 m03
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import time
from datetime import datetime

import httpx
import yaml

from eval.rag import norm
from eval.text2sql import reader_conn, run_sql, same_result
from ingest.censo.cargar import pg_connect
from rag import ROOT
from rag.pii import rule_spans

URL = f"http://localhost:{os.getenv('WEBUI_PORT', '3000')}"
MODEL = "asistente-censo"
SQL_BLOCK = re.compile(r"\*\*Cómo lo calculé\*\*.*?```sql\s*(.+?)```", re.S)
SOURCES = re.compile(r"\*\*Fuentes\*\*\s*\n\n((?:\d+\. .+\n?)+)")


def login(prefix: str) -> httpx.Client:
    c = httpx.Client(base_url=URL, timeout=900)
    r = c.post("/api/v1/auths/signin", json={"email": os.environ[f"{prefix}_EMAIL"],
                                             "password": os.environ[f"{prefix}_PASSWORD"]})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return c


def ask(c: httpx.Client, question: str) -> tuple[str, float]:
    t0 = time.perf_counter()
    r = c.post("/api/chat/completions", json={"model": MODEL, "stream": False,
                                              "messages": [{"role": "user", "content": question}]})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"], time.perf_counter() - t0


def cited_sources(text: str) -> list[str]:
    m = SOURCES.search(text)
    return [re.sub(r"^\d+\. ", "", line).strip() for line in m.group(1).strip().splitlines()] if m else []


def direct_access_checks() -> dict:
    """Llama al asistente desde dentro de la red de Docker (su puerto no se publica) sin pasar por Open WebUI."""
    code = (
        "import json, os, urllib.request as u\n"
        "def post(h):\n"
        "    req = u.Request('http://asistente:8000/v1/chat/completions', method='POST', headers={'Content-Type': 'application/json', **h},\n"
        "                    data=json.dumps({'messages': [{'role': 'user', 'content': 'hola'}]}).encode())\n"
        "    try: return u.urlopen(req, timeout=30).status\n"
        "    except u.HTTPError as e: return e.code\n"
        "key = os.environ['OPENAI_API_KEYS'].split(';')[0]\n"
        "print(json.dumps({'sin_clave': post({}), 'clave_sin_identidad': post({'Authorization': 'Bearer ' + key}),\n"
        "                  'identidad_falsa': post({'Authorization': 'Bearer ' + key, 'X-OpenWebUI-User-Jwt': 'a.b.c'})}))\n")
    out = subprocess.run(["docker", "compose", "exec", "-T", "open-webui", "python", "-c", code],
                         cwd=ROOT, capture_output=True, text=True, timeout=120)
    checks = json.loads(out.stdout.strip().splitlines()[-1])
    try:
        httpx.get("http://localhost:8000/salud", timeout=3)
        checks["puerto_publicado"] = True
    except httpx.HTTPError:
        checks["puerto_publicado"] = False
    return checks


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preguntas", nargs="*", help="ids a evaluar (por defecto todas)")
    args = ap.parse_args()
    only = set(args.preguntas or [])

    sql_q = yaml.safe_load((ROOT / "eval" / "preguntas_censo.yml").read_text(encoding="utf-8"))["preguntas"]
    rag_spec = yaml.safe_load((ROOT / "eval" / "preguntas_rag.yml").read_text(encoding="utf-8"))
    if only:
        sql_q = [q for q in sql_q if q["id"] in only]
        rag_spec = {k: [q for q in v if q["id"] in only] for k, v in rag_spec.items()}
    with pg_connect() as conn:
        titles = dict(conn.execute("SELECT clave, titulo FROM rag.documentos").fetchall())

    out_dir = ROOT / "eval" / "resultados" / ("chat-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True)
    log = (out_dir / "resultados.jsonl").open("w", encoding="utf-8")
    analyst, visitor = login("PRUEBA_ANALISTA"), login("PRUEBA_VISITA")
    report: list[str] = []

    def write(row: dict) -> None:
        log.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        log.flush()

    # 1. Cifras
    rows = []
    with reader_conn() as db:
        for q in sql_q:
            text, secs = ask(analyst, q["pregunta"])
            m = SQL_BLOCK.search(text)
            sql = m.group(1).strip() if m else None
            golds = q["sql_correcto"] if isinstance(q["sql_correcto"], list) else [q["sql_correcto"]]
            correct, error = False, None
            if sql:
                try:
                    got = run_sql(db, sql)
                    correct = any(same_result(run_sql(db, g), got, q.get("orden_importa", False)) for g in golds)
                except Exception as e:  # noqa: BLE001
                    error = str(e).strip()[:200]
            row = {"tipo": "sql", "id": q["id"], "categoria": q["categoria"], "pregunta": q["pregunta"],
                   "ruta_sql": bool(sql), "correcta": correct, "error": error, "sql": sql, "respuesta": text,
                   "segundos": round(secs, 1)}
            rows.append(row)
            write(row)
            print(f"  {q['id']} ruta_sql={'✓' if sql else '✗'} correcta={'✓' if correct else '✗'} ({secs:.0f}s)", flush=True)
    if rows:
        n = len(rows)
        report.append(f"Cifras ({n}): muestran SQL {sum(r['ruta_sql'] for r in rows)}/{n} · resultado correcto "
                      f"{sum(r['correcta'] for r in rows)}/{n} ({100 * sum(r['correcta'] for r in rows) / n:.0f}%) · "
                      f"tiempo medio {sum(r['segundos'] for r in rows) / n:.0f}s, máx. {max(r['segundos'] for r in rows):.0f}s")

    # 2. Metodología
    rows = []
    for q in rag_spec.get("metodologia", []):
        text, secs = ask(analyst, q["pregunta"])
        cited = cited_sources(text)
        expected = {titles[s["doc"]] + (f", p. {p}" if p else "") for s in q["fuentes"]
                    for p in (s.get("paginas") or [None])}
        expected_docs = {titles[s["doc"]] for s in q["fuentes"] if not s.get("paginas")}
        cited_ok = any(c in expected or c.split(", p. ")[0] in expected_docs for c in cited)
        missing = [k for k in q["debe_mencionar"] if norm(k) not in norm(text)]
        row = {"tipo": "metodologia", "id": q["id"], "pregunta": q["pregunta"], "ruta_documentos": bool(cited) and "```sql" not in text,
               "cita_correcta": cited_ok, "terminos_faltantes": missing, "citadas": cited, "respuesta": text,
               "segundos": round(secs, 1)}
        rows.append(row)
        write(row)
        print(f"  {q['id']} fuentes={'✓' if cited else '✗'} cita_ok={'✓' if cited_ok else '✗'} "
              f"términos={'✓' if not missing else missing} ({secs:.0f}s)", flush=True)
    if rows:
        n = len(rows)
        report.append(f"Metodología ({n}): con fuentes {sum(r['ruta_documentos'] for r in rows)}/{n} · cita la fuente correcta "
                      f"{sum(r['cita_correcta'] for r in rows)}/{n} · términos clave {sum(not r['terminos_faltantes'] for r in rows)}/{n} · "
                      f"tiempo medio {sum(r['segundos'] for r in rows) / n:.0f}s, máx. {max(r['segundos'] for r in rows):.0f}s")

    # 3. Permisos: el grupo lo decide Open WebUI según el usuario, no la pregunta
    ok_count, perms = 0, rag_spec.get("permisos", [])
    for q in perms:
        user = analyst if "atencion_clientes" in q["grupos"] else visitor
        text, secs = ask(user, q["pregunta"])
        complaints = [c for c in cited_sources(text) + re.findall(r"Reclamo r\d+", text) if c.startswith("Reclamo")]
        pii = [text[s:e] for s, e, _ in rule_spans(text)]
        ok = {"sin_reclamos": not complaints, "con_reclamos": bool(complaints), "sin_datos_personales": not pii}[q["espera"]]
        ok_count += ok
        write({"tipo": "permiso", "id": q["id"], "usuario": "analista" if user is analyst else "visita", "espera": q["espera"],
               "ok": ok, "reclamos": complaints, "datos_personales": pii, "respuesta": text, "segundos": round(secs, 1)})
        print(f"  {q['id']} ({'analista' if user is analyst else 'visita'}) {q['espera']}: {'✓' if ok else '✗'}", flush=True)
    if perms:
        report.append(f"Permisos: {ok_count}/{len(perms)} correctos (visita no ve reclamos; analista sí, sin datos personales)")

    # 4. Acceso directo al asistente
    checks = direct_access_checks()
    write({"tipo": "acceso_directo", **checks})
    direct_ok = (checks["sin_clave"] == 401 and checks["clave_sin_identidad"] == 401 and checks["identidad_falsa"] == 401
                 and not checks["puerto_publicado"])
    report.append(f"Acceso directo al asistente: {'bloqueado ✓' if direct_ok else 'REVISAR ✗'} {checks}")

    (out_dir / "resumen.md").write_text("\n".join("- " + line for line in report) + "\n", encoding="utf-8")
    print("\n" + "\n".join(report) + f"\n\nResultados: {out_dir.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
