"""Configuración de cada dominio (cliente): dominios/<nombre>/dominio.yml.

Un dominio es una empresa con sus datos: su esquema en PostgreSQL, su capa semántica, sus documentos y sus
permisos por grupo. El asistente sirve los dominios de DOMINIOS (p. ej. "censo,fruticola"), cada uno como un
modelo distinto en Open WebUI.

Un dominio puede tener variantes: con DOMINIO_VARIANTE=solo_reales, lo que diga dominio.solo_reales.yml reemplaza a
dominio.yml (la usa la demo del censo, para no mezclar los reclamos ficticios del piloto con datos reales).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Domain:
    key: str
    name: str
    schema: str
    model_id: str
    model_name: str
    description: str
    data_description: str
    docs_description: str
    context: str                                   # "censo" (contexto B de la Fase 2) o "generico"
    areas: dict = field(default_factory=dict)      # grupo → lista de tablas ("todas" = todas)
    doc_groups: dict = field(default_factory=dict)  # grupo → grupos de documentos ("*" = cualquier usuario)
    hidden_columns: dict = field(default_factory=dict)
    source_label: str = ""
    suggestions: tuple = ()
    open_webui: dict = field(default_factory=dict)
    comparisons: str = "periodos, productos, clientes o grupos"            # para el enrutador
    assumption: str = "por ejemplo, qué periodo usó cuando la pregunta no lo dice"
    rephrase_hint: str = "en qué periodo"
    public_names: tuple = ()                                               # no son datos personales
    public_name_columns: dict = field(default_factory=dict)                # tabla → columnas con esos nombres

    @property
    def has_docs(self) -> bool:
        return bool(self.doc_groups)

    @property
    def dir(self) -> Path:
        return ROOT / "dominios" / self.key

    @property
    def restricted(self) -> bool:
        """True si los datos se filtran por área (seguridad por fila según app.areas)."""
        return bool(self.areas)

    def user_areas(self, groups: list[str]) -> list[str]:
        return sorted(g for g in groups if g in self.areas)

    def user_tables(self, groups: list[str], all_tables: list[str]) -> list[str]:
        allowed: set[str] = set()
        for g in self.user_areas(groups):
            allowed |= set(all_tables) if self.areas[g] == "todas" else set(self.areas[g])
        return [t for t in all_tables if t in allowed]

    def user_doc_groups(self, groups: list[str]) -> list[str]:
        out = set(self.doc_groups.get("*", []))
        for g in groups:
            out |= set(self.doc_groups.get(g, []))
        return sorted(out)



def normalize_group(name: str) -> str:
    return re.sub(r"\W+", "_", name.strip().lower()).strip("_")


@lru_cache(maxsize=None)
def load(key: str) -> Domain:
    folder = ROOT / "dominios" / key
    d = yaml.safe_load((folder / "dominio.yml").read_text(encoding="utf-8"))
    variant = os.getenv("DOMINIO_VARIANTE", "").strip()
    if variant and (changes := folder / f"dominio.{variant}.yml").exists():
        d |= yaml.safe_load(changes.read_text(encoding="utf-8"))
    return Domain(
        key=key, name=d["nombre"], schema=d["esquema"], model_id=d["modelo_id"], model_name=d["modelo_nombre"],
        description=" ".join(d["descripcion"].split()),
        data_description=" ".join(d["descripcion_datos"].split()).rstrip("."),
        docs_description=" ".join((d.get("descripcion_documentos") or "").split()).rstrip("."), context=d.get("contexto", "generico"),
        areas=d.get("areas") or {}, doc_groups=d.get("grupos_documentos") or {},
        hidden_columns=d.get("columnas_ocultas") or {}, source_label=d.get("fuente", d["nombre"]),
        suggestions=tuple(d.get("sugerencias") or ()), open_webui=d.get("open_webui") or {},
        public_names=tuple(d.get("nombres_publicos") or (d["nombre"],)),
        public_name_columns=d.get("columnas_nombres_publicos") or {},
        **{attr: d[key] for key, attr in (("comparaciones", "comparisons"), ("ejemplo_supuesto", "assumption"),
                                          ("pista_reformular", "rephrase_hint")) if d.get(key)})


def enabled() -> list[Domain]:
    keys = [k.strip() for k in os.getenv("DOMINIOS", "censo").split(",") if k.strip()]
    return [load(k) for k in keys]


def by_model(model_id: str | None) -> Domain:
    domains = enabled()
    for d in domains:
        if d.model_id == model_id:
            return d
    if model_id is None and len(domains) == 1:
        return domains[0]
    raise KeyError(model_id)
