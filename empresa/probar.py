"""Hace las preguntas de la ficha por el mismo camino que el chat y compara con la respuesta correcta."""

from __future__ import annotations

import re
import time
from decimal import Decimal

from empresa import command, plain, slug
from empresa.analizar import number_style


def numbers(text: str) -> list[tuple[float, float]]:
    """Cada cifra del texto con su precisión: «1,25» → (1.25, 0.01); «2 millones» → (2e6, 1e6)."""
    out = []
    for token in re.findall(r"-?\d[\d.,]*\d|-?\d", str(text)):
        style = number_style(token)
        if style is None:
            continue
        clean = token.replace(".", "").replace(",", ".") if style in (",", "mil.", "?") else token.replace(",", "")
        scale = 1e6 if re.search(re.escape(token) + r"\s*(mm\b|millon)", plain(text)) else 1
        out.append((float(clean) * scale, 10.0 ** -len(clean.partition(".")[2]) * scale))
    return out


def matches(expected: str, rows: list[tuple], text: str) -> bool:
    """Todas las cifras esperadas están en el resultado, con la precisión con que se escribieron, o, si se esperaba un
    texto, aparece. No mira el orden ni las columnas de más: es una ayuda, no reemplaza revisar el SQL."""
    cells = [c for r in rows for c in r]
    wanted = numbers(expected)
    if wanted:
        found = [float(c) for c in cells if isinstance(c, (int, float, Decimal)) and not isinstance(c, bool)]
        for w, precision in wanted:
            if not any(abs(f - w) < precision for f in found) \
                    and not any(str(int(w)) in str(c) for c in cells if not isinstance(c, (int, float, Decimal))):
                return False
        return True
    haystack = plain(" ".join(map(str, cells)) + " " + text)
    return all(plain(p) in haystack for p in re.split(r"[;\n]", expected) if p.strip())


def run(company: str, questions: list[dict]) -> int:
    from asistente import sql as sql_path
    from dominios.config import load
    from rag.enrutar import route

    domain = load(company)
    good = bad = unknown = 0
    for i, q in enumerate(questions, start=1):
        t0 = time.time()
        area, expected = slug(q["Área"]) if q["Área"] else "gerencia", q["Respuesta correcta"]
        if domain.has_docs and route(q["Pregunta"], domain)["ruta"] == "documentos":
            from rag import buscar
            a = buscar.answer(q["Pregunta"], domain.user_doc_groups([area]), company)
            text, rows, sql, denied = a.text, [], None, False
        else:
            a = sql_path.answer(q["Pregunta"], domain, [area])
            text, rows, sql, denied = a.text or a.error or "", a.rows, a.sql, a.denied
        if plain(expected) == "sin acceso":
            ok = denied
        elif not expected:
            ok = None
        else:
            ok = not denied and matches(expected, rows, text)
        good, bad, unknown = good + (ok is True), bad + (ok is False), unknown + (ok is None)
        label = {True: "COINCIDE", False: "NO COINCIDE", None: "REVISAR"}[ok]
        print(f"\n{i}. {q['Pregunta']}  [{area}, {time.time() - t0:.0f} s]\n   {label}")
        if expected:
            print(f"   Esperabas:  {expected}")
        print(f"   Respondió:  {' '.join(text.split())}")
        if ok is not True and sql:
            print("   SQL:        " + " ".join(sql.split()))
    print(f"\n{good} coinciden · {bad} no coinciden · {unknown} sin respuesta para comparar")
    if bad:
        print("Para las que no coinciden: casi siempre falta una definición, una medida o explicar una columna en la "
              "ficha. Corrígela y corre " + command("cargar", company))
    return 1 if bad else 0
