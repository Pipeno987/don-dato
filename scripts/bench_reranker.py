"""Tiempo del RAG antes del LLM (embedding, búsqueda y reranker), en caliente.

Para simular menos núcleos, limitar el proceso con taskset, por ejemplo 6 núcleos físicos del 3900X:
    taskset -c 0-5,12-17 uv run python scripts/bench_reranker.py
"""

import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import torch  # noqa: E402

from rag.buscar import retrieve  # noqa: E402

PREGUNTAS = [
    "¿Qué es un hogar?",
    "¿Cómo se define una vivienda colectiva?",
    "¿Qué reclamos hay sobre demoras en la entrega?",
    "¿Qué preguntas del censo miden la escolaridad?",
    "¿Cómo se registró a las personas en situación de calle?",
]

print(f"CPU visibles: {len(os.sched_getaffinity(0))} · hilos de torch: {torch.get_num_threads()}")
retrieve(PREGUNTAS[0], ["todos"])  # carga el reranker
res = {"embed_s": [], "busqueda_s": [], "rerank_s": []}
for _ in range(2):
    for q in PREGUNTAS:
        _, t = retrieve(q, ["todos"])
        for k in res:
            res[k].append(t[k])
print({k: round(statistics.median(v), 2) for k, v in res.items()}, "(mediana de 10)")
