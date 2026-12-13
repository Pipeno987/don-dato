"""Descarga en Excel de las respuestas con números.

Cuando una respuesta SQL trae varias filas, el chat muestra un enlace /descargas/<id>. El enlace no guarda datos:
guarda la consulta, las áreas del usuario y quién la pidió (un JSON en EXPORT_DIR que se borra a las EXPORT_HORAS).
Al abrirlo:

  1. La puerta web (nginx) manda /descargas/ al asistente; el resto va a Open WebUI.
  2. El asistente le pregunta a Open WebUI de quién es la sesión del navegador (cookie «token»). Solo descarga
     quien hizo la pregunta.
  3. La consulta se vuelve a correr con el rol de solo lectura y las mismas áreas (seguridad por fila y columnas
     ocultas incluidas), hasta EXPORT_MAX_FILAS filas, y el Excel se arma en memoria: no queda copia en el disco.
  4. La descarga se anota en el registro de uso (quién, qué SQL, cuántas filas; no los datos).

El modelo no participa: no lee las filas del Excel ni escribe nada nuevo.
"""

from __future__ import annotations

import io
import json
import os
import re
import secrets
import tempfile
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from asistente.sql import reader_conn

HOURS = float(os.getenv("EXPORT_HORAS", "24"))
MAX_ROWS = int(os.getenv("EXPORT_MAX_FILAS", "100000"))
OPENWEBUI_URL = os.getenv("OPENWEBUI_URL", "http://open-webui:8080").rstrip("/")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")  # secrets.token_urlsafe(16)
try:
    TZ = ZoneInfo(os.getenv("ZONA_HORARIA", "America/Santiago"))
except Exception:  # noqa: BLE001  (sin base de zonas horarias)
    TZ = timezone.utc


def directory() -> Path:
    d = Path(os.getenv("EXPORT_DIR", "/exportaciones"))
    if not (d.is_dir() and os.access(d, os.W_OK)):  # uso local fuera de Docker
        d = Path(tempfile.gettempdir()) / "asistente-exportaciones"
        d.mkdir(mode=0o700, exist_ok=True)
    return d


# ----------------------------------------------------------------------------- enlaces pendientes
def cleanup(d: Path) -> None:
    limit = time.time() - HOURS * 3600
    for f in d.glob("*.json"):
        try:
            if f.stat().st_mtime < limit:
                f.unlink()
        except OSError:
            pass


def create(user_id: str, domain_key: str, question: str, sql: str, areas: list[str] | None) -> str:
    d = directory()
    cleanup(d)
    eid = secrets.token_urlsafe(16)
    tmp = d / f".{eid}.tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump({"usuario": user_id, "dominio": domain_key, "pregunta": question, "sql": sql, "areas": areas,
                   "creado": time.time()}, f, ensure_ascii=False)
    tmp.rename(d / f"{eid}.json")
    return eid


def load(eid: str) -> dict | None:
    if not ID_RE.match(eid or ""):
        return None
    f = directory() / f"{eid}.json"
    try:
        spec = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if time.time() - spec.get("creado", 0) > HOURS * 3600:
        f.unlink(missing_ok=True)
        return None
    return spec


def link_markdown(eid: str, rows: int, truncated: bool, shown: int) -> str:
    what = "todas las filas" if truncated or rows > shown else f"las {rows} filas"
    hours = f"{HOURS:g} horas" if HOURS != 1 else "1 hora"
    return (f"\n\n📥 [Descargar {what} en Excel](/descargas/{eid}) "
            f"_(el enlace sirve {hours} y solo con tu usuario)_")


# ----------------------------------------------------------------------------- sesión de Open WebUI
def session_user(authorization: str | None, cookie_token: str | None) -> dict | None:
    """Usuario dueño de la sesión del navegador (cookie «token») o del token Bearer, según Open WebUI."""
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    token = token or cookie_token
    if not token:
        return None
    try:
        r = httpx.get(f"{OPENWEBUI_URL}/api/v1/auths/", headers={"Authorization": f"Bearer {token}"}, timeout=10)
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    user = r.json()
    return user if user.get("id") and user.get("role") in ("user", "admin") else None


# ----------------------------------------------------------------------------- datos y planilla
def fetch(sql: str, areas: list[str] | None) -> tuple[list[str], list[tuple], bool]:
    with reader_conn(areas) as conn, conn.cursor() as cur:
        cur.execute(sql)
        cols = [d.name for d in cur.description or []]
        rows = cur.fetchmany(MAX_ROWS + 1)
    return cols, rows[:MAX_ROWS], len(rows) > MAX_ROWS


def safe_text(ws, text: str):
    text = ILLEGAL_CHARACTERS_RE.sub("", text)
    if text.startswith("="):  # openpyxl lo guardaría como fórmula: se fuerza texto
        c = WriteOnlyCell(ws, value=text)
        c.data_type = "s"
        return c
    return text


def dated(ws, v, fmt: str):
    c = WriteOnlyCell(ws, value=v)
    c.number_format = fmt
    return c


def cell(ws, v):
    if v is None or isinstance(v, (bool, int, float, Decimal, timedelta)):
        return v
    if isinstance(v, datetime):  # Excel no maneja zonas horarias: se pasa a la hora local
        return dated(ws, v.astimezone(TZ).replace(tzinfo=None) if v.tzinfo else v, "dd-mm-yyyy hh:mm")
    if isinstance(v, date):
        return dated(ws, v, "dd-mm-yyyy")
    if isinstance(v, dtime):
        return v.replace(tzinfo=None)
    if isinstance(v, str):
        return safe_text(ws, v)
    return safe_text(ws, str(v))


def width(values) -> float:
    longest = max((len(str(v)) for v in values if v is not None), default=8)
    return min(max(longest + 2, 8), 50)


def workbook(cols: list[str], rows: list[tuple], truncated: bool, *, question: str, sql: str,
             company: str) -> bytes:
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Datos")
    sample = rows[:500]
    for i, name in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = width([name] + [r[i - 1] for r in sample])
    ws.freeze_panes = "A2"
    if cols:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(rows) + 1}"
    bold = Font(bold=True)
    header = []
    for name in cols:
        c = WriteOnlyCell(ws, value=ILLEGAL_CHARACTERS_RE.sub("", name))
        c.font = bold
        header.append(c)
    ws.append(header)
    for r in rows:
        ws.append([cell(ws, v) for v in r])

    info = wb.create_sheet("Consulta")
    info.column_dimensions["A"].width = 16
    info.column_dimensions["B"].width = 100
    top = Alignment(wrap_text=True, vertical="top")

    def line(label: str, value) -> None:
        a = WriteOnlyCell(info, value=label)
        a.font = bold
        a.alignment = top
        b = WriteOnlyCell(info, value=value)
        if isinstance(value, str):
            b.value = ILLEGAL_CHARACTERS_RE.sub("", value)
            b.data_type = "s"
        b.alignment = top
        info.append([a, b])

    line("Pregunta", question)
    line("Empresa", company)
    line("Extraído el", datetime.now(TZ).strftime("%d-%m-%Y %H:%M"))
    line("Filas", len(rows))
    if truncated:
        limit = f"{MAX_ROWS:,}".replace(",", ".")
        line("Aviso", f"Se alcanzó el máximo de {limit} filas por archivo: faltan filas. Acota la pregunta "
                      "(por ejemplo, por fecha) y vuelve a descargar.")
    line("Permisos", "Los datos salen con los permisos de tu usuario al momento de la pregunta.")
    line("Consulta SQL", sql)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def filename(domain_key: str) -> str:
    return f"{domain_key}_{datetime.now(TZ).strftime('%Y-%m-%d_%H%M')}.xlsx"
