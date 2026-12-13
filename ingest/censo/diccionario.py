"""Lectura del diccionario de variables del Censo 2024 (INE, xlsx).

El diccionario trae, por cada variable, sus códigos, etiquetas, universo y el
conteo oficial de cada categoría. De aquí salen las tablas `censo.variables`,
`censo.catalogo` y los territorios, y los conteos que usa la validación.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

# Hojas del xlsx → tabla del esquema censo
SHEETS = {"viviendas": "tabla_viviendas", "hogares": "tabla_hogares", "personas": "tabla_personas"}

# Variables de CANTIDAD: los códigos especiales (-99 no respuesta, -66 anonimizado)
# se cargan como NULL para que AVG/SUM no los mezclen con valores reales.
# En el resto (categóricas) se conservan como código con su etiqueta en el catálogo.
QUANTITY_VARS = {
    "viviendas": {"cant_per", "cant_hog", "p11a_num_personas", "p11c_num_hogar"},
    "hogares": set(),
    "personas": {
        "edad", "escolaridad",
        "p46a_tot_hijs_nac", "p46b_hijas_nac", "p46c_hijos_nac",
        "p47a_tot_hijs_sobrev", "p47b_hijas_sobrev", "p47c_hijos_sobrev",
        "p48_anio_nac_uh",
    },
}
KEY_VARS = {"id_vivienda", "id_hogar", "id_persona"}
TERRITORY_VARS = {"region", "provincia", "comuna"}
TEXT_VARS = {"cod_caenes"}  # códigos con letras (CAENES A–U)

SPECIAL_CODES = {"-99": "No respuesta", "-66": "Valor suprimido por anonimización", "NA": "No aplica"}


def clean(value) -> str | None:
    """Quita espacios raros del xlsx (\\xa0, \\u200b, saltos de línea) y normaliza."""
    if value is None:
        return None
    s = str(value).replace("​", "").replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s or None


@dataclass
class Category:
    code: str  # '1', '-99', 'NA', 'A' o un rango '0:85'
    label: str
    count: int | None
    is_range: bool


@dataclass
class Variable:
    table: str
    name: str
    description: str
    universe: str | None
    value_range: str | None
    kind: str  # llave | territorio | cantidad | categorica
    categories: list[Category] = field(default_factory=list)


def _kind(table: str, name: str) -> str:
    if name in KEY_VARS:
        return "llave"
    if name in TERRITORY_VARS:
        return "territorio"
    if name in QUANTITY_VARS[table]:
        return "cantidad"
    return "categorica"


def read_variables(xlsx: Path) -> dict[str, dict[str, Variable]]:
    """{tabla: {variable: Variable}} en el orden del diccionario."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    out: dict[str, dict[str, Variable]] = {}
    for table, sheet in SHEETS.items():
        variables: dict[str, Variable] = {}
        for row in wb[sheet].iter_rows(min_row=2, values_only=True):
            name = clean(row[1])
            if not name:
                continue
            var = variables.get(name)
            if var is None:
                var = variables[name] = Variable(
                    table=table, name=name,
                    description=clean(row[2]) or name,
                    universe=clean(row[6]),
                    value_range=clean(row[5]),
                    kind=_kind(table, name),
                )
            code = clean(row[3])
            if code is None:
                continue
            is_range = bool(re.fullmatch(r"-?\d+:-?\d+", code))
            label = clean(row[4]) or SPECIAL_CODES.get(code, "Válidos" if is_range else code)
            count = row[7] if isinstance(row[7], int) else None
            var.categories.append(Category(code, label, count, is_range))
        out[table] = variables
    return out


def read_territories(xlsx: Path) -> dict[str, list[tuple]]:
    """Regiones, provincias, comunas y códigos territoriales específicos (países, etc.)."""
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    res: dict[str, list[tuple]] = {"region": [], "provincia": [], "comuna": [], "especifico": []}
    for row in wb["codigos_territoriales"].iter_rows(min_row=2, values_only=True):
        if row[0] is None:
            continue
        level = clean(row[1]).lower()
        code, name = int(row[0]), clean(row[2])
        if level == "región":
            res["region"].append((code, name))
        elif level == "provincia":
            res["provincia"].append((code, name, code // 10))
        elif level == "comuna":
            res["comuna"].append((code, name, code // 100, code // 1000))
    for row in wb["cod_territoriales_especificos"].iter_rows(min_row=2, values_only=True):
        if row[0] is not None:
            res["especifico"].append((int(row[0]), clean(row[1])))
    return res
