"""Compara detectores de datos personales sobre los reclamos ficticios etiquetados.

Para cada detector (solo reglas, reglas + cada modelo GLiNER, con dos umbrales):
  - recall estricto por tipo: el dato queda TAPADO ENTERO (todas sus letras y dígitos).
    Medio nombre visible cuenta como fuga: es lo que importa para la privacidad.
  - precisión: tramos enmascarados que tocan algún dato personal real.
  - distractores tapados: números de pedido enmascarados (no son datos personales).
  - tiempo medio por reclamo (CPU).

Uso:  uv run python -m eval.pii.evaluar
"""

from __future__ import annotations

import json
import time
from collections import defaultdict

from rag import ROOT
from rag.ingesta import public_names
from rag.pii import TYPES, Detector

DATA = ROOT / "eval" / "pii" / "reclamos.jsonl"
CONFIGS = [(None, 0.0), ("gliner2", 0.3), ("gliner2", 0.5), ("urchade", 0.3), ("urchade", 0.5), ("urchade", 0.7),
           ("nvidia", 0.3), ("nvidia", 0.5)]


def covered(span: dict, masked: list[bool], text: str) -> bool:
    return all(masked[i] for i in range(span["start"], span["end"]) if text[i].isalnum())


def evaluate(det: Detector, docs: list[dict]) -> dict:
    hit, total = defaultdict(int), defaultdict(int)
    tp_pred = n_pred = distract = 0
    leaks = []
    t0 = time.perf_counter()
    for d in docs:
        text = d["texto"]
        spans = det.detect(text)
        mask = [False] * len(text)
        for s in spans:
            for i in range(s.start, s.end):
                mask[i] = True
        for g in d["pii"]:
            total[g["type"]] += 1
            if covered(g, mask, text):
                hit[g["type"]] += 1
            else:
                leaks.append((d["id"], g["type"], g["text"]))
        for s in spans:
            n_pred += 1
            tp_pred += any(g["start"] < s.end and s.start < g["end"] for g in d["pii"])
        distract += sum(any(mask[i] for i in range(x["start"], x["end"])) for x in d["distractores"])
    elapsed = (time.perf_counter() - t0) / len(docs)
    return {
        "recall": {t: (hit[t], total[t]) for t in TYPES},
        "recall_total": (sum(hit.values()), sum(total.values())),
        "precision": (tp_pred, n_pred), "distractores": (distract, sum(len(d["distractores"]) for d in docs)),
        "seg_por_reclamo": elapsed, "fugas": leaks,
    }


def main() -> None:
    docs = [json.loads(line) for line in DATA.read_text(encoding="utf-8").splitlines()]
    rows, details = [], {}
    loaded: dict[str, Detector] = {}
    names = public_names()  # misma lista de nombres públicos que la ingesta
    for model, thr in CONFIGS:
        if model not in loaded:
            loaded[model] = Detector(model, public_names=names)
        det = loaded[model]
        det.threshold = thr
        name = "solo reglas" if model is None else f"reglas + {model} (umbral {thr})"
        r = evaluate(det, docs)
        r["minusculas"] = evaluate(det, [{**d, "texto": d["texto"].lower()} for d in docs])["recall_total"]
        details[name] = r
        h, n = r["recall_total"]
        cells = " | ".join(f"{a}/{b}" for a, b in r["recall"].values())
        p, q = r["precision"]
        rows.append(f"| {name} | **{h}/{n} ({100 * h / n:.0f}%)** | {cells} | {100 * p / max(q, 1):.0f}% | "
                    f"{r['distractores'][0]}/{r['distractores'][1]} | {r['minusculas'][0]}/{r['minusculas'][1]} | {r['seg_por_reclamo']:.2f} |")
        print(rows[-1], flush=True)
    header = ("| Detector | Recall estricto | " + " | ".join(TYPES) + " | Precisión | Distractores tapados | Recall en minúsculas | s/reclamo |\n"
              + "|---" * (7 + len(TYPES)) + "|")
    out = ROOT / "eval" / "resultados" / "pii"
    out.mkdir(parents=True, exist_ok=True)
    (out / "resumen.md").write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    (out / "fugas.json").write_text(json.dumps({k: v["fugas"] for k, v in details.items()}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    print("\n" + header + "\n" + "\n".join(rows))


if __name__ == "__main__":
    main()
