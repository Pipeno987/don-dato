"""Decide si una pregunta va a text-to-SQL (números de los datos) o a RAG (documentos).

RAG no puede sumar 18 millones de filas: recupera unos pocos fragmentos. Una pregunta que pide
contar, sumar, promediar o comparar cifras de los datos debe ir a SQL (DECISIONES §1).
Uso:  uv run python -m rag.enrutar "¿Cuántas personas viven en Temuco?"
"""

from __future__ import annotations

import json
import os
import sys

import httpx

from rag import ROOT  # noqa: F401

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3.6:35b")

PROMPT = """Clasifica la pregunta de un usuario de un sistema que tiene dos fuentes:
- "sql": {data}. Va aquí todo lo
  que se responde CALCULANDO con los datos: cuántos, qué porcentaje, promedio, ranking, comparación de
  cifras entre {comparisons}.
- "documentos": {docs}.
Si la pregunta pide una definición o un procedimiento, es "documentos" aunque mencione un indicador.
Si pide una cifra calculable con los datos, es "sql" aunque use una palabra técnica.
Responde solo JSON: {{"ruta": "sql" | "documentos", "motivo": "<máximo 12 palabras>"}}"""
COMPARISONS = {"censo": "territorios o grupos"}


def prompt_for(domain) -> str:
    return PROMPT.format(data=domain.data_description, docs=domain.docs_description,
                         comparisons=COMPARISONS.get(domain.key, "temporadas, especies, clientes o grupos"))


def route(question: str, domain=None) -> dict:
    from dominios.config import load

    domain = domain or load("censo")
    r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=300, json={
        "model": LLM_MODEL, "stream": False, "think": False, "format": "json", "keep_alive": "30m",
        "options": {"temperature": 0, "num_predict": 80},
        "messages": [{"role": "system", "content": prompt_for(domain)}, {"role": "user", "content": question}],
    })
    r.raise_for_status()
    out = json.loads(r.json()["message"]["content"])
    if out.get("ruta") not in ("sql", "documentos"):
        out["ruta"] = "documentos"
    return out


if __name__ == "__main__":
    print(route(" ".join(sys.argv[1:]) or "¿Cuántas personas viven en Temuco?"))
