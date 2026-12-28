"""Prepara la demo desde dentro de Docker (lo corren los servicios «datos» y «usuarios» de demo/ajustes.yml).

datos:     espera a Ollama, baja los modelos, prepara los datos de la demo, los carga e indexa los documentos.
           Frutícola: los genera. Censo 2024: los descarga del INE.
usuarios:  crea las áreas y los usuarios de prueba en Open WebUI y muestra cómo entrar.

Se puede repetir: lo que ya está hecho se salta.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

DOMAIN = os.environ["DOMINIOS"]
CONTEXT = 16384  # el prompt del asistente llega a ~9.000 tokens; Ollama usa 4.096 por omisión en equipos chicos


def say(text: str) -> None:
    print(text, flush=True)


def run(*args: str, **env: str) -> None:
    subprocess.run([sys.executable, *args], check=True, env={**os.environ, **env})


# ------------------------------------------------------------------------------------------------- Ollama
def wait_for_ollama(c: httpx.Client) -> None:
    for i in range(24):
        try:
            version = c.get("/api/version", timeout=5).raise_for_status().json()["version"]
            say(f"Ollama {version} responde")
            return
        except (httpx.HTTPError, ValueError, KeyError):
            if i == 5:
                say("Todavía no encuentro Ollama. Si lo instalaste en este equipo, ábrelo; espero hasta 2 minutos.")
            time.sleep(5)
    sys.exit("No encontré Ollama. Instálalo desde https://ollama.com/download y ábrelo, o usa el que viene en "
             "Docker agregando «--profile ollama». En Linux, revisa demo/README.md. Después repite el comando.")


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


def prepare_ollama() -> None:
    base, model, embed = os.environ["MODELO_BASE"], os.environ["LLM_MODEL"], os.environ["EMBED_MODEL"]
    with httpx.Client(base_url=os.environ["OLLAMA_URL"], timeout=60) as c:
        wait_for_ollama(c)
        for m in (base, embed):
            if m in installed(c):
                say(f"{m}: ya está")
            else:
                pull(c, m)
        # Se repite siempre: es instantáneo y así un cambio de MODELO_BASE se aplica. No duplica los pesos.
        r = c.post("/api/create", timeout=300, json={"model": model, "from": base, "stream": False,
                                                     "parameters": {"num_ctx": CONTEXT}})
        r.raise_for_status()
        say(f"{model}: listo ({base} con contexto de {CONTEXT} tokens)")


# --------------------------------------------------------------------------------- modelos de apoyo y datos
def prepare_helpers() -> None:
    # de mdeberta GLiNER solo usa la configuración y el tokenizador
    code = ("import sys; from huggingface_hub import snapshot_download as d; "
            "d(sys.argv[1], allow_patterns=['*.json', 'spm.model'] if 'mdeberta' in sys.argv[1] else None)")
    for repo in ("BAAI/bge-reranker-v2-m3", "urchade/gliner_multi_pii-v1", "microsoft/mdeberta-v3-base"):
        try:
            subprocess.run([sys.executable, "-c", code, repo], check=True, capture_output=True,
                           env={**os.environ, "HF_HUB_OFFLINE": "1"})
            say(f"{repo}: ya está")
        except subprocess.CalledProcessError:
            say(f"{repo}: descargando")
            run("-c", code, repo, HF_HUB_OFFLINE="0", HF_HUB_DISABLE_PROGRESS_BARS="1")
    # el asistente los lee con otro usuario
    subprocess.run(["chmod", "-R", "a+rX", os.environ["HF_HOME"]], check=True)


def query(sql: str, *params):
    """Primera columna de la primera fila, si la consulta devuelve algo."""
    import psycopg

    with psycopg.connect(host=os.environ["POSTGRES_HOST"], dbname=os.environ["POSTGRES_DB"],
                         user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"]) as conn:
        cur = conn.execute(sql, params)
        return cur.fetchone()[0] if cur.description else None


# Se anota en la base al terminar todo: si algo se cortó a medio camino, al repetir se vuelve a cargar.
READY = "demo lista"


def prepare_fruticola() -> None:
    say("== 3 de 3 · Datos ficticios y documentos (unos minutos)")
    run("-m", f"dominios.{DOMAIN}.generar_datos")
    run("-m", "ingest.planillas", DOMAIN)


def prepare_censo() -> None:
    say("== 3 de 3 · Censo 2024: 18,5 millones de personas y documentos del INE (varios minutos)")
    run("-m", "ingest.censo.descargar")
    if query("SELECT coalesce(has_table_privilege(%s, to_regclass('censo.personas'), 'SELECT'), false)",
             os.environ["LECTOR_USER"]):   # el permiso se da con todo cargado: no hay que repetirlo, solo revisar
        run("-m", "ingest.censo.validar")
    else:
        run("-m", "ingest.censo.cargar")    # carga y compara con las cifras oficiales


def prepare_data() -> None:
    say("== 1 de 3 · Modelos de lenguaje (unos 8 GB la primera vez)")
    prepare_ollama()
    say("== 2 de 3 · Modelos de apoyo (unos 3,5 GB la primera vez)")
    prepare_helpers()
    if query("SELECT obj_description(to_regnamespace('rag'))") == READY:
        say("== 3 de 3 · Los datos ya están cargados")
    else:
        {"fruticola": prepare_fruticola, "censo": prepare_censo}[DOMAIN]()
        say("Indexando los documentos, con los datos personales enmascarados")
        run("-W", "ignore", "-m", "rag.ingesta", DOMAIN, HF_HUB_OFFLINE="1")
        query(f"COMMENT ON SCHEMA rag IS '{READY}'")
    for item in Path(os.environ["DATA_RAW_DIR"]).iterdir():   # ya están en la base: libera ~480 MB
        shutil.rmtree(item) if item.is_dir() else item.unlink()
    say("Datos listos. Falta que arranque el chat: 1 o 2 minutos.")


# --------------------------------------------------------------------------------------------- Open WebUI
def prepare_users() -> None:
    run("services/open-webui/configurar.py")
    say("\nDon Dato está listo: http://localhost:" + os.environ["WEBUI_PORT"])
    say("Entra con:")
    from dominios.config import load

    for user in load(DOMAIN).open_webui["usuarios_prueba"]:
        key = user["clave"]
        say(f"  {os.environ[key + '_EMAIL']:36} clave: {os.environ[key + '_PASSWORD']}")


if __name__ == "__main__":
    {"datos": prepare_data, "usuarios": prepare_users}[sys.argv[1]]()
