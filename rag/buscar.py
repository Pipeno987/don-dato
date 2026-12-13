"""Búsqueda y respuesta del RAG.

  pregunta → embedding (bge-m3)  ┐
                                  ├→ fusión RRF (30+30) → reranker bge-reranker-v2-m3 → 5 fragmentos
  pregunta → texto completo (es) ┘                                     → LLM responde citando [n]

Los permisos se aplican antes de buscar: la conexión usa el rol `rag_lector` y fija
`app.grupos` con los grupos del usuario; la política RLS de Postgres filtra las filas
dentro de la misma consulta vectorial.

Uso:  uv run python -m rag.buscar "¿Qué se considera un hogar en el censo?"
      uv run python -m rag.buscar --grupos todos,atencion_clientes "¿Qué reclamos hay por despachos?"
"""

from __future__ import annotations

import argparse
import os
import re
import time
from dataclasses import dataclass, field

import httpx
import psycopg
from psycopg import sql

from rag import ROOT  # noqa: F401  (carga .env antes que transformers)
from rag.embeddings import embed, to_vector

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.6:35b")
RERANKER = "BAAI/bge-reranker-v2-m3"
CANDIDATES, TOP_K, RRF_K = 30, 5, 60
MIN_RERANK = 0.02  # por debajo, el fragmento no se usa como evidencia

ANSWER_PROMPT = """Eres un asistente que responde preguntas en español usando SOLO los fragmentos de documentos
que se entregan abajo, numerados [1], [2], etc.
- Cita la fuente de cada afirmación con su número entre corchetes, por ejemplo [2] o [1][3].
- Si los fragmentos no alcanzan para responder, dilo claramente ("No encontré esto en los documentos")
  en vez de completar con conocimiento propio.
- Algunos fragmentos tienen datos personales reemplazados por [NOMBRE], [RUT], etc.: no intentes deducirlos.
- Responde breve y directo (máximo 6 oraciones)."""


@dataclass
class Fragment:
    id: int
    key: str
    title: str
    page: int | None
    text: str
    kind: str
    score: float = 0.0

    @property
    def citation(self) -> str:
        return self.title + (f", p. {self.page}" if self.page else "")


@dataclass
class Answer:
    question: str
    text: str
    fragments: list[Fragment]
    cited: list[int] = field(default_factory=list)  # índices 1..n citados en el texto
    timings: dict = field(default_factory=dict)


def rag_conn(groups: list[str]) -> psycopg.Connection:
    conn = psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"), port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "ia_local"), user=os.environ["RAG_USER"],
        password=os.environ["RAG_PASSWORD"], autocommit=True)
    # Los grupos los fija la aplicación según el usuario autenticado, nunca el LLM.
    conn.execute(sql.SQL("SET app.grupos = {}").format(sql.Literal(",".join(groups))))
    conn.execute("SET hnsw.iterative_scan = relaxed_order")  # que el filtro RLS no deje la búsqueda corta
    return conn


_reranker = None


def reranker():
    global _reranker
    if _reranker is None:
        from sentence_transformers import CrossEncoder

        _reranker = CrossEncoder(RERANKER, device="cpu", max_length=512)
    return _reranker


def retrieve(question: str, groups: list[str], top_k: int = TOP_K, domain: str = "censo") -> tuple[list[Fragment], dict]:
    t0 = time.perf_counter()
    qvec = to_vector(embed([question])[0])
    t1 = time.perf_counter()
    select = ("SELECT f.id, d.clave, d.titulo, f.pagina, f.texto, d.tipo FROM rag.fragmentos f "
              "JOIN rag.documentos d ON d.id = f.documento_id ")
    with rag_conn(groups) as conn:
        dense = conn.execute(select + "WHERE f.dominio = %s ORDER BY f.embedding <=> %s::vector LIMIT %s",
                             (domain, qvec, CANDIDATES)).fetchall()
        lexical = conn.execute(
            select + "WHERE f.dominio = %s AND f.tsv @@ websearch_to_tsquery('spanish', %s) "
            "ORDER BY ts_rank_cd(f.tsv, websearch_to_tsquery('spanish', %s)) DESC LIMIT %s",
            (domain, question, question, CANDIDATES)).fetchall()
    t2 = time.perf_counter()
    fused: dict[int, list] = {}
    for ranking in (dense, lexical):
        for rank, row in enumerate(ranking):
            entry = fused.setdefault(row[0], [Fragment(*row), 0.0])
            entry[1] += 1 / (RRF_K + rank + 1)
    pool = [f for f, _ in sorted(fused.values(), key=lambda x: -x[1])][:20]
    if pool:
        scores = reranker().predict([(question, f"{f.citation}\n{f.text}") for f in pool], activation_fn=None)
        import math

        for f, s in zip(pool, scores):
            f.score = 1 / (1 + math.exp(-float(s)))
        pool.sort(key=lambda f: -f.score)
    t3 = time.perf_counter()
    chosen = [f for f in pool if f.score >= MIN_RERANK][:top_k]
    return chosen, {"embed_s": t1 - t0, "busqueda_s": t2 - t1, "rerank_s": t3 - t2}


def answer(question: str, groups: list[str], domain: str = "censo") -> Answer:
    fragments, timings = retrieve(question, groups, domain=domain)
    if not fragments:
        return Answer(question, "No encontré esto en los documentos a los que tienes acceso.", [], [], timings)
    context = "\n\n".join(f"[{i}] ({f.citation})\n{f.text}" for i, f in enumerate(fragments, 1))
    t0 = time.perf_counter()
    r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=600, json={
        "model": LLM_MODEL, "stream": False, "think": False, "keep_alive": "30m",
        "options": {"temperature": 0, "num_predict": 600},
        "messages": [{"role": "system", "content": ANSWER_PROMPT},
                     {"role": "user", "content": f"Fragmentos:\n\n{context}\n\nPregunta: {question}"}],
    })
    r.raise_for_status()
    text = r.json()["message"]["content"].strip()
    timings["llm_s"] = time.perf_counter() - t0
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 0 < int(n) <= len(fragments)})
    return Answer(question, text, fragments, cited, timings)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pregunta", nargs="+")
    ap.add_argument("--grupos", default="todos")
    ap.add_argument("--dominio", default="censo")
    args = ap.parse_args()
    a = answer(" ".join(args.pregunta), args.grupos.split(","), args.dominio)
    print(a.text, "\n")
    for i, f in enumerate(a.fragments, 1):
        mark = "*" if i in a.cited else " "
        print(f"{mark}[{i}] {f.citation}  (reranker {f.score:.2f})")
    print({k: round(v, 2) for k, v in a.timings.items()})


if __name__ == "__main__":
    main()
