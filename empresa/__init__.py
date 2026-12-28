"""Asistente para cargar los datos de una empresa propia (docs/DATOS_PROPIOS.md). Se usa con ./empresa.sh."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Palabras que PostgreSQL no acepta como nombre sin comillas
SQL_WORDS = set("""all analyse analyze and any array as asc asymmetric both case cast check collate column constraint
create current_date current_role current_time current_timestamp current_user default deferrable desc distinct do else end
except false fetch for foreign from grant group having in initially intersect into lateral leading limit localtime
localtimestamp not null offset on only or order placing primary references returning select session_user some symmetric
table then to trailing true union unique user using variadic when where window with""".split())
RESERVED_COMPANIES = {"censo", "fruticola", "rag", "public", "information_schema", "raw", "huggingface", "respaldos",
                      "openwebui"}


def plain(text) -> str:
    """Minúsculas y sin tildes, para comparar."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return " ".join(text.lower().split())


def slug(text, fallback: str = "columna", limit: int = 40) -> str:
    """Nombre apto para la base: «N° Factura» → n_factura."""
    text = re.sub(r"\baño", "anio", str(text).replace("%", " pct "), flags=re.I)
    s = re.sub(r"[^a-z0-9]+", "_", plain(text)).strip("_")
    s = re.sub(r"^(\d)", r"n_\1", s)[:limit].strip("_") or fallback
    return s + "_" if s in SQL_WORDS or s.startswith("pg_") else s


class CompanyError(Exception):
    """Algo que la persona debe corregir; el mensaje se muestra tal cual."""


def data_dir(company: str) -> Path:
    return ROOT / "data" / company


def sheets_dir(company: str) -> Path:
    return data_dir(company) / "planillas"


def form_path(company: str) -> Path:
    return data_dir(company) / "ficha.xlsx"


def domain_dir(company: str) -> Path:
    return ROOT / "dominios" / company


def check_company(company: str) -> str:
    if company != slug(company) or company in RESERVED_COMPANIES:
        raise CompanyError(f"«{company}» no sirve como nombre corto de empresa.")
    if not sheets_dir(company).is_dir():
        known = sorted(p.parent.name for p in (ROOT / "data").glob("*/planillas") if p.parent.name != "fruticola")
        raise CompanyError(f"No existe la empresa «{company}»."
                           + (f" Las que hay: {', '.join(known)}." if known else "")
                           + ' Para crearla: ./empresa.sh crear "Nombre de la empresa"')
    return company
