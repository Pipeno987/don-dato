"""Instalación en Windows y Mac: lo que instalar.sh hace en Linux, desde un contenedor. Lo llaman empresa.cmd y
escritorio/empresa.sh, en este orden: preparar (sin red) → datos → cuentas → listo."""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time

from dotenv import dotenv_values, load_dotenv

from empresa import CompanyError, ROOT, command, domain_dir, protect

ENV = ROOT / ".env"
SMALL, LARGE = "qwen3.5:9b", "qwen3.6:35b"
# El grande ocupa ~23 GB, y aquí la memoria se comparte con el sistema, Docker y lo que la persona tenga abierto.
RAM_MIN, RAM_LARGE = 15, 47


def context(base: str) -> int:
    return 32768 if "35b" in base else 16384   # lo mismo que fija instalar.sh


def set_value(text: str, key: str, value: str) -> str:
    line = f"{key}={value}"
    new, n = re.subn(rf"^{key}=.*$", lambda _: line, text, flags=re.M)
    return new if n else text.rstrip("\n") + f"\n{line}\n"


def quoted(text: str) -> str:
    """Entre comillas simples nada se interpreta (ni «$» ni «#»), ni en Docker Compose ni en Python."""
    return "'" + " ".join(text.split()).replace("'", "’") + "'"


def prepare(company: str) -> None:
    """Crea .env con claves al azar, o revisa que el que hay sea de esta empresa."""
    from dominios.config import load

    if (domain_dir(company) / "documentos.jsonl").exists():
        raise CompanyError("En Windows y Mac todavía no se pueden cargar documentos: solo planillas")
    before = dotenv_values(ENV) if ENV.exists() else {}
    if before and before.get("INSTALACION") != "escritorio":
        raise CompanyError("Aquí ya hay un archivo .env de otra instalación. Descarga el proyecto en una carpeta nueva.")
    if before and before.get("DOMINIOS") != company:
        raise CompanyError(f"Aquí ya está instalada «{before.get('DOMINIOS')}», y cada equipo atiende una sola empresa.")

    if before:
        text = ENV.read_text(encoding="utf-8")
        print("\n.env ya existe: conserva sus claves y su modelo")
    else:
        ram = os.getenv("EMPRESA_RAM_GB", "")
        if ram.isdigit() and int(ram) < RAM_MIN:
            raise CompanyError(f"Este equipo tiene {ram} GB de RAM y se necesitan al menos 16")
        base = LARGE if ram.isdigit() and int(ram) >= RAM_LARGE else SMALL
        text = re.sub(r"^([A-Z_]+(?:PASSWORD|_KEY|_SECRET))=cambiar\S*$",
                      lambda m: f"{m[1]}={secrets.token_urlsafe(24)}",
                      (ROOT / ".env.example").read_text(encoding="utf-8"), flags=re.M)
        for key, value in {"INSTALACION": "escritorio", "MODELO_BASE": base, "LLM_MODEL": "don-dato-empresa",
                           "HF_HOME": "modelos", "RESPALDO_DIR": "./data/respaldos", "DATA_RAW_DIR": "./data/raw"}.items():
            text = set_value(text, key, value)
        print(f"\n.env creado con claves al azar. Modelo de lenguaje: {base}" + (f" ({ram} GB de RAM)" if ram else ""))
    domain = load(company)
    port = os.getenv("EMPRESA_PUERTO") or before.get("WEBUI_PORT") or "3000"
    if not port.isdigit():
        raise CompanyError("WEBUI_PORT debe ser un número")
    origins = [f"http://localhost:{port}"] + [o for o in (before.get("WEBUI_ORIGENES") or "").split(";")
                                              if o and not o.startswith("http://localhost:")]
    for key, value in {"DOMINIOS": company, "DOMINIO_VARIANTE": "", "WEBUI_NOMBRE": quoted(f"IA local · {domain.name}"),
                       "WEBUI_MODELO": domain.model_id, "WEBUI_PORT": port,
                       "WEBUI_ORIGENES": quoted(";".join(origins))}.items():
        text = set_value(text, key, value)
    ENV.touch(mode=0o600)
    protect(ENV, 0o600)
    ENV.write_text(text, encoding="utf-8")
    backups = ROOT / "data" / "respaldos"
    backups.mkdir(parents=True, exist_ok=True)
    protect(backups, 0o700)


def wait_for_database() -> None:
    import psycopg

    from ingest.censo.cargar import pg_connect

    for _ in range(60):   # la primera vez la base se reinicia sola después de crearse
        try:
            pg_connect().close()
            return
        except psycopg.OperationalError as e:
            if "password" in str(e):
                raise CompanyError("La base no acepta la clave de .env: se creó con otro. Recupera el .env original.") from e
            time.sleep(2)
    raise CompanyError("La base de datos no responde")


def prepare_model() -> None:
    from empresa import ollama

    load_dotenv(ENV)
    base = os.environ["MODELO_BASE"]
    ollama.prepare(os.environ["OLLAMA_URL"], base, os.environ["LLM_MODEL"], context(base))


def document_schema() -> None:
    """El esquema de documentos va vacío, pero lo esperan el asistente y los respaldos."""
    from rag.esquema import main

    main()


def configure_chat() -> None:
    subprocess.run([sys.executable, str(ROOT / "services/open-webui/configurar.py")], check=True)


def ready(company: str) -> None:
    env = dotenv_values(ENV)
    print(f"\nListo. Chat: http://localhost:{env['WEBUI_PORT']}")
    print(f"Administrador: {env['WEBUI_ADMIN_EMAIL']} (su clave es WEBUI_ADMIN_PASSWORD, en el archivo .env)")
    print(f"Comprueba las respuestas con las preguntas de tu ficha:  {command('probar', company)}")
