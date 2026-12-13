"""Genera los documentos FICTICIOS de Frutícola Las Vertientes para el RAG, con el LLM local.

Cada documento se apoya en datos de la base `fruticola` (embarques, lotes, clientes), para que texto y cifras
calcen. Los datos personales los escribe el LLM como marcadores ({NOMBRE}, {RUT}, {TELEFONO}, {EMAIL},
{DIRECCION}) y los rellena este script con valores falsos, así cada uno queda etiquetado con su posición exacta
(sirve para auditar que el enmascarado no deje pasar ninguno).

Salida: dominios/fruticola/documentos.jsonl (versionado: son textos inventados).
Nada sale del equipo: escribe el modelo local de Ollama.
Uso:  uv run python -m dominios.fruticola.generar_documentos      (~30 min con el 35B)
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sys
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import httpx
from faker import Faker

from ingest.censo.cargar import ROOT, pg_connect
from rag.pii import rule_spans

OUT = ROOT / "dominios" / "fruticola" / "documentos.jsonl"
# Respuestas ya validadas del LLM, por prompt: si se corta, la siguiente corrida retoma donde iba.
CACHE = ROOT / "data" / "fruticola" / "cache_documentos.jsonl"
SKIPPED: list[str] = []
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "qwen3.6:35b")
PLACEHOLDER = re.compile(r"\{(NOMBRE2|NOMBRE|RUT|TELEFONO|EMAIL|DIRECCION)\}")
TYPE_OF = {"NOMBRE": "NOMBRE", "NOMBRE2": "NOMBRE", "RUT": "RUT", "TELEFONO": "TELEFONO", "EMAIL": "EMAIL",
           "DIRECCION": "DIRECCION"}
SPECIES_NAME = {"cereza": "cereza", "arandano": "arándano", "manzana": "manzana", "kiwi": "kiwi"}
COMMON = """Es un texto FICTICIO para probar un sistema interno. La empresa es Frutícola Las Vertientes, productora y
exportadora de San Clemente (Maule, Chile). Escribe en español de Chile.
Para datos personales usa SIEMPRE estos marcadores exactos, con llaves, y nunca un dato inventado:
{NOMBRE} una persona · {NOMBRE2} otra persona · {RUT} · {TELEFONO} · {EMAIL} · {DIRECCION} (domicilio).
Puedes nombrar empresas, ciudades, puertos, naves, contenedores, lotes, fechas y montos: no son datos personales.
Responde solo JSON: {"titulo": "...", "texto": "..."}. El texto puede tener saltos de línea (\\n)."""

# Hechos de los manuales (inventados, plausibles): las preguntas de evaluación se contestan con ellos.
MANUAL_FACTS = {
    "manual_cosecha": ("Manual de cosecha", [
        ("Cereza", "No se cosecha cereza con la fruta mojada. Después de una lluvia se espera a que la fruta esté seca y "
                   "al menos 2 horas sin lluvia; con más de 5 mm de lluvia en el día, el jefe de campo suspende la "
                   "cosecha. Se toma la fruta por el pedicelo, sin tirar del fruto, y siempre con pedicelo. Los baldes "
                   "(6 kg) se dejan a la sombra y se entregan en el centro de acopio dentro de 30 minutos."),
        ("Arándano", "Se cosecha en bandejas de hasta 2 kg, sin apilar más de 5 bandejas. Con temperaturas sobre 28 °C "
                     "la cosecha de cereza y arándano se hace entre las 6:00 y las 13:00. La fruta con restos de flor, "
                     "verde o rojiza no se cosecha."),
        ("Manzana y kiwi", "Los bins de manzana (unos 400 kg) se llenan hasta 5 cm bajo el borde y nunca se sobrellenan. "
                           "El kiwi se cosecha con un mínimo de 6,2 °Brix (lo mide calidad antes de abrir un cuartel) "
                           "y nunca con rocío. Las tijeras se desinfectan al cambiar de cuartel."),
        ("Inocuidad y pago a trato", "Lavado de manos al entrar y después del baño; baños a menos de 400 m de la "
                                     "faena; prohibido comer, fumar o usar joyas en la hilera. El trato se registra con "
                                     "tarja electrónica al entregar cada balde, bandeja o bin, y el trabajador recibe "
                                     "un comprobante diario. Cualquier reclamo por el conteo se hace al jefe de "
                                     "cuadrilla el mismo día."),
    ]),
    "manual_packing": ("Manual de packing", [
        ("Recepción y prefrío", "Cada entrega de un cuartel en un día es un lote. La cereza debe quedar con la pulpa "
                                "entre 0 y 1 °C antes de 6 horas desde la cosecha (hidroenfriado); el arándano a 1 °C "
                                "en túnel de aire forzado antes de 4 horas. La manzana y el kiwi van a cámara a 0 °C."),
        ("Calibres de cereza", "Por diámetro: L de 22 a 24 mm, XL de 24 a 26 mm, J de 26 a 28 mm, 2J de 28 a 30 mm, "
                               "3J de 30 a 32 mm y 4J sobre 32 mm. Bajo 22 mm la fruta va a comercial."),
        ("Categorías", "Exportación: hasta 5% de defectos y no más de 2% de partidura en cereza. Comercial: fruta sana "
                       "fuera de calibre o con defectos leves, para el mercado nacional. Desecho: pudrición, heridas "
                       "abiertas o fruta deshidratada."),
        ("Control de calidad", "Muestra de 100 frutos por lote. Firmeza con Firmtech en cereza y arándano (g/mm) y con "
                               "penetrómetro en manzana y kiwi (libras); sólidos solubles con refractómetro. Si la "
                               "partidura supera 8% el lote se reinspecciona antes de embalar."),
        ("Palletizado y despacho", "20 pallets por contenedor de 40 pies. Cada contenedor lleva un termógrafo y "
                                   "el registro de temperatura se envía al cliente. La cadena de frío no puede "
                                   "superar 2 °C entre el packing y el puerto."),
    ]),
    "protocolo_china": ("Protocolo interno de exportación a China", [
        ("Temperaturas de viaje", "Cereza entre -0,5 y 0 °C con atmósfera controlada (10% de CO2 y 5% de O2); arándano "
                                  "a 0,5 °C; kiwi a 0 °C; manzana a 0 °C."),
        ("Año nuevo chino", "La cereza debe llegar antes del año nuevo chino: el último zarpe marítimo recomendado es "
                            "25 días antes de esa fecha. Lo que llega después se vende con precios bastante más bajos."),
        ("Trazabilidad y etiquetas", "Cada caja lleva etiqueta en chino con el código del huerto, el código del packing "
                                     "y el lote. La lista de huertos y packing habilitados se actualiza antes de cada "
                                     "temporada."),
        ("Inspección y reclamos", "Inspección fitosanitaria del SAG antes del despacho. Un reclamo del importador solo "
                                  "se acepta con fotos, informe de inspección en destino y registro del termógrafo, "
                                  "dentro de 48 horas desde la apertura del contenedor. La comisión de venta en "
                                  "consignación es 8%."),
    ]),
}


def ascii_slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]+", ".", s).strip(".")


def rut_dv(n: int) -> str:
    total, factor = 0, 2
    for d in reversed(str(n)):
        total += int(d) * factor
        factor = 2 if factor == 7 else factor + 1
    r = 11 - total % 11
    return "0" if r == 11 else "K" if r == 10 else str(r)


def llm(prompt: str, temperature: float = 0.7, num_predict: int = 1800) -> dict:
    r = httpx.post(f"{OLLAMA_URL}/api/chat", timeout=900, json={
        "model": MODEL, "stream": False, "think": False, "format": "json", "keep_alive": "30m",
        "options": {"temperature": temperature, "num_predict": num_predict},
        "messages": [{"role": "user", "content": prompt}],
    })
    r.raise_for_status()
    return json.loads(r.json()["message"]["content"])


def problems(text: str, required: tuple[str, ...]) -> list[str]:
    rest = PLACEHOLDER.sub("", text)
    out = [f"falta {{{p}}}" for p in required if "{" + p + "}" not in text]
    if "{" in rest or "}" in rest:
        out.append("marcador desconocido")
    if "@" in rest:
        out.append("arroba suelta")
    if len(text) <= 200:
        out.append("muy corto")
    return out


def to_placeholders(text: str) -> str:
    """RUT, correos o teléfonos que el LLM escribió a mano pasan a ser marcadores (y quedan registrados al llenar)."""
    for sp in sorted(rule_spans(PLACEHOLDER.sub(lambda m: "\0" * len(m.group(0)), text)),
                     key=lambda x: x.start, reverse=True):
        text = text[:sp.start] + "{" + sp.type + "}" + text[sp.end:]
    return text


def _cache() -> dict:
    if not CACHE.exists():
        return {}
    return {r["k"]: r["out"] for r in map(json.loads, CACHE.read_text(encoding="utf-8").splitlines())}


CACHED = _cache()


def ask(prompt: str, required: tuple[str, ...] = ("NOMBRE",), **kw) -> dict | None:
    key = hashlib.sha256(json.dumps([prompt, required, kw], ensure_ascii=False).encode()).hexdigest()[:20]
    if key in CACHED:
        return CACHED[key]
    why: list[str] = []
    for attempt in range(5):
        try:
            out = llm(prompt, **{"temperature": 0.7 if attempt < 3 else 0.4, **kw})
        except (json.JSONDecodeError, httpx.HTTPError) as e:
            why = [type(e).__name__]
            continue
        if not isinstance(out.get("texto"), str) or not isinstance(out.get("titulo"), str):
            why = ["sin texto o título"]
            continue
        out["texto"] = to_placeholders(re.sub(r"\{\{(\w+)\}\}", r"{\1}", out["texto"]))
        why = problems(out["texto"], required)
        if not why:
            CACHED[key] = out
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            with CACHE.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"k": key, "out": out}, ensure_ascii=False) + "\n")
            return out
    print(f"  (omitido tras 5 intentos: {', '.join(why)})", flush=True)
    SKIPPED.append(prompt[len(COMMON):len(COMMON) + 80].strip())
    return None


class Filler:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)
        self.fake = Faker("es_CL")
        self.fake.seed_instance(seed)

    def values(self, fixed: dict | None = None) -> dict:
        r = self.rng
        n1, n2 = self.fake.name(), self.fake.name()
        n = r.randint(56_000_000, 74_000_000)  # sobre 50 millones: no son RUT de personas naturales
        v = {"NOMBRE": n1, "NOMBRE2": n2, "RUT": f"{n:,}".replace(",", ".") + f"-{rut_dv(n)}",
             "TELEFONO": r.choice([f"+56 9 {r.randint(1000, 9999)} {r.randint(1000, 9999)}",
                                   f"9{r.randint(10000000, 99999999)}"]),
             "EMAIL": f"{ascii_slug(n1).split('.')[0]}.{ascii_slug(n1).split('.')[-1]}@"
                      f"{r.choice(['correo.example', 'buzon.example', 'lasvertientes.example', 'mail.example'])}",
             "DIRECCION": f"{self.fake.street_address()}, {r.choice(['San Clemente', 'Talca', 'Molina', 'Maule'])}"}
        v.update(fixed or {})
        return v

    def fill(self, template: str, fixed: dict | None = None) -> tuple[str, list[dict]]:
        values = self.values(fixed)
        out, spans, pos = [], [], 0
        for m in PLACEHOLDER.finditer(template):
            out.append(template[pos:m.start()])
            start = sum(map(len, out))
            val = values[m.group(1)]
            out.append(val)
            spans.append({"start": start, "end": start + len(val), "type": TYPE_OF[m.group(1)], "text": val})
            pos = m.end()
        out.append(template[pos:])
        return "".join(out), spans


def complaints(conn, rng: random.Random) -> list[dict]:
    """Embarques con problemas que calzan con los datos: lluvia de dic-2025, llegada tras el año nuevo chino…"""
    rows = conn.execute("""
        SELECT e.embarque, e.temporada, e.especie, e.contenedor, e.via, e.puerto_destino, e.pais_destino,
               e.fecha_zarpe, e.fecha_arribo, c.nombre, c.mercado,
               string_agg(DISTINCT v.variedad, ', ') variedades, sum(v.cajas) cajas, sum(v.monto_usd) venta
        FROM fruticola.embarques e JOIN fruticola.clientes c USING (cliente)
        JOIN fruticola.ventas v USING (embarque)
        GROUP BY e.embarque, c.nombre, c.mercado""").fetchall()
    lny = {"2023-24": date(2024, 2, 10), "2024-25": date(2025, 1, 29), "2025-26": date(2026, 2, 17)}
    picks = []
    for r in rows:
        emb, temp, sp, cont, via, port, country, zarpe, arribo, client, market, vars_, boxes, sale = r
        if sp == "cereza" and temp == "2025-26" and date(2025, 12, 11) <= zarpe <= date(2025, 12, 26):
            problem, weight = "partidura y pudrición por la lluvia de mediados de diciembre en la cosecha", 6
        elif sp == "cereza" and market == "China" and arribo > lny[temp]:
            problem, weight = "fruta blanda y pedicelos deshidratados, y llegada después del año nuevo chino", 4
        elif sp == "arandano":
            problem, weight = "fruta blanda y presencia de pudrición gris (Botrytis) en algunas cajas", 1
        elif sp == "manzana":
            problem, weight = "golpes de cosecha (machucones) y algo de bitter pit", 1
        elif sp == "kiwi":
            problem, weight = "ablandamiento prematuro y diferencias de firmeza entre cajas", 1
        else:
            problem, weight = "quiebre de la cadena de frío según el termógrafo (temperatura sobre 3 °C dos días)", 0.6
        picks.append((weight, r, problem))
    chosen = []
    for _, r, problem in sorted(picks, key=lambda p: -p[0] * rng.uniform(0.3, 1.0))[:60]:
        chosen.append((r, problem))
    return chosen


def main() -> int:
    rng = random.Random(7)
    filler = Filler(11)
    docs: list[dict] = []
    t0 = time.time()

    def add(doc_id, kind, title, groups, when, template, fixed=None):
        if template is None:
            return
        text, spans = filler.fill(template, fixed)
        docs.append({"id": doc_id, "tipo": kind, "titulo": title, "grupos": groups,
                     "fecha": when.isoformat() if when else None, "texto": text, "pii": spans})
        print(f"  [{len(docs):3d}] {kind:10s} {title[:70]}  ({time.time() - t0:.0f} s)", flush=True)

    with pg_connect() as conn:
        # 1. Reclamos de importadores
        for i, (r, problem) in enumerate(complaints(conn, rng), 1):
            emb, temp, sp, cont, via, port, country, zarpe, arribo, client, market, vars_, boxes, sale = r
            pct = rng.choice([4, 6, 8, 11, 15, 18, 22]) if "lluvia" in problem else rng.choice([3, 5, 7, 9, 12])
            claim = round(float(sale) * pct / 100 * rng.uniform(0.6, 1.0), -1)
            facts = (f"Cliente: {client} ({country}). Embarque {emb}, {'guía aérea' if via == 'aerea' else 'contenedor'} "
                     f"{cont}, {SPECIES_NAME[sp]} variedades {vars_}, {boxes} cajas, zarpe {zarpe:%d-%m-%Y}, arribo a "
                     f"{port} el {arribo:%d-%m-%Y}. Problema detectado al abrir: {problem}. Afecta cerca del {pct}% de "
                     f"las cajas. El cliente pide un descuento de USD {claim:,.0f}.".replace(",", "."))
            prompt = (COMMON + f"\n\nEscribe el correo de reclamo que el encargado de calidad del importador ({{NOMBRE}}) "
                      f"envía a la jefa comercial de la frutícola ({{NOMBRE2}}), traducido al español. Datos:\n{facts}\n"
                      "Incluye su firma con {EMAIL} y {TELEFONO}. Menciona qué pide y qué evidencia adjunta. "
                      "Entre 120 y 220 palabras; tono profesional pero molesto.")
            out = ask(prompt, ("NOMBRE", "EMAIL"))
            if out:
                add(f"reclamo-{i:02d}", "reclamo", out["titulo"], ["comercial", "calidad"], arribo + timedelta(days=2),
                    out["texto"])

        # 2. Informes de control de calidad: los lotes con más defectos de cada especie y temporada
        lots = conn.execute("""
            SELECT * FROM (
              SELECT q.*, r.cuartel, r.kilos_brutos, c.especie, c.variedad, r.temporada,
                     row_number() OVER (PARTITION BY c.especie, r.temporada ORDER BY q.pct_defectos_total DESC) n
              FROM fruticola.controles_calidad q JOIN fruticola.recepciones r USING (lote)
              JOIN fruticola.cuarteles c USING (cuartel)) x
            WHERE n <= 3 ORDER BY temporada, especie, n""").fetchall()
        for i, q in enumerate(lots[:30], 1):
            (lote, fecha, firm, unit, brix, soft, crack, rot, total, block, kilos, sp, var, temp, _) = q
            facts = (f"Lote {lote}, recepción {fecha:%d-%m-%Y}, cuartel {block}, {SPECIES_NAME[sp]} {var}, temporada "
                     f"{temp}, {kilos} kg. Firmeza {firm} {unit}; sólidos solubles {brix} °Brix; blandos {soft}%; "
                     f"partidura {crack}%; pudrición {rot}%; defectos totales {total}%.")
            prompt = (COMMON + f"\n\nEscribe el informe de control de calidad de recepción de este lote, firmado por la "
                      f"inspectora de calidad {{NOMBRE}}. Datos:\n{facts}\nIncluye una conclusión (si el lote se "
                      "embala para exportación, se reinspecciona o se deriva a comercial) y una recomendación para el "
                      "cuartel. Entre 120 y 200 palabras, estilo informe técnico.")
            out = ask(prompt, ("NOMBRE",))
            if out:
                add(f"calidad-{i:02d}", "calidad", out["titulo"], ["calidad"], fecha, out["texto"])

        # 3. Manuales y protocolo (sin datos personales salvo contactos)
        for key, (title, sections) in MANUAL_FACTS.items():
            parts = []
            for j, (section, facts) in enumerate(sections):
                prompt = (COMMON + f"\n\nEscribe la sección «{section}» del documento «{title}» de la frutícola. "
                          f"Debe incluir TODOS estos puntos, con las mismas cifras:\n{facts}\n"
                          + ("Al final agrega: dudas con el jefe de campo {NOMBRE}, teléfono {TELEFONO}. "
                             if j == len(sections) - 1 else "")
                          + "Entre 150 y 260 palabras, en estilo de manual (instrucciones claras, puede usar listas).")
                req = ("NOMBRE", "TELEFONO") if j == len(sections) - 1 else ()
                out = ask(prompt, req) if req else ask_free(prompt)
                if out is None:  # los manuales traen los hechos de la evaluación: no pueden quedar incompletos
                    raise RuntimeError(f"no se pudo escribir «{section}» de {title}; vuelve a correr (retoma)")
                parts.append(f"## {section}\n\n{out['texto'].strip()}")
            add(key, "manual", f"{title} · Frutícola Las Vertientes", ["todos"], date(2025, 7, 1),
                f"# {title}\n\n" + "\n\n".join(parts))

        # 4. Contratos de temporada: una plantilla del LLM rellenada con trabajadores de la base
        prompt = (COMMON + "\n\nEscribe la plantilla de un contrato de trabajo por obra o faena de temporada agrícola "
                  "(Código del Trabajo de Chile) entre Frutícola Las Vertientes SpA y el trabajador {NOMBRE}, RUT {RUT}, "
                  "domiciliado en {DIRECCION}, teléfono {TELEFONO}. Usa además estos marcadores tal cual: [FAENA] "
                  "(faena y especie), [TEMPORADA], [CUADRILLA], [TARIFA] (pago a trato), [INICIO]. Cláusulas: faena, "
                  "jornada, remuneración a trato con tarja electrónica, término al finalizar la faena, elementos de "
                  "protección, inocuidad. Entre 250 y 400 palabras.")
        out = ask(prompt, ("NOMBRE", "RUT", "DIRECCION"), num_predict=2500)
        if out is None:
            raise RuntimeError("no se pudo escribir la plantilla de contrato; vuelve a correr (retoma)")
        template = out["texto"]
        workers = conn.execute("""
            SELECT t.nombre, t.rut, t.cuadrilla, p.especie, p.temporada, min(p.fecha), max(p.tarifa_clp)
            FROM fruticola.trabajadores t JOIN fruticola.pagos_trato p USING (trabajador_id)
            WHERE p.temporada = '2025-26' GROUP BY 1, 2, 3, 4, 5 ORDER BY md5(t.rut) LIMIT 20""").fetchall()
        unit = {"cereza": "kilo", "arandano": "kilo", "manzana": "bin", "kiwi": "bin"}
        for i, (name, rut, crew, sp, temp, start, rate) in enumerate(workers, 1):
            body, dv = rut.split("-")
            text = (template.replace("[FAENA]", f"cosecha de {SPECIES_NAME[sp]}").replace("[TEMPORADA]", temp)
                    .replace("[CUADRILLA]", crew).replace("[TARIFA]", f"${rate:,} por {unit[sp]}".replace(",", "."))
                    .replace("[INICIO]", f"{start:%d-%m-%Y}"))
            fixed = {"NOMBRE": name, "RUT": f"{int(body):,}".replace(",", ".") + f"-{dv}"}
            add(f"contrato-{i:02d}", "contrato", f"Contrato de temporada {temp}: cosecha de {SPECIES_NAME[sp]}",
                ["administracion"], start, text, fixed)

        # 5. Correos y actas comerciales
        stats = conn.execute("""
            SELECT temporada, especie, round(sum(retorno_fob_usd) / sum(cajas), 2), sum(cajas)
            FROM fruticola.ventas WHERE modalidad <> 'nacional' GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()
        summary = "; ".join(f"{t} {SPECIES_NAME[s]}: retorno USD {r}/caja, {c:,} cajas".replace(",", ".")
                            for t, s, r, c in stats)
        topics = [
            ("acta", "Acta de la reunión comercial de cierre de la temporada 2024-25: la caída del precio de la cereza en "
                     "China, cuánto bajó el retorno por caja y qué se decide para 2025-26 (más venta a precio firme, "
                     "zarpes más tempranos)."),
            ("acta", "Acta de la reunión de programa de cereza 2025-26: fechas de zarpe para llegar antes del año nuevo "
                     "chino (17-02-2026) y reparto de contenedores entre los cuatro importadores chinos."),
            ("acta", "Acta de la reunión de cierre de la temporada 2025-26: efecto de la lluvia de diciembre en el "
                     "exportable de cereza y en los reclamos, y comparación de retornos con 2024-25."),
            ("correo", "Correo de la jefa comercial a Hollandia Versgroep B.V. proponiendo precio firme FOB para manzana "
                       "Gala y Fuji 2025-26."),
            ("correo", "Correo de Delaware Valley Produce LLC pidiendo un programa semanal de arándanos para noviembre y "
                       "diciembre, con precio firme."),
            ("correo", "Correo interno: el gerente pide a comercial un resumen de los retornos por especie de las tres "
                       "temporadas para la reunión con el banco."),
            ("correo", "Correo de Guangzhou Hengfeng Fruit Co. avisando que la liquidación de un embarque de cereza se "
                       "retrasará por la congestión del mercado tras el año nuevo chino."),
            ("correo", "Correo de Frutas del Valle Andino S.A.S. (Colombia) negociando calibres de manzana 100 a 125 para "
                       "la próxima temporada."),
            ("correo", "Correo de Thames Fresh Produce Ltd. consultando por kiwi Hayward con certificación para "
                       "supermercados del Reino Unido."),
            ("correo", "Correo interno de comercial a calidad pidiendo los registros de termógrafo de los contenedores "
                       "reclamados."),
        ]
        for i, (kind, topic) in enumerate(topics * 2, 1):
            variant = "" if i <= len(topics) else " Escribe una segunda versión distinta: otro remitente y otros detalles."
            prompt = (COMMON + f"\n\nEscribe este documento: {topic}{variant}\nCifras reales de la empresa que puedes "
                      f"usar: {summary}.\nMenciona a {{NOMBRE}} y a {{NOMBRE2}} (participantes o remitente y "
                      "destinatario) e incluye un {EMAIL}. Entre 150 y 280 palabras.")
            out = ask(prompt, ("NOMBRE", "EMAIL"))
            if out:
                add(f"comercial-{i:02d}", kind, out["titulo"], ["comercial"], None, out["texto"])

    with OUT.open("w", encoding="utf-8") as f:
        for d in docs:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"{len(docs)} documentos en {OUT.relative_to(ROOT)} ({time.time() - t0:.0f} s); omitidos: {len(SKIPPED)}")
    for sk in SKIPPED:
        print("  omitido:", sk)
    return 0


def ask_free(prompt: str) -> dict | None:
    """Sección sin marcadores obligatorios (pero sin datos personales escritos a mano)."""
    return ask(prompt, ())


if __name__ == "__main__":
    sys.exit(main())
