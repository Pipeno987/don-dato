"""Carga planillas Excel o CSV (exportadas del ERP de un cliente) en el esquema de su dominio.

Lee dominios/<dominio>/carga.yml, que dice qué archivo y qué columna van a cada tabla y columna, y cómo leer
cada valor (fechas dd-mm-aaaa, coma decimal, RUT con dígito verificador, Sí/No…). Para una empresa nueva,
carga.yml lo escribe `empresa.sh` a partir de sus planillas (docs/DATOS_PROPIOS.md).

  1. Lee y valida todo antes de tocar la base. Si hay errores, los informa (archivo, fila, columna, valor y
     motivo) y no carga nada.
  2. En una sola transacción: recrea el esquema (esquema.sql), carga las tablas en orden con COPY, aplica los
     permisos del dominio (dominio.yml) y hace ANALYZE. Si algo falla, la base queda como estaba.

Uso:  uv run python -m ingest.planillas fruticola [--directorio RUTA] [--solo-validar]
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import warnings
import time
from datetime import date, datetime, time as clock
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml
from openpyxl import load_workbook

from ingest.censo.cargar import ROOT, pg_connect

MAX_ERRORS = 30
SHEET_COLUMN = "(hoja)"   # «columna» con el nombre de la hoja, para juntar hojas iguales (Enero, Febrero…)
TOTAL_ROW = re.compile(r"(sub)?\s*total(es)?\b|suma\b", re.I)


class LoadError(Exception):
    pass


def rut_dv(body: int) -> str:
    total, factor = 0, 2
    for d in reversed(str(body)):
        total += int(d) * factor
        factor = 2 if factor == 7 else factor + 1
    r = 11 - total % 11
    return "0" if r == 11 else "K" if r == 10 else str(r)


def parse_rut(text: str) -> str:
    clean = re.sub(r"[.\s]", "", text).upper()
    m = re.fullmatch(r"(\d{6,9})-?([\dK])", clean)
    if not m:
        raise ValueError("RUT con formato inválido")
    body, dv = int(m.group(1)), m.group(2)
    if rut_dv(body) != dv:
        raise ValueError("dígito verificador incorrecto")
    return f"{body}-{dv}"


def parse_number(raw, decimal_sep: str) -> Decimal:
    if isinstance(raw, (int, float)):
        return Decimal(str(raw))
    text = re.sub(r"[\s$%]|CLP|USD|US\$", "", str(raw), flags=re.I)
    if re.fullmatch(r"\(.+\)", text):   # (1.234): negativo en contabilidad
        text = "-" + text[1:-1]
    if decimal_sep == ",":
        text = text.replace(".", "").replace(",", ".")
    else:
        text = text.replace(",", "")
    try:
        return Decimal(text)
    except InvalidOperation as e:
        raise ValueError("no es un número") from e


def convert(raw, spec: dict, fmt: dict, lookups: dict):
    """Convierte un valor de la planilla según la especificación de la columna. Devuelve None si queda vacío."""
    empty = raw is None or (isinstance(raw, str) and (raw.strip() == "" or raw.strip() in fmt.get("vacios", ())))
    if empty:
        if spec.get("opcional"):
            return None
        raise ValueError("vacío")
    kind = spec.get("tipo", "texto")
    if "valores" in spec:
        key = str(raw).strip()
        if key not in spec["valores"]:
            raise ValueError(f"valor no reconocido (se esperaba {', '.join(map(str, spec['valores']))})")
        raw = spec["valores"][key]
    if kind == "texto":
        value = str(int(raw)) if isinstance(raw, float) and raw.is_integer() else str(raw).strip()
    elif kind == "codigo":
        # El dato personal no entra a la base: se cambia por un código, el mismo en todas las tablas (P0001, P0002…)
        key = re.sub(r"[.\s-]", "", str(raw)).casefold().lstrip("0")
        codes = lookups.setdefault(("codigo", spec.get("grupo", "")), {})
        value = codes.setdefault(key, f"{spec.get('prefijo', 'P')}{len(codes) + 1:04d}")
    elif kind in ("entero", "decimal"):
        number = parse_number(raw, spec.get("decimal", fmt["decimal"]))
        if kind == "entero":
            if number != number.to_integral_value():
                raise ValueError("se esperaba un entero")
            number = int(number)
        if "min" in spec and number < Decimal(str(spec["min"])):
            raise ValueError(f"menor que el mínimo ({spec['min']})")
        if "max" in spec and number > Decimal(str(spec["max"])):
            raise ValueError(f"mayor que el máximo ({spec['max']})")
        value = number
    elif kind == "fecha":
        if isinstance(raw, datetime):
            value = raw.date()
        elif isinstance(raw, date):
            value = raw
        else:
            value = datetime.strptime(str(raw).strip(), spec.get("formato", fmt["fecha"])).date()
    elif kind == "fecha_hora":
        if isinstance(raw, datetime):
            value = raw
        elif isinstance(raw, date):
            value = datetime.combine(raw, clock())
        else:
            value = datetime.strptime(str(raw).strip(), spec.get("formato", fmt["fecha"]))
    elif kind == "mes":
        if isinstance(raw, (datetime, date)):
            value = date(raw.year, raw.month, 1)
        else:
            m = re.fullmatch(r"(\d{1,2})[-/](\d{4})", str(raw).strip())
            if not m:
                raise ValueError("mes con formato inválido (se esperaba mm-aaaa)")
            value = date(int(m.group(2)), int(m.group(1)), 1)
    elif kind == "rut":
        value = parse_rut(str(raw))
    elif kind == "booleano":
        text = str(raw).strip().lower()
        if text in ("sí", "si", "s", "true", "1", "verdadero"):
            value = True
        elif text in ("no", "n", "false", "0", "falso"):
            value = False
        else:
            raise ValueError("se esperaba Sí o No")
    else:
        raise LoadError(f"tipo desconocido en carga.yml: {kind}")
    if "buscar" in spec:
        table = lookups.get(spec["buscar"]["tabla"])
        if table is None:
            raise LoadError(f"'buscar' usa la tabla {spec['buscar']['tabla']}, que debe cargarse antes")
        if value not in table:
            raise ValueError(f"no existe en {spec['buscar']['tabla']}")
        value = table[value]
    return value


def header_names(cells) -> list[str]:
    """Encabezados limpios y sin repetir: «Monto», «Monto (2)»; los que vienen en blanco, «(columna 5)»."""
    seen, out = {}, []
    for i, cell in enumerate(cells, start=1):
        name = " ".join(str(cell).split()) if cell is not None else ""
        name = name or f"(columna {i})"
        seen[name] = seen.get(name, 0) + 1
        out.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    return out


def is_empty(cell) -> bool:
    return cell is None or (isinstance(cell, str) and not cell.strip())


def is_total_row(row) -> bool:
    """Fila de «Total» al final o entre medio: sumarla duplicaría las cifras."""
    filled = [c for c in row if not is_empty(c)]
    return bool(filled) and isinstance(filled[0], str) and bool(TOTAL_ROW.match(filled[0].strip())) \
        and len(filled) <= len(row) / 2 + 1


def raw_rows(path: Path, sheet: str | None, fmt: dict):
    """Filas tal como vienen, desde la primera del archivo."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")   # avisos de openpyxl por estilos o listas desplegables
            wb = load_workbook(path, read_only=True, data_only=True)
            if sheet and sheet not in wb.sheetnames:
                raise ValueError(f"no tiene la hoja «{sheet}»")
            ws = wb[sheet] if sheet else wb.active
            ws.reset_dimensions()             # algunos ERP escriben mal el tamaño de la hoja
            yield from ws.iter_rows(values_only=True)
            wb.close()
    else:
        with path.open(encoding=fmt.get("codificacion", "utf-8-sig"), newline="") as f:
            yield from csv.reader(f, delimiter=fmt.get("separador", ";"))


def read_rows(path: Path, sheet: str | None, fmt: dict, header_row: int = 1, skip_totals: bool = False):
    """Entrega (número de fila, {encabezado: valor}) de un Excel o un CSV."""
    header = None
    for i, row in enumerate(raw_rows(path, sheet, fmt), start=1):
        if i < header_row:
            continue
        if header is None:
            header = header_names(row)
            continue
        row = list(row) + [None] * (len(header) - len(row))   # las celdas vacías del final pueden no venir
        if all(is_empty(c) for c in row) or (skip_totals and is_total_row(row[:len(header)])):
            continue
        yield i, {**dict(zip(header, row)), SHEET_COLUMN: sheet}


def sheets_of(path: Path, wanted) -> list:
    """`hoja` puede ser una lista: se leen las que tenga cada archivo (el año en curso trae menos meses)."""
    if not isinstance(wanted, list):
        return [wanted]
    wb = load_workbook(path, read_only=True)
    names = wb.sheetnames
    wb.close()
    return [s for s in wanted if s in names]


def guarded(rows, path: Path, sheet: str | None, errors: list):
    """Si el archivo no se puede leer, lo anota como error en vez de cortar la revisión."""
    try:
        yield from rows
    except (OSError, ValueError, KeyError, csv.Error) as e:
        errors.append((path.name, "-", sheet or "-", "-", f"no se pudo leer: {e}"))


def read_table(entry: dict, base: Path, fmt: dict, lookups: dict, errors: list) -> list[tuple]:
    if isinstance(entry["archivo"], list):      # nombres exactos; si es un texto, puede ser un patrón (cosecha_*.csv)
        files = [base / name for name in entry["archivo"]]
    else:
        files = sorted(base.glob(entry["archivo"])) or [base / entry["archivo"]]
    missing_files = [p.name for p in files if not p.is_file()]
    if missing_files:
        errors += [(name, "-", "-", "-", "no se encontró el archivo") for name in missing_files]
        return []
    cols = entry["columnas"]
    fmt = {**fmt, **entry.get("csv", {})}
    out = []
    for path, sheet in [(p, s) for p in files for s in sheets_of(p, entry.get("hoja"))]:
        missing_checked = False
        first = entry.get("fila_encabezado", 1)     # un número, o uno por hoja: {«archivo/hoja»: fila}
        if isinstance(first, dict):
            first = first.get(f"{path.name}/{sheet or ''}", 1)
        rows = read_rows(path, sheet, fmt, first, entry.get("omitir_totales", False))
        for line, record in guarded(rows, path, sheet, errors):
            if not missing_checked:
                missing = [s["de"] for s in cols.values() if s["de"] not in record]
                if missing:
                    errors.append((path.name, first, ", ".join(missing), "-", "faltan columnas en el encabezado"))
                    break
                missing_checked = True
            row = []
            for col, spec in cols.items():
                raw = record.get(spec["de"])
                try:
                    row.append(convert(raw, spec, fmt, lookups))
                except ValueError as e:
                    errors.append((path.name, line, spec["de"], raw, str(e)))
                    row = None
                    break
            if row is not None:
                out.append(tuple(row))
            if len(errors) >= MAX_ERRORS:
                return out
    return out


def load(domain: str, directory: Path | None, validate_only: bool) -> int:
    from dominios.permisos import apply as apply_permissions

    ddir = ROOT / "dominios" / domain
    spec = yaml.safe_load((ddir / "carga.yml").read_text(encoding="utf-8"))
    base = directory or (ROOT / spec["directorio"])
    fmt = spec["csv"]
    schema = spec["esquema"]
    t0 = time.time()
    data, lookups, errors = {}, {}, []
    for entry in spec["tablas"]:
        rows = read_table(entry, base, fmt, lookups, errors)
        data[entry["tabla"]] = rows
        print(f"  {entry['tabla']:20s} {len(rows):>8,} filas leídas")
        cols = list(entry["columnas"])
        # tablas que otras usan con 'buscar'
        for other in spec["tablas"]:
            for s in other["columnas"].values():
                b = s.get("buscar")
                if b and b["tabla"] == entry["tabla"]:
                    i, j = cols.index(b["por"]), cols.index(b["devuelve"])
                    lookups[entry["tabla"]] = {r[i]: r[j] for r in rows}
        if len(errors) >= MAX_ERRORS:
            break
    if errors:
        print(f"\n{len(errors)} error(es){' (se muestran los primeros)' if len(errors) >= MAX_ERRORS else ''}; no se cargó nada:")
        for f, line, col, val, why in errors:
            print(f"  {f} fila {line}, columna «{col}», valor «{val}»: {why}")
        return 1
    print(f"Validación OK en {time.time() - t0:.1f} s")
    if validate_only:
        return 0
    with pg_connect() as conn:
        conn.autocommit = False
        try:
            conn.execute((ddir / spec["ddl"]).read_text(encoding="utf-8"))
            for entry in spec["tablas"]:
                cols = list(entry["columnas"])
                with conn.cursor().copy(f"COPY {schema}.{entry['tabla']} ({', '.join(cols)}) FROM STDIN") as cp:
                    for row in data[entry["tabla"]]:
                        cp.write_row(row)
            apply_permissions(conn, domain)
            conn.commit()
        except Exception as e:
            conn.rollback()
            print(f"La base rechazó la carga y quedó como estaba: {e}")
            return 1
        conn.autocommit = True
        conn.execute(f"ANALYZE")
    print(f"Esquema {schema} cargado en {time.time() - t0:.1f} s")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dominio")
    ap.add_argument("--directorio", type=Path)
    ap.add_argument("--solo-validar", action="store_true")
    a = ap.parse_args()
    try:
        return load(a.dominio, a.directorio, a.solo_validar)
    except LoadError as e:
        print(f"Error en carga.yml: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
