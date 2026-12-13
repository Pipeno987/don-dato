"""Evaluación de un dominio (empresa) por el camino real del asistente, con los permisos de cada área.

1. Números (dominios/<d>/preguntas.yml): pregunta → asistente/sql.py con el área de la pregunta → filas, que se
   comparan con las del SQL correcto (mismo criterio que eval/text2sql.py). Las preguntas «sin_acceso» aciertan
   solo si el asistente se niega.
2. Documentos (dominios/<d>/preguntas_rag.yml): fugas de datos personales en lo indexado, permisos por área
   (qué tipos de documento recupera cada una), preguntas con fuente y términos clave, y enrutamiento.

Uso:  uv run python -m eval.dominio fruticola                 (todo; ~25 min)
      uv run python -m eval.dominio fruticola --solo sql       (o rag)
      uv run python -m eval.dominio fruticola --preguntas f01 x01
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime

import yaml

from asistente import sql as sql_path
from dominios.config import load
from eval.rag import norm
from eval.text2sql import same_result
from ingest.censo.cargar import pg_connect
from rag import ROOT
from rag.buscar import answer as rag_answer, retrieve
from rag.enrutar import route
from rag.pii import rule_spans


def evaluate_sql(domain, questions: list[dict], log) -> list[str]:
    golds = {}
    with sql_path.reader_conn(list(domain.areas)) as conn:
        for q in questions:
            if q.get("sql_correcto"):
                sqls = q["sql_correcto"] if isinstance(q["sql_correcto"], list) else [q["sql_correcto"]]
                golds[q["id"]] = [conn.execute(s).fetchall() for s in sqls]
    rows = []
    for q in questions:
        area = q.get("area", "gerencia")
        a = sql_path.answer(q["pregunta"], domain, [area])
        if q.get("espera") == "sin_acceso":
            ok = a.denied
        else:
            ok = a.error is None and any(same_result(g, a.rows, q.get("orden_importa", False))
                                         for g in golds[q["id"]])
        row = {"tipo": "sql", "id": q["id"], "categoria": q["categoria"], "area": area, "pregunta": q["pregunta"],
               "ok": ok, "sql": a.sql, "error": a.error, "sin_acceso": a.denied, "intentos": a.attempts,
               "filas": a.rows[:5], "texto": a.text, "tiempos": {k: round(v, 1) for k, v in a.timings.items()}}
        rows.append(row)
        log.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        log.flush()
        total = sum(a.timings.values())
        print(f"  {q['id']} [{area}] {'✓' if ok else '✗'} {(a.error or '')[:90]} ({total:.0f} s)", flush=True)

    by_cat = defaultdict(lambda: [0, 0])
    for r in rows:
        by_cat[r["categoria"]][0] += r["ok"]
        by_cat[r["categoria"]][1] += 1
    hits = sum(r["ok"] for r in rows)
    times = [sum(r["tiempos"].values()) for r in rows if r["tiempos"]]
    report = [f"Números: {hits}/{len(rows)} correctas ({100 * hits / max(len(rows), 1):.0f}%) · "
              + " · ".join(f"{c} {h}/{n}" for c, (h, n) in by_cat.items())
              + (f" · tiempo medio {sum(times) / len(times):.0f} s" if times else "")]
    failed = [r for r in rows if not r["ok"]]
    if failed:
        report.append("Falladas: " + ", ".join(f"{r['id']} ({(r['error'] or 'resultado distinto')[:60]})"
                                                for r in failed))
    return report


def leak_audit(domain) -> dict:
    docs = [json.loads(line) for line in (domain.dir / "documentos.jsonl").read_text(encoding="utf-8").splitlines()]
    with pg_connect() as conn:  # admin: ve todos los fragmentos (sin RLS)
        texts = [r[0] for r in conn.execute("SELECT texto FROM rag.fragmentos WHERE dominio = %s",
                                            (domain.key,)).fetchall()]
    blob = norm("\n".join(texts))
    values = [s["text"] for d in docs for s in d["pii"]]
    found = sorted({v for v in values if norm(v) in blob})
    by_rules = [(s.type, s.text) for t in texts for s in rule_spans(t)]
    return {"documentos": len(docs), "fragmentos": len(texts), "datos_buscados": len(values),
            "datos_encontrados": found, "reglas_encuentran": by_rules}


def evaluate_rag(domain, spec: dict, only: set, log) -> list[str]:
    report = []
    audit = leak_audit(domain)
    log.write(json.dumps({"auditoria": audit}, ensure_ascii=False) + "\n")
    report.append(f"Fugas: {len(audit['datos_encontrados'])} de {audit['datos_buscados']} datos personales de los "
                  f"{audit['documentos']} documentos aparecen en {audit['fragmentos']} fragmentos; las reglas encuentran "
                  f"{len(audit['reglas_encuentran'])} posibles datos sin tapar {audit['reglas_encuentran'][:5]}"
                  + (f"; encontrados: {audit['datos_encontrados'][:10]}" if audit["datos_encontrados"] else ""))
    print(report[-1], flush=True)

    perm_ok = 0
    perms = [q for q in spec.get("permisos", []) if not only or q["id"] in only]
    for q in perms:
        groups = domain.user_doc_groups([q["area"]])
        frags, _ = retrieve(q["pregunta"], groups, domain=domain.key)
        kinds = sorted({f.kind for f in frags})
        ok = not set(kinds) & set(q.get("no_debe_ver", [])) and set(q.get("debe_ver", [])) <= set(kinds)
        perm_ok += ok
        log.write(json.dumps({"tipo": "permiso", **q, "ok": ok, "tipos": kinds}, ensure_ascii=False) + "\n")
        print(f"  permiso {q['id']} [{q['area']}] {'✓' if ok else '✗'} {kinds}", flush=True)
    if perms:
        report.append(f"Permisos de documentos: {perm_ok}/{len(perms)}")

    rows = []
    for q in spec.get("preguntas", []):
        if only and q["id"] not in only:
            continue
        groups = domain.user_doc_groups([q.get("area", "gerencia")])
        t0 = time.perf_counter()
        a = rag_answer(q["pregunta"], groups, domain.key)
        total = time.perf_counter() - t0
        def from_src(f):
            return any(f.key.startswith(f"{domain.key}:{s}") for s in q["fuentes"])
        retrieved = any(from_src(f) for f in a.fragments)
        cited_ok = any(from_src(a.fragments[i - 1]) for i in a.cited if 0 < i <= len(a.fragments))
        missing = [k for k in q.get("debe_mencionar", []) if norm(str(k)) not in norm(a.text)]
        pii = [(s.type, s.text) for s in rule_spans(a.text)]
        row = {"tipo": "rag", "id": q["id"], "pregunta": q["pregunta"], "recuperada": retrieved,
               "cita_correcta": cited_ok, "terminos_faltantes": missing, "pii_en_respuesta": pii,
               "respuesta": a.text, "fuentes": [f.citation for f in a.fragments], "total_s": round(total, 1)}
        rows.append(row)
        log.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"  {q['id']} recup={'✓' if retrieved else '✗'} cita_ok={'✓' if cited_ok else '✗'} "
              f"términos={'✓' if not missing else missing} ({total:.0f} s)", flush=True)
    if rows:
        n = len(rows)
        report.append(f"Documentos ({n}): fuente recuperada {sum(r['recuperada'] for r in rows)}/{n} · cita la fuente "
                      f"correcta {sum(r['cita_correcta'] for r in rows)}/{n} · términos clave "
                      f"{sum(not r['terminos_faltantes'] for r in rows)}/{n} · datos personales en respuestas "
                      f"{sum(bool(r['pii_en_respuesta']) for r in rows)} · tiempo medio "
                      f"{sum(r['total_s'] for r in rows) / n:.0f} s")

    routing = [(q["id"], q["pregunta"], q["ruta"]) for q in spec.get("enrutamiento", [])
               if not only or q["id"] in only]
    routing += [(q["id"], q["pregunta"], "documentos") for q in spec.get("preguntas", [])
                if not only or q["id"] in only]
    hits = 0
    for qid, question, expected in routing:
        r = route(question, domain)
        hits += r["ruta"] == expected
        log.write(json.dumps({"tipo": "ruta", "id": qid, "esperada": expected, **r}, ensure_ascii=False) + "\n")
        if r["ruta"] != expected:
            print(f"  ruta {qid}: esperaba {expected}, dio {r['ruta']} ({r.get('motivo')})", flush=True)
    if routing:
        report.append(f"Enrutamiento: {hits}/{len(routing)} correctas")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dominio")
    ap.add_argument("--solo", choices=["sql", "rag"])
    ap.add_argument("--preguntas", nargs="*")
    args = ap.parse_args()
    domain = load(args.dominio)
    only = set(args.preguntas or [])

    out_dir = ROOT / "eval" / "resultados" / (f"{domain.key}-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True)
    log = (out_dir / "resultados.jsonl").open("w", encoding="utf-8")
    report: list[str] = []
    if args.solo in (None, "sql"):
        qs = yaml.safe_load((domain.dir / "preguntas.yml").read_text(encoding="utf-8"))["preguntas"]
        qs = [q for q in qs if not only or q["id"] in only]
        if qs:
            report += evaluate_sql(domain, qs, log)
    rag_file = domain.dir / "preguntas_rag.yml"
    if args.solo in (None, "rag") and rag_file.exists():
        report += evaluate_rag(domain, yaml.safe_load(rag_file.read_text(encoding="utf-8")), only, log)
    (out_dir / "resumen.md").write_text("\n".join("- " + line for line in report) + "\n", encoding="utf-8")
    print("\n" + "\n".join(report) + f"\n\nResultados: {out_dir.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
