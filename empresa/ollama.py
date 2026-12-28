"""Prepara los modelos en Ollama desde un contenedor: lo usan la demo (demo/preparar.py) y escritorio/."""

from __future__ import annotations

import json
import sys
import time

import httpx


def say(text: str) -> None:
    print(text, flush=True)


def wait(c: httpx.Client, hint: str) -> None:
    for i in range(24):
        try:
            version = c.get("/api/version", timeout=5).raise_for_status().json()["version"]
            say(f"Ollama {version} responde")
            return
        except (httpx.HTTPError, ValueError, KeyError):
            if i == 5:
                say("Todavía no encuentro Ollama. Si lo instalaste en este equipo, ábrelo; espero hasta 2 minutos.")
            time.sleep(5)
    sys.exit(f"No encontré Ollama. Instálalo desde https://ollama.com/download y ábrelo{hint} Después repite el comando.")


def installed(c: httpx.Client) -> set[str]:
    return {m["name"].removesuffix(":latest") for m in c.get("/api/tags").raise_for_status().json()["models"]}


def pull(c: httpx.Client, model: str) -> None:
    say(f"{model}: descargando")
    shown = {}
    with c.stream("POST", "/api/pull", json={"model": model}, timeout=httpx.Timeout(30, read=600)) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            event = json.loads(line)
            if "error" in event:
                sys.exit(f"{model}: {event['error']}")
            total, done = event.get("total") or 0, event.get("completed") or 0
            if total > 50_000_000:  # solo las partes grandes, cada 10 %
                step = done * 10 // total
                if step > shown.get(event["digest"], 0):
                    shown[event["digest"]] = step
                    say(f"  {model}: {step * 10} % de {total / 1e9:.1f} GB")


def prepare(url: str, base: str, model: str, context: int, others: tuple[str, ...] = (), hint: str = ".") -> None:
    """Descarga `base` y `others` si faltan, y crea `model`: el mismo `base` con el contexto que necesita el asistente."""
    with httpx.Client(base_url=url, timeout=60) as c:
        wait(c, hint)
        for m in (base, *others):
            if m in installed(c):
                say(f"{m}: ya está")
            else:
                pull(c, m)
        # Se repite siempre: es instantáneo y así un cambio de modelo se aplica. No duplica los pesos.
        c.post("/api/create", timeout=300, json={"model": model, "from": base, "stream": False,
                                                 "parameters": {"num_ctx": context}}).raise_for_status()
        say(f"{model}: listo ({base} con contexto de {context} tokens)")
