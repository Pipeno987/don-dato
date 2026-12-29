"""Deja Open WebUI listo (idempotente: se puede correr las veces que haga falta).

Para cada dominio de DOMINIOS (en .env; por defecto «censo») lee dominios/<d>/dominio.yml, sección open_webui:
  1. Conexión al asistente con el encabezado de grupos (X-OpenWebUI-User-Groups: {{USER_GROUPS}}) y los modelos
     de todos los dominios.
  2. Crea los grupos del dominio.
  3. Crea los usuarios de prueba, con correo y clave de .env (<clave>_EMAIL y <clave>_PASSWORD), en sus grupos.
  4. Quita a los usuarios los botones de voz: la imagen slim no trae Whisper y el dictado responde con un error.
  5. Registra el modelo del dominio y se lo da solo a sus grupos (sin registro, solo lo ve el admin).

Uso:  uv run python services/open-webui/configurar.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from dominios.config import Domain, enabled  # noqa: E402

# OPENWEBUI_URL: cuando corre dentro de Docker (demo/)
URL = os.getenv("OPENWEBUI_URL") or f"http://localhost:{os.getenv('WEBUI_PORT', '3000')}"
CAPABILITIES = {"vision": False, "file_upload": False, "web_search": False, "image_generation": False,
                "code_interpreter": False, "citations": False, "usage": False, "builtin_tools": False}


def configure_connection(c: httpx.Client, domains: list[Domain]) -> None:
    """La URL y la clave vienen del compose; aquí se agregan el encabezado de grupos y los modelos."""
    cfg = c.get("/openai/config").raise_for_status().json()
    urls = cfg["OPENAI_API_BASE_URLS"]
    idx = urls.index("http://asistente:8000/v1")
    configs = cfg.get("OPENAI_API_CONFIGS") or {}
    conn = configs.get(str(idx), {})
    conn.update({"enable": True, "headers": {"X-OpenWebUI-User-Groups": "{{USER_GROUPS}}"},
                 "model_ids": [d.model_id for d in domains], "connection_type": "local"})
    configs[str(idx)] = conn
    c.post("/openai/config/update", json={"ENABLE_OPENAI_API": True, "OPENAI_API_BASE_URLS": urls,
                                          "OPENAI_API_KEYS": cfg["OPENAI_API_KEYS"],
                                          "OPENAI_API_CONFIGS": configs}).raise_for_status()
    print("conexión al asistente: encabezado de grupos activo; modelos:", ", ".join(d.model_id for d in domains))


def disable_voice(c: httpx.Client) -> None:
    perms = c.get("/api/v1/users/default/permissions").raise_for_status().json()
    perms["chat"] |= {"stt": False, "tts": False, "call": False}
    c.post("/api/v1/users/default/permissions", json=perms).raise_for_status()
    print("botones de voz: ocultos para los usuarios")


def configure_domain(c: httpx.Client, d: Domain, existing: dict, users: dict) -> None:
    ow = d.open_webui
    for name, desc in ow.get("grupos", {}).items():
        if name not in existing:
            existing[name] = c.post("/api/v1/groups/create",
                                    json={"name": name, "description": desc}).raise_for_status().json()
            print(f"grupo creado: {name}")

    for u in ow.get("usuarios_prueba", []):
        email, password = os.environ[f"{u['clave']}_EMAIL"], os.environ[f"{u['clave']}_PASSWORD"]
        if email not in users:
            users[email] = c.post("/api/v1/auths/add", json={"name": u["nombre"], "email": email,
                                                             "password": password, "role": "user"}
                                  ).raise_for_status().json()
            print(f"usuario creado: {email}")
        for g in u["grupos"]:
            c.post(f"/api/v1/groups/id/{existing[g]['id']}/users/add",
                   json={"user_ids": [users[email]["id"]]}).raise_for_status()

    form = {"id": d.model_id, "base_model_id": None, "name": d.model_name,
            "meta": {"description": " ".join(ow.get("descripcion", d.description).split()),
                     "capabilities": CAPABILITIES,
                     "suggestion_prompts": [{"content": s} for s in d.suggestions]},
            "params": {},
            "access_grants": [{"principal_type": "group", "principal_id": existing[g]["id"], "permission": "read"}
                              for g in ow.get("grupos", {})]}
    r = c.get("/api/v1/models/model", params={"id": d.model_id})
    if r.status_code == 200 and r.json():
        c.post("/api/v1/models/model/update", params={"id": d.model_id}, json=form).raise_for_status()
        c.post("/api/v1/models/model/access/update", params={"id": d.model_id},
               json={"id": d.model_id, "access_grants": form["access_grants"]}).raise_for_status()
    else:
        c.post("/api/v1/models/create", json=form).raise_for_status()
    print(f"modelo {d.model_id} visible para:", ", ".join(ow.get("grupos", {})))


def main() -> int:
    domains = enabled()
    c = httpx.Client(base_url=URL, timeout=60)
    r = c.post("/api/v1/auths/signin", json={"email": os.environ["WEBUI_ADMIN_EMAIL"],
                                             "password": os.environ["WEBUI_ADMIN_PASSWORD"]})
    r.raise_for_status()
    c.headers["Authorization"] = f"Bearer {r.json()['token']}"

    configure_connection(c, domains)
    disable_voice(c)
    existing = {g["name"]: g for g in c.get("/api/v1/groups/").raise_for_status().json()}
    users = {u["email"]: u for u in c.get("/api/v1/users/all").raise_for_status().json().get("users", [])}
    for d in domains:
        configure_domain(c, d, existing, users)
    return 0


if __name__ == "__main__":
    sys.exit(main())
