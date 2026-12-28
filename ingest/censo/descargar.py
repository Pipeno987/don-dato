"""Descarga del INE lo que necesita el Censo 2024: microdatos, diccionario de variables y documentos (~480 MB).

Deja todo en DATA_RAW_DIR (los PDF, en documentos/). Lo que ya está no se vuelve a bajar. Los zip no hace falta
descomprimirlos: ingest.censo.cargar los lee directamente.

Fuente: INE, Censo de Población y Vivienda 2024, licencia CC BY-SA 4.0. Sus términos prohíben intentar identificar
a las personas de los microdatos: https://www.ine.gob.cl/terminos-de-uso-y-licencia-de-datos-abiertos

Uso:  uv run python -m ingest.censo.descargar
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

from ingest.censo.cargar import DATA_DIR, DICTIONARY, TABLES

BUCKET = "https://storage.googleapis.com/bktdescargascenso2024"
SITE = "https://censo2024.ine.gob.cl/wp-content/uploads"

# archivo → (título para citar, enlace)
DOCUMENTS = {
    "sintesis_resultados_censo2024.pdf": ("Síntesis de resultados Censo 2024", f"{SITE}/2025/12"),
    "manual_uso_microdatos_censo2024.pdf": ("Manual de uso de los microdatos Censo 2024", f"{SITE}/2025/12"),
    "Ficha_metodologica_CPV2024.pdf": ("Ficha metodológica Censo 2024", f"{SITE}/2025/03"),
    "Glosario_CPV2024-1.pdf": ("Glosario Censo 2024: población y hogares", f"{SITE}/2025/03"),
    "Glosario_fecundidad_migracion_CPV2024.pdf": ("Glosario Censo 2024: fecundidad y migración", f"{SITE}/2025/04"),
    "Glosario_viviendas_y_servicios-basicos_CPV2024.pdf": (
        "Glosario Censo 2024: viviendas y servicios básicos", f"{SITE}/2025/05"),
    "Glosario-Caracteristicas-de-la-poblacion_final.pdf": (
        "Glosario Censo 2024: características de la población", f"{SITE}/2025/06"),
    "N1_Nota_tecnica_desempenio_operativo_CPV2024.pdf": (
        "Nota técnica N°1: desempeño del operativo", f"{SITE}/2025/03"),
    "N2_Nota_tecnica_respuesta_modalidades_recoleccion_CPV2024.pdf": (
        "Nota técnica N°2: modalidades de recolección", f"{SITE}/2025/03"),
    "N3_Nota_Tecnica_Comparacion_Poblacion_CPV2024.pdf": (
        "Nota técnica N°3: población censada, residente y estimada", f"{SITE}/2025/04"),
}


def fetch(url: str, path: Path) -> None:
    """Baja a un archivo .part y lo renombra al final: un corte no deja un archivo a medias que parezca bueno."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    for attempt in range(1, 4):
        try:
            with httpx.stream("GET", url, timeout=httpx.Timeout(30, read=120), follow_redirects=True) as r:
                r.raise_for_status()
                total, done, shown = int(r.headers.get("content-length", 0)), 0, 0
                with part.open("wb") as f:
                    for block in r.iter_bytes(1 << 20):
                        f.write(block)
                        done += len(block)
                        if total > 100_000_000 and done * 4 // total > shown:   # los grandes, cada 25 %
                            shown = done * 4 // total
                            print(f"  {path.name}: {shown * 25} % de {total / 1e6:.0f} MB", flush=True)
            if total and r.num_bytes_downloaded != total:
                raise httpx.TransportError("descarga incompleta")
            part.replace(path)
            print(f"  {path.name}: listo ({done / 1e6:.1f} MB)", flush=True)
            return
        except httpx.HTTPError as e:
            part.unlink(missing_ok=True)
            if attempt == 3 or (isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 404):
                raise
            time.sleep(5 * attempt)


def main() -> int:
    print("Censo 2024: descargando del INE lo que falte (~480 MB la primera vez)", flush=True)
    wanted = [(DICTIONARY, f"{SITE}/2025/12/{DICTIONARY.name}")]
    wanted += [(DATA_DIR / f"{t}_censo2024.zip", f"{BUCKET}/{t}_censo2024.zip") for t in TABLES]
    for path, url in wanted:
        if path.exists() or path.with_suffix(".csv").exists():
            print(f"  {path.name}: ya está")
            continue
        try:
            fetch(url, path)
        except httpx.HTTPError as e:
            print(f"No se pudo bajar {url}\n  ({e})\nSi el INE lo cambió de lugar, bájalo desde "
                  f"https://censo2024.ine.gob.cl y déjalo en {DATA_DIR}", file=sys.stderr)
            return 1
    for name, (_, folder) in DOCUMENTS.items():
        path = DATA_DIR / "documentos" / name
        if path.exists():
            continue
        try:
            fetch(f"{folder}/{name}", path)
        except httpx.HTTPError as e:   # sin un PDF el sistema funciona igual, con menos documentos
            print(f"  {name}: no se pudo bajar ({e}); se sigue sin ese documento", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
