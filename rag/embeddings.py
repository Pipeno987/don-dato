"""Embeddings con bge-m3 vía Ollama (local)."""

from __future__ import annotations

import os

import httpx

from rag import ROOT  # noqa: F401  (carga .env)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")


def embed(texts: list[str]) -> list[list[float]]:
    r = httpx.post(f"{OLLAMA_URL}/api/embed", json={"model": EMBED_MODEL, "input": texts, "keep_alive": "30m"},
                   timeout=600)
    r.raise_for_status()
    return r.json()["embeddings"]


def to_vector(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"
