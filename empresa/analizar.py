"""Lee las planillas de una empresa y propone tablas, nombres, tipos y qué hacer con los datos personales.

No usa el modelo de lenguaje: son reglas, así que siempre propone lo mismo y se puede revisar por qué. La persona
corrige la propuesta en la ficha (empresa/ficha.py).
"""

from __future__ import annotations

import csv
import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from empresa import plain, slug
from ingest.planillas import SHEET_COLUMN, header_names, is_empty, is_total_row, parse_rut, raw_rows, read_rows

EXCEL, TEXT = {".xlsx", ".xlsm"}, {".csv", ".txt", ".tsv"}
OLD = {".xls", ".xlsb", ".ods", ".numbers"}
# Lo que la gente escribe para decir «no hay dato», y los errores de fórmula de Excel
EMPTY_MARKS = ["-", "--", "s/i", "S/I", "s/d", "S/D", "n/a", "N/A", "#N/A", "#N/D", "null", "NULL", "#REF!", "#¡REF!",
               "#DIV/0!", "#¡DIV/0!", "#VALUE!", "#¡VALOR!", "#NAME?", "#¿NOMBRE?"]
DATE_FORMATS = ["%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%y", "%d/%m/%y", "%d.%m.%Y", "%Y/%m/%d", "%m/%d/%Y"]
TIMES = ["", " %H:%M", " %H:%M:%S", "T%H:%M:%S"]
MOSTLY = 0.95   # desde esta proporción, los valores que no calzan se tratan como errores de digitación

CODE = r"\b(cod|codigo|sku|folio|id|nro|numero|n|factura|boleta|documento|doc|orden|oc|guia|lote|serie|patente|cuenta)\b"
MONEY = r"\b(monto|total|neto|bruto|venta|ventas|valor|costo|precio|iva|pago|abono|saldo|deuda|ingreso|gasto|sueldo|" \
        r"liquido|descuento|comision|utilidad|margen)"
QUANTITY = r"\b(cantidad|cant|unidades|kilos|kg|litros|cajas|horas|stock|existencia)"
UNIT_VALUE = r"\b(unitario|unit|precio|tasa|pct|porcentaje|margen|promedio|saldo|stock|existencia)"
PEOPLE_TABLE = r"trabajador|empleado|personal|dotacion|remunerac|sueldo|paciente|alumno|contacto|vendedor|persona|nomina"
CANCELLED = r"anulad|nula\b|nulo\b|cancelad|rechazad|devuelt|devolucion|nota de credito"


@dataclass
class Column:
    source: str                    # encabezado en la planilla
    name: str                      # nombre en la base
    kind: str                      # tipo de carga.yml: texto, entero, decimal, fecha, fecha_hora, mes, booleano, rut
    action: str = "cargar"         # cargar | código | no cargar
    group: str = ""                # qué dato personal es, para que el código sea el mismo en todas las tablas
    optional: bool = True
    fmt: str = ""                  # formato de fecha cuando viene como texto
    decimal: str = ""              # separador decimal cuando viene como texto
    examples: str = ""
    note: str = ""
    joins: str = ""
    values: set = field(default_factory=set, repr=False)
    unique: bool = False


@dataclass
class Table:
    pattern: str                   # archivo o patrón (ventas_*.xlsx)
    sheets: list                   # hojas que se juntan; [None] en CSV
    header_rows: dict              # «archivo/hoja» → fila de los títulos
    detected_row: int              # la que se detectó en la primera hoja, antes de corregirla a mano
    csv: dict
    name: str
    columns: list[Column]
    rows: int
    totals: int                    # filas de total que se saltan
    files: list[str]
    note: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return self.pattern, self.sheet_label

    @property
    def sheet_label(self) -> str:
        return SAME_SHEETS if len(self.sheets) > 1 else self.sheets[0] or ""

    @property
    def header_row(self) -> int:
        return next(iter(self.header_rows.values()))

    @property
    def shape(self) -> str:
        return shape(self.pattern)

    @property
    def headers(self) -> set[str]:
        return {c.source for c in self.columns if c.source != SHEET_COLUMN}


SAME_SHEETS = "(todas las iguales)"


def shape(pattern: str) -> str:
    """ventas_2025.xlsx y ventas_*.xlsx son la misma planilla en distintos momentos."""
    return re.sub(r"\d+", "*", pattern)


def likeness(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


# ------------------------------------------------------------------------------------------------ archivos
def csv_options(path: Path) -> dict:
    raw = path.read_bytes()
    try:
        raw.decode("utf-8-sig")
        encoding = "utf-8-sig"
    except UnicodeDecodeError:
        encoding = "cp1252"        # el CSV que guarda Excel en Windows
    lines = [x for x in raw.decode(encoding, "replace").splitlines()[:30] if x.strip()]
    best = max(";,\t|", key=lambda d: (Counter(len(r) for r in csv.reader(lines, delimiter=d) if len(r) > 1)
                                       .most_common(1) or [(0, 0)])[0][1])
    return {"separador": best, "codificacion": encoding}


def find_header(rows: list) -> int | None:
    """Fila (desde 1) del encabezado: la primera casi llena y solo con textos; antes puede haber títulos o logos."""
    counts = [sum(not is_empty(c) for c in r) for r in rows]
    width = max(counts, default=0)
    if width < 2:
        return None
    for i, (row, n) in enumerate(zip(rows, counts), start=1):
        filled = [c for c in row if not is_empty(c)]
        if n >= max(2, 0.6 * width) and all(isinstance(c, str) for c in filled) and any(counts[i:]):
            return i
    return None


def head(path: Path, sheet: str | None, fmt: dict, n: int = 30) -> list:
    rows = []
    for row in raw_rows(path, sheet, fmt):
        rows.append(row)
        if len(rows) >= n:
            break
    return rows


def sources(directory: Path) -> tuple[list[dict], list[str]]:
    """Cada hoja con datos: archivo, hoja, fila del encabezado, encabezados. Y los avisos de lo que no se pudo leer."""
    found, notes, contents = [], [], {}
    for path in sorted(directory.iterdir()):
        ext = path.suffix.lower()
        if path.name.startswith(("~$", ".")) or path.is_dir():
            if path.is_dir():
                notes.append(f"{path.name}/: las subcarpetas no se leen; deja los archivos directo en planillas/")
            continue
        if ext in OLD:
            notes.append(f"{path.name}: ábrelo y guárdalo como «Libro de Excel (.xlsx)»; este formato no se lee")
            continue
        if ext not in EXCEL | TEXT:
            notes.append(f"{path.name}: no es Excel ni CSV; no se usa")
            continue
        digest = hashlib.sha256(path.read_bytes()).digest()
        if digest in contents:
            notes.append(f"{path.name}: es una copia idéntica de {contents[digest]}; no se usa para no sumar dos veces")
            continue
        contents[digest] = path.name
        try:
            fmt = csv_options(path) if ext in TEXT else {}
            sheets = [None]
            if ext in EXCEL:
                wb = load_workbook(path, read_only=True)
                sheets = [ws.title for ws in wb.worksheets]
                wb.close()
            for sheet in sheets:
                rows = head(path, sheet, fmt)
                row = find_header(rows)
                where = path.name + (f", hoja «{sheet}»" if sheet else "")
                if row is None:
                    notes.append(f"{where}: no encontré una tabla (títulos arriba y datos debajo); no se usa")
                    continue
                found.append({"path": path, "sheet": sheet, "row": row, "detected": row, "fmt": fmt,
                              "header": named(rows[row - 1])})
        except Exception as e:  # noqa: BLE001 - un archivo dañado o con clave no debe cortar la revisión
            notes.append(f"{path.name}: no se pudo abrir ({type(e).__name__}); ¿está dañado o tiene clave?")
    return found, notes


def named(cells) -> tuple:
    """Encabezados con nombre, sin importar el orden: lo que hace que dos hojas sean la misma tabla."""
    return tuple(sorted(h for h in header_names(cells) if not h.startswith("(columna ")))


def group(found: list[dict]) -> list[dict]:
    """Junta lo que es la misma tabla partida: hojas iguales de un archivo y archivos iguales (ventas_2024, ventas_2025)."""
    by_shape: dict = {}
    for s in found:
        by_shape.setdefault((shape(s["path"].name), s["header"], str(s["fmt"])), []).append(s)
    out = []
    for (pattern, _, _), members in by_shape.items():
        names = {m["path"].name for m in members}
        out.append({"pattern": pattern if len(names) > 1 else names.pop(), "members": members, "fmt": members[0]["fmt"],
                    "sheets": list(dict.fromkeys(m["sheet"] for m in members))})
    return out


# ------------------------------------------------------------------------------------------------- valores
def number_style(text: str) -> str | None:
    """«,» o «.» según el separador decimal; «?» si no se puede saber; None si no es un número."""
    t = re.sub(r"[\s$%]|CLP|USD|US\$", "", text, flags=re.I)
    t = t[1:-1] if re.fullmatch(r"\(.+\)", t) else t.lstrip("-+")
    if re.fullmatch(r"\d+", t):
        return None if len(t) > 1 and t[0] == "0" else "?"
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        return "mil."              # 1.234: en Chile, mil doscientos treinta y cuatro
    if re.fullmatch(r"\d{1,3}(,\d{3})+", t):
        return "mil,"
    if re.fullmatch(r"(\d+|\d{1,3}(\.\d{3})+),\d+", t):
        return ","
    if re.fullmatch(r"(\d+|\d{1,3}(,\d{3})+)\.\d+", t):
        return "."
    return None


def date_formats(text: str) -> list[str]:
    if not re.match(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}", text):
        return []
    out = []
    for f in DATE_FORMATS:
        for t in TIMES:
            try:
                if 1900 <= datetime.strptime(text, f + t).year <= 2100:
                    out.append(f + t)
            except ValueError:
                pass
    return out


def is_rut(value) -> bool:
    try:
        parse_rut(str(value))
        return True
    except ValueError:
        return False


def infer(values: Counter, code_name: bool) -> dict:
    """Tipo de una columna según todos sus valores. `values` cuenta (tipo de Python, valor)."""
    total = sum(values.values())
    n: Counter = Counter()
    styles: Counter = Counter()
    formats: Counter = Counter()
    ruts = fraction = 0
    for (cls, v), k in values.items():
        if cls is bool:
            n["booleano"] += k
        elif cls is datetime and (v.hour or v.minute or v.second):
            n["fecha_hora"] += k
        elif cls in (datetime, date):
            n["fecha"] += k
        elif cls in (int, float):
            n["numero"] += k
            fraction += k * (cls is float and not v.is_integer())
        else:
            text = str(v).strip()
            if plain(text) in ("si", "no", "s", "n", "verdadero", "falso"):
                n["booleano"] += k
                continue
            if re.search(r"-[\dkK]$", text) and is_rut(text):
                ruts += k
                n["rut"] += k
            elif re.fullmatch(r"(0?[1-9]|1[0-2])[-/](19|20)\d\d", text):
                n["mes"] += k
            elif fs := date_formats(text):
                n["fecha_texto"] += k
                formats.update({f: k for f in fs})
            elif style := number_style(text):
                n["numero"] += k
                styles[style] += k
            else:
                n["texto"] += k
    out = {"kind": "texto", "note": ""}
    dates = n["fecha"] + n["fecha_hora"] + n["fecha_texto"]
    if not total:
        return out
    if n["rut"] >= 0.8 * total:
        return {**out, "kind": "rut"}
    if n["mes"] == total:
        return {**out, "kind": "mes"}
    if n["booleano"] == total:
        return {**out, "kind": "booleano"}
    if dates >= MOSTLY * total:
        fmt = max(formats, key=lambda f: (formats[f], -list(formats).index(f))) if formats else ""
        kind = "fecha_hora" if n["fecha_hora"] or "%H" in fmt else "fecha"
        notes = []
        if dates < total:
            notes.append(bad_values(values, lambda c, v: c in (datetime, date) or bool(date_formats(str(v).strip())),
                                    "fechas"))
        if fmt and formats[fmt] < n["fecha_texto"]:
            notes.append("Hay fechas escritas de distintas formas: déjalas todas iguales en la planilla")
        if fmt.startswith(("%d-%m", "%d/%m")) and formats["%m/%d/%Y"] == formats[fmt]:
            notes.append("Leí las fechas como día/mes: confirma que no sean mes/día")
        return {**out, "kind": kind, "fmt": fmt, "note": ". ".join(notes)}
    if n["numero"] >= MOSTLY * total and not code_name:
        decimal, note = ",", ""
        if styles["."] or (styles["mil,"] and not styles[","]):
            decimal = "."
            if styles[","] or styles["mil."]:
                note = "Mezcla coma y punto decimal: déjalos todos iguales en la planilla"
        elif styles["mil."] and not styles[","]:
            note = "Leí el punto como separador de miles (1.234 = mil doscientos treinta y cuatro)"
        if n["numero"] < total:
            note = bad_values(values, lambda c, v: c in (int, float) or number_style(str(v).strip()), "números")
        kind = "decimal" if fraction or styles[","] or styles["."] else "entero"
        return {**out, "kind": kind, "decimal": decimal if styles else "", "note": note}
    return out


def bad_values(values: Counter, ok, what: str) -> str:
    bad = [str(v) for c, v in values if not ok(c, v)][:3]
    return f"Casi todos son {what}, menos «{'», «'.join(bad)}»: corrígelos en la planilla"


# ---------------------------------------------------------------------------------------- datos personales
def personal(name: str, col: Column, values: Counter, people_table: bool) -> None:
    """Propone qué hacer con los datos personales. Si no hacen falta para responder, no entran a la base."""
    texts = [str(v).strip() for (_, v) in list(values)[:2000]]
    share = lambda rx: sum(bool(re.search(rx, t)) for t in texts) / max(1, len(texts))  # noqa: E731

    def set_(action: str, group_: str, note: str) -> None:
        col.action, col.group, col.note = action, group_, note

    if col.kind == "rut" or re.search(r"\b(rut|run)\b", name):
        bodies = [int(re.sub(r"\D", "", t.split("-")[0]) or 0) for t in texts]
        people = sum(b < 50_000_000 for b in bodies) / max(1, len(bodies))
        if people >= 0.2:
            set_("código", "rut", "RUT de personas: entra como código (P0001). Sirve para contar y cruzar, sin mostrar "
                                  "el RUT")
        else:
            col.note = "RUT de empresas. Si hay personas naturales, cambia a «código»"
    elif re.search(r"correo|e-?mail", name) or share(r"^\S+@\S+\.\w+$") > 0.5:
        set_("no cargar", "correo", "Dato personal que no hace falta para responder")
    elif re.search(r"telefono|celular|\bfono|movil|whatsapp", name):
        set_("no cargar", "telefono", "Dato personal que no hace falta para responder")
    elif re.search(r"direccion|domicilio|\bcalle", name):
        set_("no cargar", "direccion", "Dato personal. La comuna sí sirve y no identifica a nadie")
    elif re.search(r"nacimiento|\bedad\b|estado civil", name):
        set_("no cargar", "nacimiento", "Dato personal que no hace falta para responder")
    elif re.search(r"licencia|diagnostic|enfermedad|sindicat|religion|\bafp\b|isapre|fonasa|discapacidad", name):
        set_("no cargar", "sensible", "Dato sensible según la Ley 21.719")
    elif re.search(r"apellido|trabajador|empleado|vendedor|paciente|alumno|contacto|conductor|chofer|operario", name) \
            and col.kind == "texto" or (re.search(r"\bnombre", name) and people_table):
        set_("código", "nombre", "Nombre de personas: entra como código. Si necesitas verlo en las respuestas, "
                                 "cambia a «cargar»")
    elif re.search(r"cliente|razon social|proveedor", name) and col.kind == "texto" and not re.search(CODE, name):
        col.note = "Si son personas naturales y no empresas, cambia a «código»"
    elif col.kind == "texto" and texts and sum(map(len, texts)) / len(texts) > 60:
        set_("no cargar", "", "Texto libre: puede traer datos personales. Si lo necesitas, revísalo y cambia a «cargar»")


# --------------------------------------------------------------------------------------------------- tablas
def table_name(g: dict, siblings: int) -> str:
    stem = re.sub(r"\(\d+\)|\b(copia|copy|final|version|export|exportacion|reporte|informe)\b", " ",
                  plain(re.sub(r"[_\-.]+", " ", g["members"][0]["path"].stem)))
    stem = re.sub(r"\d+", " ", stem)
    sheet = g["sheets"][0] or ""
    generic = re.fullmatch(r"(hoja|sheet)\s*\d*", plain(sheet)) or len(g["sheets"]) > 1
    if siblings > 1 and sheet and not generic:
        return slug(sheet, "tabla", 30)
    return slug(stem, slug(sheet, "tabla", 30), 30)


def unique_name(name: str, used: set) -> str:
    out, i = name, 2
    while out in used:
        out, i = f"{name}_{i}", i + 1
    used.add(out)
    return out


def read_group(g: dict, name: str) -> Table:
    values: dict[str, Counter] = {}
    seen: Counter = Counter()
    rows = totals = 0
    for m in g["members"]:
        for _, record in read_rows(m["path"], m["sheet"], g["fmt"], m["row"]):
            record.pop(SHEET_COLUMN)
            if is_total_row(tuple(record.values())):
                totals += 1
                continue
            rows += 1
            for column, v in record.items():
                counter = values.setdefault(column, Counter())
                if is_empty(v) or (isinstance(v, str) and v.strip() in EMPTY_MARKS):
                    continue
                counter[type(v), v] += 1
                seen[column] += 1
    people_table = bool(re.search(PEOPLE_TABLE, name)) or any(re.search(r"\bsueldo|\bcargo\b", plain(c)) for c in values)
    columns, used, loose = [], set(), []
    for source, counter in values.items():
        if source.startswith("(columna "):
            if counter:
                loose.append(source.strip("()"))
            continue
        n = plain(re.sub(r"[_\-.°º#/]+", " ", source))
        code = bool(re.search(CODE, n)) and not re.search(MONEY, n)
        t = infer(counter, code)
        col = Column(source, unique_name(slug(source), used), t["kind"], fmt=t.get("fmt", ""),
                     decimal=t.get("decimal", ""), optional=seen[source] < rows)
        note = t["note"]
        personal(n, col, counter, people_table)
        if not counter:
            col.action, note = "no cargar", "Viene vacía"
        distinct = {str(int(v)) if c is float and v.is_integer() else str(v).strip() for c, v in counter}
        if col.kind == "texto" and len(distinct) <= 30:
            odd = [v for v in sorted(distinct) if re.search(CANCELLED, plain(v))]
            if odd:
                note = f"Tiene «{'», «'.join(odd[:3])}»: explica en «Definiciones» si se cuentan en los totales"
        col.note = ". ".join(x for x in (note, col.note) if x)
        # solo montos, fechas y llaves deben venir siempre: así un vacío nuevo se avisa y no pasa como cero
        col.optional = col.optional or not (col.kind.startswith(("fecha", "mes")) or re.search(MONEY, n) or code)
        if col.action == "cargar":
            col.examples = " · ".join(show(v) for _, v in list(counter)[:3])
        if col.kind in ("texto", "rut", "entero"):
            col.values = distinct
        col.unique = rows > 1 and len(distinct) == rows
        columns.append(col)
    if len(g["sheets"]) > 1:
        columns.append(Column(SHEET_COLUMN, unique_name("hoja", used), "texto", optional=False,
                              examples=" · ".join(g["sheets"][:3]), note="Nombre de la hoja de donde salió cada fila"))
    notes = [f"Se saltan {totals} filas de total"] if totals else []
    if loose:
        notes.append(f"La {loose[0]} tiene datos pero no título: ponle uno si la necesitas")
    first = g["members"][0]
    return Table(g["pattern"], g["sheets"], {f"{m['path'].name}/{m['sheet'] or ''}": m["row"] for m in g["members"]},
                 first["detected"], g["fmt"], name, columns, rows, totals,
                 list(dict.fromkeys(m["path"].name for m in g["members"])), ". ".join(notes))


def show(v) -> str:
    if isinstance(v, datetime):
        return v.strftime("%d-%m-%Y %H:%M" if v.hour or v.minute else "%d-%m-%Y")
    if isinstance(v, float):
        return f"{v:.10g}".replace(".", ",")
    return " ".join(str(v).split())[:40]


GENERIC = {"id", "codigo", "cod", "n", "numero", "nro", "folio", "de", "nombre", "rut", "tipo", "fecha"}


def stems(*names: str) -> set[str]:
    """Raíces para comparar nombres: cuartel = cuarteles, cliente = clientes, producto = productos."""
    return {re.sub(r"[aeo]$", "", re.sub(r"e?s$", "", w)) for n in names for w in n.split("_") if w not in GENERIC}


def find_joins(tables: list[Table]) -> None:
    """Columnas que calzan con la llave de otra tabla: casi todos sus valores están ahí y los nombres se parecen."""
    keys = [(j, t, c) for j, t in enumerate(tables) for c in t.columns
            if c.unique and len(c.values) > 1 and c.action != "no cargar"]
    for i, t in enumerate(tables):
        for c in t.columns:
            if c.action == "no cargar" or len(c.values) < 2 or c.kind not in ("texto", "rut", "entero"):
                continue
            best = None
            for j, other, key in keys:
                if other is t or key.kind != c.kind or key.action != c.action:
                    continue
                to_table = bool(stems(c.name) & stems(other.name))            # «cliente» → clientes.codigo
                same = bool(stems(c.name) & stems(key.name)) or (c.kind == "rut" and key.kind == "rut")
                if not (to_table or same):
                    continue
                if c.unique and t.rows >= other.rows and not (to_table or j < i):
                    continue      # uno a uno: basta con anotarlo en una de las dos
                inside = len(c.values & key.values) / len(c.values)
                if inside >= 0.8 and (best is None or (to_table, inside) > best[0]):
                    best = ((to_table, inside), other, key)
            if best:
                _, other, key = best
                c.joins = f"{other.name}.{key.name}"
                missing = len(c.values - key.values)
                if missing:
                    c.note = ". ".join(x for x in (c.note, f"{missing} valores no están en {other.name}") if x)


def similar(tables: list[Table]) -> None:
    """Avisa cuando dos tablas parecen la misma con algún título distinto (un mes al que le agregaron una columna)."""
    for i, t in enumerate(tables):
        for other in tables[:i]:
            if t.shape == other.shape and 0.6 <= likeness(t.headers, other.headers):
                odd = sorted(t.headers ^ other.headers)[:3]
                t.note = ". ".join(x for x in (t.note, f"Se parece a {other.name}, pero cambian los títulos "
                                   f"«{'», «'.join(odd)}». Si es lo mismo, déjalos iguales para que se junten") if x)


def analyze(directory: Path, fixed_rows: list | None = None) -> tuple[list[Table], list[str]]:
    """fixed_rows: [(archivo, hoja, fila)] donde la persona corrigió la fila de los títulos en la ficha."""
    found, notes = sources(directory)
    for s in found:
        for pattern, sheet, row in fixed_rows or []:
            if shape(s["path"].name) == shape(pattern) and sheet in (s["sheet"] or "", SAME_SHEETS):
                rows = head(s["path"], s["sheet"], s["fmt"], row)
                if len(rows) == row:
                    s["row"], s["header"] = row, named(rows[-1])
    groups = group(found)
    per_file = Counter(g["pattern"] for g in groups)
    tables, used = [], set()
    for g in groups:
        tables.append(read_group(g, unique_name(table_name(g, per_file[g["pattern"]]), used)))
    notes += [f"{t.pattern}: tiene títulos, pero ninguna fila; no se usa" for t in tables if not t.rows]
    tables = [t for t in tables if t.rows]
    find_joins(tables)
    similar(tables)
    return tables, notes
