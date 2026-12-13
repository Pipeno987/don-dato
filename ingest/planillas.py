"""Carga planillas Excel o CSV (exportadas del ERP de un cliente) en el esquema de su dominio.

Lee dominios/<dominio>/carga.yml, que dice qué archivo y qué columna van a cada tabla y columna, y cómo leer
cada valor (fechas dd-mm-aaaa, coma decimal, RUT con dígito verificador, Sí/No…).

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
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml
from openpyxl import load_workbook

from ingest.censo.cargar import ROOT, pg_connect

MAX_ERRORS = 30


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
    text = str(raw).strip().replace(" ", "")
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
    empty = raw is None or (isinstance(raw, str) and raw.strip() == "")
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
        value = str(raw).strip()
    elif kind in ("entero", "decimal"):
        number = parse_number(raw, fmt["decimal"])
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
            value = datetime.strptime(str(raw).strip(), fmt["fecha"]).date()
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


def read_rows(path: Path, sheet: str | None, fmt: dict):
    """Entrega (número de fila, {encabezado: valor}) de un Excel o un CSV."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb[sheet] if sheet else wb.active
        rows = ws.iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else "" for h in next(rows)]
        for i, row in enumerate(rows, start=2):
            if all(v is None for v in row):
                continue
            yield i, dict(zip(header, row))
        wb.close()
    else:
        with path.open(encoding=fmt.get("codificacion", "utf-8-sig"), newline="") as f:
            reader = csv.reader(f, delimiter=fmt.get("separador", ";"))
            header = [h.strip() for h in next(reader)]
            for i, row in enumerate(reader, start=2):
                if not any(c.strip() for c in row):
                    continue
                yield i, dict(zip(header, row))


def read_table(entry: dict, base: Path, fmt: dict, lookups: dict, errors: list) -> list[tuple]:
    files = sorted(base.glob(entry["archivo"]))
    if not files:
        errors.append((entry["archivo"], "-", "-", "-", "no se encontró el archivo"))
        return []
    cols = entry["columnas"]
    out = []
    for path in files:
        missing_checked = False
        for line, record in read_rows(path, entry.get("hoja"), fmt):
            if not missing_checked:
                missing = [s["de"] for s in cols.values() if s["de"] not in record]
                if missing:
                    errors.append((path.name, 1, ", ".join(missing), "-", "faltan columnas en el encabezado"))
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
