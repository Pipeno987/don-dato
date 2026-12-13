"""Genera reclamos FICTICIOS con datos personales falsos y etiquetas exactas.

1. El LLM local (Ollama) escribe plantillas de reclamos con marcadores:
   {NOMBRE} cliente, {NOMBRE2} otra persona (ejecutivo, familiar), {RUT}, {TELEFONO},
   {EMAIL}, {DIRECCION} y {PEDIDO} (número de pedido: NO es dato personal, sirve de distractor).
2. Faker (es_CL) rellena los marcadores con valores falsos; los RUT llevan dígito verificador
   válido. Como el relleno lo hacemos nosotros, cada dato queda etiquetado con su posición exacta.

Nada sale del equipo: las plantillas las escribe el modelo local.
Uso:  uv run python -m eval.pii.generar_reclamos            (reutiliza plantillas.json si existe)
      uv run python -m eval.pii.generar_reclamos --nuevas   (pide plantillas nuevas al LLM)
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import unicodedata
from pathlib import Path

import httpx
from faker import Faker

from rag import ROOT
from rag.pii import rule_spans, rut_check_digit

HERE = ROOT / "eval" / "pii"
TEMPLATES = HERE / "plantillas.json"
OUTPUT = HERE / "reclamos.jsonl"
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "qwen3.6:35b")
PLACEHOLDER = re.compile(r"\{(NOMBRE2|NOMBRE|RUT|TELEFONO|EMAIL|DIRECCION|PEDIDO)\}")
TYPE_OF = {"NOMBRE": "NOMBRE", "NOMBRE2": "NOMBRE", "RUT": "RUT", "TELEFONO": "TELEFONO",
           "EMAIL": "EMAIL", "DIRECCION": "DIRECCION", "PEDIDO": None}

THEMES = [
    ("una empresa de internet y telefonía", "correo electrónico al servicio al cliente"),
    ("una tienda de retail con despacho a domicilio", "formulario web de reclamos"),
    ("una clínica dental", "transcripción de una llamada telefónica"),
    ("una inmobiliaria que arrienda departamentos", "mensaje de WhatsApp"),
    ("un servicio técnico de electrodomésticos", "carta formal escaneada"),
]

PROMPT = """Escribe 10 reclamos de clientes, en español de Chile, dirigidos a {empresa}. Formato: {canal}.
Son textos FICTICIOS para probar un sistema que oculta datos personales. En vez de datos reales usa
estos marcadores exactos, tal cual, con llaves:
{{NOMBRE}} nombre del cliente · {{NOMBRE2}} nombre de otra persona (ejecutivo, técnico, familiar) ·
{{RUT}} · {{TELEFONO}} · {{EMAIL}} · {{DIRECCION}} · {{PEDIDO}} número de pedido, boleta u orden.
Reglas:
- Cada reclamo usa {{NOMBRE}} y al menos tres marcadores más; varía cuáles y en qué orden.
- Nunca escribas un RUT, teléfono, correo, dirección o nombre de persona real o inventado: usa siempre el marcador.
- En la mitad de los reclamos incluye {{PEDIDO}}; en algunos, menciona a {{NOMBRE2}}.
- Puedes repetir un marcador (por ejemplo, el nombre en el saludo y en la firma).
- Entre 60 y 160 palabras cada uno, con tono variado (molesto, formal, desordenado, con faltas).
- Puedes nombrar lugares públicos, marcas, montos y fechas: esos no son datos personales.
Responde solo con JSON: {{"reclamos": ["texto 1", "texto 2", ...]}}"""


def ask_templates() -> list[str]:
    out = []
    for empresa, canal in [(e, c) for e, c in THEMES for c in (c, "mensaje breve escrito apurado")]:
        r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=900, json={
            "model": MODEL, "stream": False, "think": False, "format": "json",
            "options": {"temperature": 0.9, "num_predict": 6000},
            "messages": [{"role": "user", "content": PROMPT.format(empresa=empresa, canal=canal)}],
        })
        r.raise_for_status()
        items = json.loads(r.json()["message"]["content"])["reclamos"]
        ok = [t for t in items if valid_template(t)]
        print(f"  {empresa} ({canal}): {len(ok)}/{len(items)} plantillas válidas", flush=True)
        out += ok
    return out


def valid_template(t: str) -> bool:
    """Usa {NOMBRE} y 3+ marcadores, sin marcadores rotos ni datos personales escritos a mano."""
    rest = PLACEHOLDER.sub("", t)
    return ("{NOMBRE}" in t and len(set(PLACEHOLDER.findall(t))) >= 3
            and "{" not in rest and "}" not in rest and not rule_spans(rest) and "@" not in rest
            and not STREET.search(rest))


STREET = re.compile(r"\b(calle|avenida|av\.|pasaje|camino)\s+[\w ]{2,30}?\d{1,5}\b", re.I)


# ----------------------------------------------------------------------------- relleno
def fake_rut(rng: random.Random) -> str:
    # Sobre 50 millones: rango que no usan las personas naturales (un RUT al azar bajo eso puede ser de alguien).
    n = rng.randint(55_000_000, 76_999_999)
    dv = rut_check_digit(n)
    style = rng.choice(["puntos", "puntos", "guion", "pegado"])
    if style == "puntos":
        return f"{n:,}".replace(",", ".") + f"-{dv}"
    if style == "guion":
        return f"{n}-{dv}"
    return f"{n}{dv}"


def fake_phone(rng: random.Random) -> str:
    a, b = rng.randint(1000, 9999), rng.randint(1000, 9999)
    return rng.choice([f"+56 9 {a} {b}", f"9{a}{b}", f"+569{a}{b}", f"9 {a} {b}", f"+56 2 2{a % 1000:03d} {b}"])


def fake_order(rng: random.Random) -> str:
    return rng.choice([f"{rng.randint(10_000_000, 99_999_999)}", f"OC-{rng.randint(100000, 999999)}",
                       f"#{rng.randint(1000000, 9999999)}", f"B-{rng.randint(10000, 99999)}"])


def ascii_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]+", ".", s).strip(".")


def fill(template: str, fake: Faker, rng: random.Random) -> dict:
    nombre, nombre2 = fake.name(), fake.name()
    values = {
        "NOMBRE": nombre, "NOMBRE2": nombre2, "RUT": fake_rut(rng), "TELEFONO": fake_phone(rng),
        "EMAIL": f"{ascii_slug(nombre).split('.')[0]}.{ascii_slug(nombre).split('.')[-1]}{rng.randint(1, 99)}@"
                 f"{rng.choice(['correo.example', 'buzon.example', 'web.example', 'mail.example'])}",
        "DIRECCION": f"{fake.street_address()}, {fake.city()}", "PEDIDO": fake_order(rng),
    }
    text, spans, pos = [], [], 0
    for m in PLACEHOLDER.finditer(template):
        text.append(template[pos:m.start()])
        start = sum(map(len, text))
        value = values[m.group(1)]
        text.append(value)
        if TYPE_OF[m.group(1)]:
            spans.append({"start": start, "end": start + len(value), "type": TYPE_OF[m.group(1)], "text": value})
        else:
            spans.append({"start": start, "end": start + len(value), "type": "NO_PII", "text": value})
        pos = m.end()
    text.append(template[pos:])
    return {"texto": "".join(text), "pii": [s for s in spans if s["type"] != "NO_PII"],
            "distractores": [s for s in spans if s["type"] == "NO_PII"]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--nuevas", action="store_true")
    ap.add_argument("-n", type=int, default=50)
    args = ap.parse_args()
    if args.nuevas or not TEMPLATES.exists():
        print(f"Pidiendo plantillas a {MODEL}…")
        TEMPLATES.write_text(json.dumps(ask_templates(), ensure_ascii=False, indent=1), encoding="utf-8")
    templates = [t for t in json.loads(TEMPLATES.read_text(encoding="utf-8")) if valid_template(t)]
    rng = random.Random(2024)
    fake = Faker("es_CL")
    Faker.seed(2024)
    chosen = rng.sample(templates, min(args.n, len(templates)))
    with OUTPUT.open("w", encoding="utf-8") as f:
        for i, t in enumerate(chosen, 1):
            f.write(json.dumps({"id": f"r{i:02d}", **fill(t, fake, rng)}, ensure_ascii=False) + "\n")
    counts: dict[str, int] = {}
    for line in OUTPUT.read_text(encoding="utf-8").splitlines():
        for s in json.loads(line)["pii"]:
            counts[s["type"]] = counts.get(s["type"], 0) + 1
    print(f"{len(chosen)} reclamos → {OUTPUT.relative_to(ROOT)} · datos personales por tipo: {counts}")


if __name__ == "__main__":
    main()
