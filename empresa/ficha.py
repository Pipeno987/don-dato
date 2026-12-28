"""La ficha de la empresa: un Excel (data/<empresa>/ficha.xlsx) donde alguien del negocio corrige la propuesta.

Es lo único que se edita a mano. `leer` la crea o la actualiza sin perder lo ya corregido; empresa/generar.py la
convierte en los archivos técnicos de dominios/<empresa>/.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from empresa import CompanyError, command, plain, protect, shown
from empresa.analizar import MONEY, QUANTITY, UNIT_VALUE, Table, likeness, shape
from ingest.planillas import SHEET_COLUMN

KINDS = {"texto": "texto", "entero": "número entero", "decimal": "número con decimales", "fecha": "fecha",
         "fecha_hora": "fecha y hora", "mes": "mes (mm-aaaa)", "booleano": "sí/no", "rut": "RUT"}
OPERATIONS = ["suma", "promedio", "contar filas", "contar distintos"]

START = """Esta ficha le explica al asistente cómo son los datos de tu empresa. La primera versión la escribió un \
programa mirando tus planillas: corrígela tú, que conoces el negocio.

Las celdas amarillas son las que conviene completar o revisar. No cambies los títulos de las columnas.

1. Empresa: escribe a qué se dedica.
2. Tablas: di qué hay en cada una y qué áreas la pueden ver. Al principio solo gerencia ve todo.
3. Columnas: revisa los avisos y explica las que no se entiendan solas. Los datos personales vienen marcados como \
«código» o «no cargar».
4. Áreas y Usuarios: quién entra y qué ve.
5. Definiciones: tus palabras. Qué es una venta, si va con IVA, qué es un cliente activo. Es lo que más mejora las \
respuestas.
6. Medidas: los cálculos importantes. Solo se usan los que marques con «sí» en «¿Está bien?».
7. Preguntas: al menos 10 preguntas cuya respuesta ya conoces, para comprobar si el asistente acierta.

Guarda, cierra el archivo y corre:   {review}

Esta ficha tiene ejemplos de tus datos. No la envíes por correo ni la subas a internet."""

TERMS = ["Venta", "Neto o con IVA", "Documentos anulados y notas de crédito", "Cliente activo", "Año o temporada",
         "Margen"]

# hoja → [(título, ancho, amarilla)]
LAYOUT = {
    "Tablas": [("Archivo", 28, 0), ("Hoja", 20, 0), ("Fila de los títulos", 10, 0), ("Usar", 8, 0),
               ("Nombre de la tabla", 22, 0), ("Qué contiene cada fila", 48, 1), ("Áreas que la ven", 28, 1),
               ("Filas", 10, 0), ("Aviso", 45, 0)],
    "Columnas": [("Tabla", 20, 0), ("Columna en tu planilla", 28, 0), ("Qué hacer", 12, 1), ("Nombre en la base", 24, 0),
                 ("Tipo", 20, 0), ("Puede venir vacía", 10, 0), ("Se une con", 26, 0), ("Qué significa", 44, 1),
                 ("Ejemplos", 34, 0), ("Aviso", 60, 0)],
    "Áreas": [("Área", 22, 1), ("Quiénes son", 60, 1)],
    "Usuarios": [("Nombre", 28, 1), ("Correo", 34, 1), ("Áreas", 34, 1)],
    "Definiciones": [("Término", 34, 1), ("Qué significa en tu empresa", 100, 1)],
    "Medidas": [("Nombre", 30, 0), ("También le dicen", 28, 1), ("Operación", 16, 0), ("Tabla", 20, 0),
                ("Columna", 24, 0), ("Filtrar por columna", 22, 1), ("Solo estos valores", 24, 1),
                ("Todos menos estos valores", 24, 1), ("Qué significa", 44, 1), ("¿Está bien?", 10, 1)],
    "Preguntas": [("Pregunta", 70, 1), ("Respuesta correcta", 34, 1), ("Área", 20, 1)],
}
COMPANY_ROWS = ["Nombre", "Nombre corto", "A qué se dedica"]
YELLOW = PatternFill("solid", fgColor="FFF8DC")


# ------------------------------------------------------------------------------------------------ leer
def read(path: Path) -> dict:
    """{'Empresa': {fila: valor}, 'Tablas': [{título: valor}], …}; las filas vacías se saltan."""
    if not path.exists():
        raise CompanyError(f"Falta la ficha {shown(path)}. Créala con {command('leer')}")
    try:
        wb = load_workbook(path, data_only=True)
    except OSError as e:
        raise CompanyError(f"No pude leer {shown(path)}: ciérrala en Excel y repite el comando") from e
    out = {}
    for sheet, columns in LAYOUT.items():
        if sheet not in wb.sheetnames:
            raise CompanyError(f"A la ficha le falta la hoja «{sheet}»")
        rows = list(wb[sheet].iter_rows(values_only=True))
        header = [str(h or "").strip() for h in (rows[0] if rows else [])]
        missing = [t for t, *_ in columns if t not in header]
        if missing:
            raise CompanyError(f"En la hoja «{sheet}» de la ficha falta la columna «{missing[0]}»")
        out[sheet] = [{h: clean(v) for h, v in zip(header, r) if h} for r in rows[1:] if any(clean(v) for v in r)]
    out["Empresa"] = {str(r[0]).strip(): clean(r[1]) for r in wb["Empresa"].iter_rows(values_only=True, max_col=2) if r[0]}
    return out


def clean(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, bool):
        return "sí" if v else "no"
    return str(v).strip()


def yes(text: str) -> bool:
    return plain(text) in ("si", "s", "x", "ok", "1")


def split_list(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[,;\n]", text) if p.strip()]


# ------------------------------------------------------------------------------------------------ escribir
def match(form: dict, tables: list[Table]) -> dict[int, dict]:
    """Qué fila de la hoja «Tablas» corresponde a cada tabla leída: {posición: fila}. Aunque cambie el nombre porque llegó
    el archivo del año nuevo o la hoja de otro mes, es la misma si el archivo se llama igual (sin números) y trae casi
    las mismas columnas."""
    rows = list(form["Tablas"])
    out = {}
    for i, t in enumerate(tables):
        row = next((r for r in rows if (r["Archivo"], r["Hoja"]) == t.key), None)
        if row:
            out[i] = row
            rows.remove(row)
    for i, t in enumerate(tables):
        if i in out:
            continue
        for r in rows:
            columns = {c["Columna en tu planilla"] for c in form["Columnas"] if c["Tabla"] == r["Nombre de la tabla"]}
            if shape(r["Archivo"]) == t.shape and likeness(columns - {SHEET_COLUMN}, t.headers) >= 0.8:
                out[i] = r
                rows.remove(r)
                break
    return out


def propose(tables: list[Table]) -> dict:
    form = {k: [] for k in LAYOUT}
    for t in tables:
        form["Tablas"].append({"Archivo": t.pattern, "Hoja": t.sheet_label, "Fila de los títulos": t.header_row,
                               "Usar": "sí", "Nombre de la tabla": t.name, "Qué contiene cada fila": "",
                               "Áreas que la ven": "gerencia", "Filas": t.rows, "Aviso": t.note})
        for c in t.columns:
            form["Columnas"].append({
                "Tabla": t.name, "Columna en tu planilla": c.source, "Qué hacer": c.action, "Nombre en la base": c.name,
                "Tipo": KINDS[c.kind], "Puede venir vacía": "sí" if c.optional else "no", "Se une con": c.joins,
                "Qué significa": "", "Ejemplos": c.examples, "Aviso": c.note})
            n = plain(c.source)
            if c.action == "cargar" and c.kind in ("entero", "decimal") and not re.search(UNIT_VALUE, n) \
                    and (re.search(MONEY, n) or re.search(QUANTITY, n)) \
                    and any(x.kind.startswith(("fecha", "mes")) for x in t.columns):
                form["Medidas"].append({"Nombre": f"{c.source} ({t.name})", "Operación": "suma", "Tabla": t.name,
                                        "Columna": c.name})
    form["Áreas"] = [{"Área": "gerencia", "Quiénes son": "Dirección. Ve todas las tablas"}]
    form["Definiciones"] = [{"Término": t} for t in TERMS]
    return form


def merge(old: dict, new: dict, tables: list[Table]) -> tuple[dict, list[str]]:
    """Conserva lo que la persona escribió; agrega lo nuevo y actualiza conteos, ejemplos y avisos."""
    notes = []
    out = {k: list(v) if isinstance(v, list) else v for k, v in old.items()}
    same = {id(row): new["Tablas"][i] for i, row in match(old, tables).items()}
    fresh = {id(t): t for t in new["Tablas"]}
    names = {}   # nombre propuesto ahora → nombre que la persona dejó en la ficha
    kept = []
    for t in old["Tablas"]:
        now = same.get(id(t))
        if now is None:
            notes.append(f"Ya no está {t['Archivo']}" + (f" ({t['Hoja']})" if t["Hoja"] else "")
                         + f": quité la tabla {t['Nombre de la tabla']} de la ficha")
            continue
        del fresh[id(now)]
        names[now["Nombre de la tabla"]] = t["Nombre de la tabla"]
        kept.append({**t, **{k: now[k] for k in ("Archivo", "Hoja", "Fila de los títulos", "Filas", "Aviso")}})
    for now in fresh.values():
        notes.append(f"Tabla nueva: {now['Nombre de la tabla']} ({now['Archivo']})")
        name = now["Nombre de la tabla"]
        taken = {t["Nombre de la tabla"] for t in kept}
        while name in taken:
            name += "_2"
        names[now["Nombre de la tabla"]] = name
        kept.append({**now, "Nombre de la tabla": name})
    out["Tablas"] = kept
    before = {(c["Tabla"], c["Columna en tu planilla"]): c for c in old["Columnas"]}
    known = {c["Tabla"] for c in old["Columnas"]}
    columns = []
    for c in new["Columnas"]:
        table = names[c["Tabla"]]
        was = before.pop((table, c["Columna en tu planilla"]), None)
        if was:
            columns.append({**was, "Ejemplos": c["Ejemplos"] if was["Qué hacer"] == "cargar" else "", "Aviso": c["Aviso"]})
        else:
            joins = c["Se une con"].split(".")
            if len(joins) == 2:
                joins = [names.get(joins[0], joins[0]), joins[1]]
            columns.append({**c, "Tabla": table, "Se une con": ".".join(joins)})
            if table in known:
                notes.append(f"Columna nueva en {table}: {c['Columna en tu planilla']} ({c['Qué hacer']})")
    alive = {t["Nombre de la tabla"] for t in kept}
    notes += [f"Ya no viene la columna «{c}» de {t}: la quité de la ficha" for t, c in before
              if t in alive and c != SHEET_COLUMN]
    out["Columnas"] = columns
    measured = {(m["Tabla"], m["Columna"]) for m in old["Medidas"]}
    added = {names[t["Nombre de la tabla"]] for t in new["Tablas"]} - known
    out["Medidas"] = old["Medidas"] + [{**m, "Tabla": names[m["Tabla"]]} for m in new["Medidas"]
                                       if names[m["Tabla"]] in added and (names[m["Tabla"]], m["Columna"]) not in measured]
    return out, notes


def write(path: Path, form: dict, company: str) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Empezar"
    ws.column_dimensions["A"].width = 110
    ws["A1"], ws["A1"].font = "Ficha de la empresa", Font(bold=True, size=14)
    for i, line in enumerate(START.format(review=command('revisar', company)).splitlines(), start=3):
        ws.cell(i, 1, line).alignment = Alignment(wrap_text=True, vertical="top")
        if len(line) > 105:
            ws.row_dimensions[i].height = 32
    ws = wb.create_sheet("Empresa")
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 24, 100
    for i, key in enumerate(COMPANY_ROWS, start=1):
        ws.cell(i, 1, key).font = Font(bold=True)
        cell = ws.cell(i, 2, form["Empresa"].get(key) or None)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if key != "Nombre corto":
            cell.fill = YELLOW
    ws.cell(len(COMPANY_ROWS) + 2, 2, "En «A qué se dedica», una o dos frases: qué vende, a quién y dónde. El nombre "
                                      "corto no se cambia.").font = Font(italic=True, color="666666")
    for sheet, columns in LAYOUT.items():
        ws = wb.create_sheet(sheet)
        for j, (title, width, _) in enumerate(columns, start=1):
            cell = ws.cell(1, j, title)
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="44546A")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(j)].width = width
        rows = form[sheet]
        spare = {"Tablas": 0, "Columnas": 0}.get(sheet, 25)
        for i, row in enumerate(rows + [{}] * spare, start=2):
            for j, (title, _, fill) in enumerate(columns, start=1):
                value = row.get(title)
                cell = ws.cell(i, j, value if value != "" else None)
                if isinstance(value, str) and value.startswith("="):
                    cell.data_type = "s"   # un texto de la planilla no debe volverse una fórmula
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if fill:
                    cell.fill = YELLOW
        last = len(rows) + spare + 1
        ws.freeze_panes = "A2"
        if sheet in ("Tablas", "Columnas"):
            ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{last}"
        for title, options in {"Usar": ["sí", "no"], "Qué hacer": ["cargar", "código", "no cargar"],
                               "Tipo": list(KINDS.values()), "Puede venir vacía": ["sí", "no"],
                               "Operación": OPERATIONS, "¿Está bien?": ["sí", "no"]}.items():
            titles = [t for t, *_ in columns]
            if title in titles and last > 1:
                rule = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
                letter = get_column_letter(titles.index(title) + 1)
                rule.add(f"{letter}2:{letter}{last}")
                ws.add_data_validation(rule)
    try:
        if path.exists():
            shutil.copyfile(path, path.with_name("ficha.anterior.xlsx"))
            protect(path.with_name("ficha.anterior.xlsx"), 0o600)
        wb.save(path)
    except OSError as e:   # con Excel abierto, Windows no deja escribirla
        raise CompanyError(f"No pude escribir {shown(path)}: ¿la tienes abierta?") from e
    protect(path, 0o600)
