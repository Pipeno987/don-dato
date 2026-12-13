"""Detección y enmascarado de datos personales (PII).

Dos capas, en este orden:
  1. Reglas (regex) para lo que tiene formato: RUT (validando el dígito verificador),
     teléfonos chilenos y correos. Son exactas y no dependen del modelo.
  2. GLiNER para lo que no tiene formato: nombres de personas y direcciones.

El texto enmascarado reemplaza cada dato por su tipo: «[NOMBRE]», «[RUT]», etc.
Uso rápido:  uv run python -m rag.pii "Soy Ana Rojas, RUT 12.345.678-5"
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass

import rag  # noqa: F401  (carga .env antes que transformers)

TYPES = ("NOMBRE", "RUT", "TELEFONO", "EMAIL", "DIRECCION")

# Etiquetas que se le piden a cada modelo, y a qué tipo nuestro corresponden.
GLINER_LABELS = {
    "person": "NOMBRE",
    "address": "DIRECCION",
    "street address": "DIRECCION",
}
MODELS = {
    "gliner2": "fastino/gliner2-privacy-filter-PII-multi",
    "urchade": "urchade/gliner_multi_pii-v1",
    "nvidia": "nvidia/gliner-PII",
}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    type: str
    text: str
    source: str = "regla"


# ----------------------------------------------------------------------------- reglas
# Dígito verificador separado por guion o pegado al número (un espacio solo es ambiguo: «1.783.552 1» en tablas).
RUT_RE = re.compile(r"(?<![\d.])(\d{1,2}(?:\.\d{3}){2}|\d{7,8})(?:\s?[-‐]\s?)?([\dkK])(?![\w])")
PHONE_RE = re.compile(r"(?<![\d])(?:\+?56[\s.-]?)?(?:9[\s.-]?\d{4}[\s.-]?\d{4}|[2-7]\d?[\s.-]?\d{3,4}[\s.-]?\d{4})(?![\d])")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# 10-11 dígitos seguidos: en Chile casi siempre es un teléfono mal tipeado (un RUT tiene a lo más 9).
LONG_DIGITS_RE = re.compile(r"(?<![\d.])\d{10,11}(?![\d])")
# Dirección con formato «Calle 1234, Comuna» (o «Camino Las Rosas 2172 Of. 922, San Clemente»). El modelo
# la pasa por alto cuando aparece sola en una firma, sin nombre al lado. Exige número y comuna con mayúscula.
_CAP = r"[A-ZÁÉÍÓÚÑ][\wáéíóúñ'’]+"
ADDRESS_RE = re.compile(
    rf"(?<![\w-])(?:(?i:avda|av|avenida|calle|pasaje|psje|camino)\.?\s+)?(?:{_CAP}|de|del|la|las|los)(?:\s+(?:{_CAP}|de|del|la|las|los)){{0,4}}\s+\d{{1,5}}(?![\d.,]\d)"
    rf"(?:\s*(?i:dpto|depto|departamento|of|oficina|casa|piso|block|torre)\.?\s*[\w-]{{1,6}}){{0,2}},\s*{_CAP}(?:\s+(?:de|del|la|las|los|{_CAP}))*"
)
# Complemento de una dirección que el modelo suele dejar fuera.
ADDRESS_TAIL_RE = re.compile(
    r"\s*,?\s*(?:(?i:dpto|depto|departamento|of|oficina|casa|block|torre|piso)\.?\s*[\w-]{1,6}"
    r"|(?<=\d),\s*[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+(?:\s+(?:de|del|la|las|los|[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+))*)"  # «, Comuna»
)


def rut_check_digit(number: int) -> str:
    total, factor = 0, 2
    for d in reversed(str(number)):
        total += int(d) * factor
        factor = 2 if factor == 7 else factor + 1
    dv = 11 - total % 11
    return {11: "0", 10: "K"}.get(dv, str(dv))


def is_valid_rut(body: str, dv: str) -> bool:
    digits = body.replace(".", "")
    return digits.isdigit() and 1_000_000 <= int(digits) <= 99_999_999 and rut_check_digit(int(digits)) == dv.upper()


def plausible_phone(s: str) -> bool:
    """Un teléfono chileno tiene 9 dígitos (11 con el 56). Descarta pares de años como «2002 2017»."""
    digits = re.sub(r"\D", "", s)
    if re.fullmatch(r"(?:19|20)\d\d[\s.-]*(?:19|20)\d\d", s.strip()):
        return False
    return len(digits) == 9 or (len(digits) == 11 and digits.startswith("56"))


def rule_spans(text: str) -> list[Span]:
    spans = []
    for m in RUT_RE.finditer(text):
        # Sin guion ni separador, un número de 8-9 dígitos solo cuenta si su último dígito es un DV válido.
        if is_valid_rut(m.group(1), m.group(2)):
            spans.append(Span(m.start(), m.end(), "RUT", m.group(0)))
    for m in EMAIL_RE.finditer(text):
        spans.append(Span(m.start(), m.end(), "EMAIL", m.group(0)))
    taken = [(s.start, s.end) for s in spans]
    for m in ADDRESS_RE.finditer(text):
        if m.group(0).split()[0][0].isupper() and not any(a < m.end() and m.start() < b for a, b in taken):
            spans.append(Span(m.start(), m.end(), "DIRECCION", m.group(0)))
            taken.append((m.start(), m.end()))
    for regex in (PHONE_RE, LONG_DIGITS_RE):
        for m in regex.finditer(text):
            if regex is PHONE_RE and not plausible_phone(m.group(0)):
                continue
            if not any(a < m.end() and m.start() < b for a, b in taken):
                spans.append(Span(m.start(), m.end(), "TELEFONO", m.group(0)))
                taken.append((m.start(), m.end()))
    return spans


# ----------------------------------------------------------------------------- modelos
class Detector:
    """Reglas + un modelo GLiNER (o solo reglas si model=None)."""

    def __init__(self, model: str | None = "urchade", threshold: float = 0.5,
                 public_names: list[str] | None = None) -> None:
        self.name, self.threshold, self.model = model, threshold, None
        # Nombres públicos que nunca se enmascaran (p. ej. «Región del Libertador General Bernardo O'Higgins»).
        self.public_re = public_names_regex(public_names or [])
        if model == "gliner2":
            from gliner2 import GLiNER2

            self.model = GLiNER2.from_pretrained(MODELS[model])
        elif model in MODELS:
            from gliner import GLiNER

            self.model = GLiNER.from_pretrained(MODELS[model])

    def model_spans(self, text: str) -> list[Span]:
        if self.model is None:
            return []
        labels = list(GLINER_LABELS)
        if self.name == "gliner2":
            out = self.model.extract_entities(text, labels, threshold=self.threshold, include_spans=True,
                                              include_confidence=True)["entities"]
            found = [(e["start"], e["end"], lab) for lab, ents in out.items() for e in ents]
        else:
            found = [(e["start"], e["end"], e["label"])
                     for e in self.model.predict_entities(text, labels, threshold=self.threshold)]
        return [Span(s, e, GLINER_LABELS[lab], text[s:e], self.name) for s, e, lab in found]

    def detect(self, text: str) -> list[Span]:
        """Reglas primero; lo del modelo se agrega si no pisa un dato ya detectado por regla."""
        spans = rule_spans(text)
        public = [(m.start(), m.end()) for m in self.public_re.finditer(text)] if self.public_re else []
        for s in self.model_spans(text):
            if exempt(s, text, public) or generic(s):
                continue
            # Una dirección del modelo puede alargar la de la regla («… Piso 20»): merge se queda con la unión.
            if not any(r.start < s.end and s.start < r.end and not (r.type == s.type == "DIRECCION") for r in spans):
                spans.append(s)
        return merge([extend_address(s, text) for s in spans])


# Palabras que aparecen en grupos de personas o en conceptos, nunca en un nombre propio ni en una dirección
# concreta. Un tramo del modelo que las contiene se descarta («personas residentes», «director nacional»).
GENERIC_WORDS = set("""persona personas población poblacion mujer mujeres hombre hombres niño niños niña niñas
    adulto adultos adultas joven jóvenes habitante habitantes residente residentes jefe jefa jefes director directora
    nacional cliente clientes técnico técnica ejecutivo ejecutiva usuario usuaria vecino vecina familia hogar hogares
    vivienda viviendas dirección direccion calle vía via lugar trabajo domicilio residencia
    censista censistas informante informantes morador moradores donante donantes receptor individuo vecinos""".split())


def generic(s: Span) -> bool:
    words = re.findall(r"[\wáéíóúñ]+", s.text.lower())
    if s.type == "NOMBRE":
        return any(w in GENERIC_WORDS for w in words) or any(ch.isdigit() for ch in s.text)
    if s.type == "DIRECCION":
        # Sin número ni mayúscula no es una dirección concreta («calle», «lugar de trabajo»).
        return not any(ch.isdigit() for ch in s.text) and (s.text == s.text.lower() or all(w in GENERIC_WORDS for w in words))
    return False


def public_names_regex(names: list[str]) -> re.Pattern | None:
    """Nombres públicos completos, tolerando ’ y saltos de línea."""
    names = sorted({n.strip() for n in names if len(n.strip()) > 3}, key=len, reverse=True)
    if not names:
        return None
    pats = [re.escape(n).replace("'", "['’]").replace("\\ ", r"\s+") for n in names]
    return re.compile(r"(?<!\w)(?:" + "|".join(pats) + r")(?!\w)", re.I)


def exempt(s: Span, text: str, public: list[tuple[int, int]]) -> bool:
    """El tramo es parte de un nombre público, sin ser un nombre de persona que coincide con una comuna.

    «Bernardo O'Higgins» dentro de «Libertador General Bernardo O'Higgins» se exime. «María Pinto» suelto
    (comuna, pero también nombre de personas) se enmascara igual: ante la duda, privacidad.
    """
    for a, b in public:
        if a <= s.start and s.end <= b:
            if s.type == "DIRECCION":  # una comuna o región sola no identifica a nadie
                return True
            occurrence = text[a:b]
            if (b - a) > (s.end - s.start) + 2 or len(occurrence.split()) >= 3:
                return True
    return False


def extend_address(s: Span, text: str) -> Span:
    """Agrega a la dirección su «Dpto. 12», «Of. 3», etc., si viene a continuación."""
    if s.type != "DIRECCION":
        return s
    end = s.end
    while m := ADDRESS_TAIL_RE.match(text, end):
        end = m.end()
    return s if end == s.end else Span(s.start, end, s.type, text[s.start:end], s.source)


def merge(spans: list[Span]) -> list[Span]:
    """Une tramos superpuestos (se queda con el más largo)."""
    out: list[Span] = []
    for s in sorted(spans, key=lambda s: (s.start, -(s.end - s.start))):
        if out and s.start < out[-1].end:
            if s.end > out[-1].end:
                last = out.pop()
                out.append(Span(last.start, s.end, last.type, last.text, last.source))
            continue
        out.append(s)
    return out


def mask(text: str, spans: list[Span]) -> str:
    for s in sorted(spans, key=lambda s: s.start, reverse=True):
        text = text[: s.start] + f"[{s.type}]" + text[s.end:]
    return text


if __name__ == "__main__":
    sample = " ".join(sys.argv[1:]) or "Soy Ana Rojas, RUT 12.345.678-5, fono +56 9 8765 4321, vivo en Los Tilos 453, Ñuñoa."
    det = Detector()
    print(mask(sample, det.detect(sample)))
