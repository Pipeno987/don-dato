"""Dibuja el diagrama «Cómo funciona» del README, en claro y en oscuro (GitHub muestra el que corresponde).

Para cambiar un texto o una caja se edita este archivo y se vuelve a correr. No necesita dependencias.

Uso:  python3 scripts/diagrama.py      # escribe docs/img/como-funciona-{claro,oscuro}.svg
"""

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent.parent / "docs" / "img"
W, H = 960, 798
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"

# Por color: fondo del carril, borde, fondo de la caja de respuesta y su texto
THEMES = {
    "claro": {
        "bg": "#ffffff", "frame": "#f6f8fa", "frame_line": "#afb8c1", "box": "#ffffff", "line": "#8c959f",
        "text": "#1f2328", "muted": "#59636e", "arrow": "#59636e",
        "blue": ("#ddf4ff", "#0969da", "#0969da", "#ffffff"),
        "green": ("#dafbe1", "#1a7f37", "#1a7f37", "#ffffff"),
    },
    "oscuro": {
        "bg": "#0d1117", "frame": "#151b23", "frame_line": "#656c76", "box": "#0d1117", "line": "#656c76",
        "text": "#f0f6fc", "muted": "#9198a1", "arrow": "#9198a1",
        "blue": ("#12263f", "#4493f8", "#1f6feb", "#ffffff"),
        "green": ("#12291b", "#3fb950", "#238636", "#ffffff"),
    },
}


def text(x, y, s, size, color, weight=400, anchor="middle"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
            f'text-anchor="{anchor}">{escape(s)}</text>')


def box(x, y, w, h, title, lines, t, stroke=None, fill=None, ink=None, shape="rect"):
    """Caja con título y líneas de detalle centradas. shape="db" la dibuja como cilindro."""
    stroke, fill = stroke or t["line"], fill or t["box"]
    top = 0
    if shape == "db":
        r = 9
        top = r
        out = [f'<path d="M{x} {y + r}v{h - 2 * r}a{w / 2} {r} 0 0 0 {w} 0v{-(h - 2 * r)}" fill="{fill}" '
               f'stroke="{stroke}" stroke-width="1.5"/>',
               f'<ellipse cx="{x + w / 2}" cy="{y + r}" rx="{w / 2}" ry="{r}" fill="{fill}" stroke="{stroke}" '
               f'stroke-width="1.5"/>']
    else:
        out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" '
               f'stroke-width="1.5"/>']
    cx = x + w / 2
    first = y + top + (h - top - (16 + 18 * len(lines))) / 2 + 13
    out.append(text(cx, first, title, 16, ink or t["text"], 600))
    out += [text(cx, first + 19 + 18 * i, s, 14, ink or t["muted"]) for i, s in enumerate(lines)]
    return "".join(out)


def arrow(points, t, dash=False):
    d = "M" + "L".join(f"{x} {y}" for x, y in points)
    extra = ' stroke-dasharray="5 4"' if dash else ""
    return (f'<path d="{d}" fill="none" stroke="{t["arrow"]}" stroke-width="1.75" stroke-linejoin="round"{extra} '
            f'marker-end="url(#punta)"/>')


def draw(t):
    o = [f'<rect width="{W}" height="{H}" fill="{t["bg"]}"/>',
         f'<defs><marker id="punta" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
         f'orient="auto"><path d="M0 0L10 5L0 10z" fill="{t["arrow"]}"/></marker></defs>']

    # Quien pregunta, y el equipo de la oficina
    o.append(box(340, 8, 280, 58, "Una persona de la empresa", ["pregunta en palabras simples"], t))
    o.append(f'<rect x="8" y="96" width="944" height="694" rx="14" fill="{t["frame"]}" stroke="{t["frame_line"]}" '
             f'stroke-width="1.5"/>')
    o.append(text(28, 124, "Equipo de la oficina", 16, t["text"], 600, "start"))
    o.append(text(28, 144, "los datos no salen de aquí", 14, t["muted"], 400, "start"))
    o.append(box(340, 116, 280, 58, "Open WebUI", ["chat, usuarios y grupos"], t))
    o.append(box(340, 210, 280, 58, "Asistente", ["¿es de cifras o de documentos?"], t))
    o.append(arrow([(480, 66), (480, 114)], t))
    o.append(arrow([(480, 174), (480, 208)], t))
    o.append(text(490, 196, "quién es y a qué grupos pertenece", 14, t["muted"], 400, "start"))

    # Los dos caminos
    rows = [340, 444, 558, 648]
    lanes = [
        (204, "blue", "Pregunta sobre cifras", [
            ("El modelo escribe el SQL", ["guiado por la capa semántica:", "métricas y reglas del negocio"]),
            ("PostgreSQL", ["solo lectura, y cada área", "ve solo sus tablas"]),
            ("El modelo explica", ["el resultado de la consulta"]),
            ("Cifra + SQL + tabla", ["se puede bajar en Excel"])]),
        (486, "green", "Pregunta sobre documentos", [
            ("Búsqueda híbrida", ["por significado", "y por palabras"]),
            ("pgvector", ["en el mismo PostgreSQL; cada", "grupo ve solo sus documentos"]),
            ("Reranker + modelo", ["elige lo más útil y redacta"]),
            ("Respuesta + cita", ["del documento de origen"])]),
    ]
    heights = [76, 86, 62, 62]
    for x, color, title, steps in lanes:
        tint, line, solid, ink = t[color]
        o.append(f'<rect x="{x}" y="300" width="270" height="424" rx="10" fill="{tint}"/>')
        o.append(text(x + 135, 325, title, 16, line, 600))
        cx = x + 135
        for i, (name, detail) in enumerate(steps):
            last = i == len(steps) - 1
            o.append(box(x + 12, rows[i], 246, heights[i], name, detail, t, stroke=solid if last else line,
                         fill=solid if last else None, ink=ink if last else None, shape="db" if i == 1 else "rect"))
            if not last:
                o.append(arrow([(cx, rows[i] + heights[i]), (cx, rows[i + 1] - 2)], t))
        o.append(arrow([(480 - 60 if x < 400 else 480 + 60, 268), (480 - 60 if x < 400 else 480 + 60, 284),
                        (cx, 284), (cx, 298)], t))

    # Los datos, que se cargan antes de preguntar
    for x, inner, name, detail, step, how in [
        (24, 214, "Planillas", ["Excel o CSV", "del ERP"], "Carga", ["revisa cada fila", "antes de guardar"]),
        (784, 746, "Documentos", ["manuales, actas,", "contratos"], "Enmascarado", ["tapa los datos", "personales"]),
    ]:
        o.append(box(x, rows[0], 152, heights[0], name, detail, t))
        o.append(box(x, rows[1] + 5, 152, heights[1] - 10, step, how, t))
        o.append(arrow([(x + 76, rows[0] + heights[0]), (x + 76, rows[1] + 3)], t, dash=True))
        y = rows[1] + heights[1] / 2
        o.append(arrow([(x + 152, y), (inner, y)] if x < 400 else [(x, y), (inner, y)], t, dash=True))

    # Qué significa cada flecha
    o.append(arrow([(330, 758), (366, 758)], t))
    o.append(text(376, 763, "una pregunta", 14, t["muted"], 400, "start"))
    o.append(arrow([(500, 758), (536, 758)], t, dash=True))
    o.append(text(546, 763, "carga de datos", 14, t["muted"], 400, "start"))

    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'font-family="{FONT}">\n' + "\n".join(o) + "\n</svg>\n")


if __name__ == "__main__":
    for name, theme in THEMES.items():
        path = OUT / f"como-funciona-{name}.svg"
        path.write_text(draw(theme), encoding="utf-8")
        print(path)
