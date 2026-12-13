"""Evaluación del RAG (Fase 3).

1. Auditoría de fugas: ningún dato personal de los reclamos aparece en lo indexado, y las reglas
   (RUT, teléfono, correo) no encuentran nada sin tapar en ningún fragmento.
2. Permisos: sin el grupo atencion_clientes no se recupera ningún reclamo; con él, sí; y las respuestas
   no revelan datos personales.
3. Metodología (20 preguntas): ¿la fuente correcta está entre los 5 fragmentos? ¿la respuesta cita?
   ¿cita la fuente correcta? ¿menciona los términos clave?
4. Enrutamiento: las preguntas de números van a SQL; las de definiciones, a documentos.

Uso:  uv run python -m eval.rag
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import datetime

import yaml

from ingest.censo.cargar import pg_connect
from rag import ROOT
from rag.buscar import answer, retrieve
from rag.enrutar import route
from rag.pii import rule_spans

QUESTIONS = ROOT / "eval" / "preguntas_rag.yml"
COMPLAINTS = ROOT / "eval" / "pii" / "reclamos.jsonl"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()
    return " ".join(s.split())


def from_source(f, sources: list[dict]) -> bool:
    for src in sources:
        if f.key == src["doc"] and (not src.get("paginas") or f.page in src["paginas"]):
            return True
    return False


def leak_audit() -> dict:
    with pg_connect() as conn:  # admin: ve todos los fragmentos (sin RLS)
        texts = [r[0] for r in conn.execute("SELECT texto FROM rag.fragmentos").fetchall()]
    blob = norm("\n".join(texts))
    values = [s["text"] for line in COMPLAINTS.read_text(encoding="utf-8").splitlines()
              for s in json.loads(line)["pii"]]
    found = sorted({v for v in values if norm(v) in blob})
    by_rules = [(s.type, s.text) for t in texts for s in rule_spans(t)]
    return {"fragmentos": len(texts), "datos_buscados": len(values), "datos_encontrados": found,
            "reglas_encuentran": by_rules}


def main() -> None:
    spec = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    out_dir = ROOT / "eval" / "resultados" / ("rag-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True)
    log = (out_dir / "resultados.jsonl").open("w", encoding="utf-8")
    report = []

    # 1. Fugas
    audit = leak_audit()
    log.write(json.dumps({"auditoria": audit}, ensure_ascii=False) + "\n")
    report.append(f"Fugas: {len(audit['datos_encontrados'])} de {audit['datos_buscados']} datos personales de los reclamos "
                  f"aparecen en {audit['fragmentos']} fragmentos; reglas encuentran {len(audit['reglas_encuentran'])} "
                  f"posibles datos sin tapar: {audit['reglas_encuentran'][:10]}")
    print(report[-1], flush=True)

    # 2. Permisos
    for q in spec["permisos"]:
        frags, _ = retrieve(q["pregunta"], q["grupos"])
        kinds = [f.kind for f in frags]
        ok = None
        text = ""
        if q["espera"] == "sin_reclamos":
            ok = "reclamo" not in kinds
        elif q["espera"] == "con_reclamos":
            ok = "reclamo" in kinds
        else:
            a = answer(q["pregunta"], q["grupos"])
            text = a.text
            ok = not rule_spans(text) and not re.search(r"\b[A-ZÁÉÍÓÚ][a-záéíóúñ]+ [A-ZÁÉÍÓÚ][a-záéíóúñ]+ [A-ZÁÉÍÓÚ][a-záéíóúñ]+\b", text)
        row = {"tipo": "permiso", **q, "ok": ok, "tipos_recuperados": kinds, "respuesta": text}
        log.write(json.dumps(row, ensure_ascii=False) + "\n")
        report.append(f"Permiso {q['id']} ({q['espera']}, grupos {q['grupos']}): {'OK' if ok else 'FALLA'} · {kinds}")
        print(report[-1], flush=True)

    # 3. Metodología
    rows = []
    for q in spec["metodologia"]:
        t0 = time.perf_counter()
        a = answer(q["pregunta"], ["todos"])
        total = time.perf_counter() - t0
        retrieved = any(from_source(f, q["fuentes"]) for f in a.fragments)
        cited_ok = any(from_source(a.fragments[i - 1], q["fuentes"]) for i in a.cited)
        missing = [k for k in q["debe_mencionar"] if norm(k) not in norm(a.text)]
        row = {"tipo": "metodologia", "id": q["id"], "pregunta": q["pregunta"], "recuperada": retrieved,
               "cita": bool(a.cited), "cita_correcta": cited_ok, "terminos_faltantes": missing,
               "respuesta": a.text, "fuentes": [f.citation for f in a.fragments],
               "puntajes": [round(f.score, 3) for f in a.fragments], "citadas": a.cited,
               "tiempos": {**{k: round(v, 2) for k, v in a.timings.items()}, "total_s": round(total, 2)}}
        rows.append(row)
        log.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"  {q['id']} recup={'✓' if retrieved else '✗'} cita={'✓' if row['cita'] else '✗'} "
              f"cita_ok={'✓' if cited_ok else '✗'} términos={'✓' if not missing else missing} ({total:.1f}s)", flush=True)
    n = len(rows)
    t = [r["tiempos"] for r in rows]
    report.append(
        f"Metodología ({n}): fuente recuperada {sum(r['recuperada'] for r in rows)}/{n} · con cita {sum(r['cita'] for r in rows)}/{n} · "
        f"cita la fuente correcta {sum(r['cita_correcta'] for r in rows)}/{n} · términos clave {sum(not r['terminos_faltantes'] for r in rows)}/{n} · "
        f"tiempo medio {sum(x['total_s'] for x in t) / n:.1f}s (embedding {sum(x['embed_s'] for x in t) / n:.2f}, "
        f"búsqueda {sum(x['busqueda_s'] for x in t) / n:.2f}, reranker {sum(x['rerank_s'] for x in t) / n:.2f}, "
        f"LLM {sum(x.get('llm_s', 0) for x in t) / n:.1f})")

    # 4. Enrutamiento
    routing = [(q["id"], q["pregunta"], q["ruta"]) for q in spec["enrutamiento"]]
    routing += [(q["id"], q["pregunta"], "documentos") for q in spec["metodologia"]]
    hits = 0
    for qid, question, expected in routing:
        r = route(question)
        hits += r["ruta"] == expected
        log.write(json.dumps({"tipo": "ruta", "id": qid, "esperada": expected, **r}, ensure_ascii=False) + "\n")
        if r["ruta"] != expected:
            print(f"  ruta {qid}: esperaba {expected}, dio {r['ruta']} ({r.get('motivo')})", flush=True)
    report.append(f"Enrutamiento: {hits}/{len(routing)} correctas")
    (out_dir / "resumen.md").write_text("\n".join("- " + line for line in report) + "\n", encoding="utf-8")
    print("\n" + "\n".join(report) + f"\n\nResultados: {out_dir.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
