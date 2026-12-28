"""Ingesta del RAG: extraer → fragmentar → enmascarar datos personales → embeddings → pgvector.

Cada dominio (empresa) se indexa por separado y solo reemplaza sus propios documentos.

Fuentes del dominio fruticola (ficticio): dominios/fruticola/documentos.jsonl, con los grupos de cada documento.
Fuentes del piloto (dominio censo):
  - PDF de metodología del INE (DATA_RAW_DIR/documentos)          grupos {todos}
  - Definiciones de variables del censo (censo.variables + catalogo) grupos {todos}
  - Reclamos ficticios (eval/pii/reclamos.jsonl)                   grupos {atencion_clientes}
    (solo en el piloto: con DOMINIO_VARIANTE=solo_reales, como en la demo, no se indexan)

El texto original no se guarda: solo los fragmentos ya enmascarados.
Uso:  uv run python -m rag.ingesta            (censo: borra y recarga sus documentos; ~4 min)
      uv run python -m rag.ingesta fruticola  (~2 min)
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from psycopg import sql

from dominios.config import load
from ingest.censo.cargar import pg_connect
from ingest.censo.descargar import DOCUMENTS
from rag import ROOT
from rag.esquema import main as create_schema
from rag.embeddings import embed, to_vector
from rag.pii import Detector, mask

DOCS_DIR = Path(os.getenv("DATA_RAW_DIR", ROOT / "data" / "raw")) / "documentos"
COMPLAINTS = ROOT / "eval" / "pii" / "reclamos.jsonl"
CHUNK_CHARS, OVERLAP_CHARS = 1000, 150

# Títulos legibles para citar. El otro archivo de conmutación es una versión anterior del mismo documento.
PDF_TITLES = {
    "sintesis_resultados_censo2024.pdf": "Síntesis de resultados Censo 2024",
    "Presentacion_microdatos_CPV2024.pdf": "Presentación de microdatos Censo 2024",
    "N4_Nota_Tecnica_Ajuste_direcciones_CPV2024.pdf": "Nota técnica N°4: ajuste de direcciones",
    "N5_Nota_Tecnica_indeterminacion_geografica_CPV2024.pdf": "Nota técnica N°5: indeterminación geográfica",
    "N6_Nota_tecnica_Tratamiento_no_respuesta_al_item.pdf": "Nota técnica N°6: tratamiento de la no respuesta al ítem",
    "Manual_uso_cartografia_CPV2024.pdf": "Manual de uso de la cartografía Censo 2024",
    "261026_doc_conmutacion_laboral_cpv.pdf": "Conmutación laboral en Chile (Censos 2002 y 2024)",
}


@dataclass
class Doc:
    key: str
    title: str
    kind: str
    groups: list[str]
    pages: list[tuple[int | None, str]]  # (página, texto)


# ----------------------------------------------------------------------------- extracción
def clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("­", "").replace("￾", "")
    text = re.sub(r"-\n(?=[a-záéíóúñ])", "", text)          # palabras cortadas con guion
    text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
    text = re.sub(r"(?<![.:;!?])\n(?=[a-záéíóúñ(])", " ", text)  # une líneas de un mismo párrafo
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def read_pdfs() -> list[Doc]:
    docs = []
    titles = {name: title for name, (title, _) in DOCUMENTS.items()} | PDF_TITLES
    present = [name for name in titles if (DOCS_DIR / name).exists()]
    if not present:
        print(f"No hay documentos del INE en {DOCS_DIR}. Descárgalos con: python -m ingest.censo.descargar",
              file=sys.stderr)
    for name in present:
        title = titles[name]
        pdf = pdfium.PdfDocument(DOCS_DIR / name)
        pages = [(i + 1, clean(pdf[i].get_textpage().get_text_range())) for i in range(len(pdf))]
        docs.append(Doc(name, title, "pdf", ["todos"], [(p, t) for p, t in pages if len(t) > 80]))
    return docs


def read_variables() -> list[Doc]:
    with pg_connect() as conn:
        rows = conn.execute("""
            SELECT v.tabla, v.variable, v.descripcion, v.universo, v.rango,
                   string_agg(c.codigo || ' = ' || c.etiqueta, '; ' ORDER BY c.codigo) FILTER (WHERE NOT c.es_rango)
            FROM censo.variables v LEFT JOIN censo.catalogo c USING (tabla, variable)
            GROUP BY 1, 2, 3, 4, 5 ORDER BY 1, 2
        """).fetchall()
    docs = []
    for tabla, var, desc, univ, rango, cats in rows:
        text = f"Variable {var} de la tabla {tabla}: {desc}. Universo: {univ or '—'}."
        if rango:
            text += f" Rango: {rango}."
        if cats:
            text += f" Categorías: {cats[:1500]}."
        docs.append(Doc(f"variable:{tabla}.{var}", f"Diccionario de variables: {tabla}.{var}", "variable", ["todos"],
                        [(None, text)]))
    return docs


def read_complaints() -> list[Doc]:
    docs = []
    for line in COMPLAINTS.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        docs.append(Doc(f"reclamo:{r['id']}", f"Reclamo {r['id']}", "reclamo", ["atencion_clientes"],
                        [(None, r["texto"])]))
    return docs


def read_domain_docs(domain: str) -> list[Doc]:
    """Documentos de un dominio en dominios/<d>/documentos.jsonl (id, tipo, titulo, grupos, texto)."""
    path = ROOT / "dominios" / domain / "documentos.jsonl"
    docs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        docs.append(Doc(f"{domain}:{r['id']}", r["titulo"], r["tipo"], r["grupos"], [(None, r["texto"])]))
    return docs


def domain_public_names(domain: str) -> list[str]:
    """Nombres de empresas, lugares, etc. del dominio (dominio.yml): no son datos personales."""
    d = load(domain)
    names = set()
    with pg_connect() as conn:
        for table, columns in d.public_name_columns.items():
            for column in columns:
                names |= {str(r[0]) for r in conn.execute(sql.SQL(
                    "SELECT DISTINCT {c} FROM {s}.{t} WHERE {c} IS NOT NULL").format(
                    c=sql.Identifier(column), s=sql.Identifier(d.schema), t=sql.Identifier(table))).fetchall()}
    return sorted(names) + list(d.public_names)


def public_names() -> list[str]:
    """Nombres de territorios: llevan nombres de personas (O'Higgins, Ibáñez) pero no son datos personales."""
    with pg_connect() as conn:
        rows = conn.execute("SELECT nombre FROM censo.regiones UNION SELECT nombre FROM censo.provincias "
                            "UNION SELECT nombre FROM censo.comunas").fetchall()
    return [r[0] for r in rows]


# ----------------------------------------------------------------------------- fragmentos
def split(text: str) -> list[str]:
    """Fragmentos de ~1.000 caracteres cortados en fin de oración, con 150 de traslape."""
    if len(text) <= CHUNK_CHARS * 1.3:
        return [text]
    sentences = re.split(r"(?<=[.!?:;])\s+|\n+", text)
    chunks, current = [], ""
    for s in sentences:
        if current and len(current) + len(s) > CHUNK_CHARS:
            chunks.append(current.strip())
            current = current[-OVERLAP_CHARS:].split(" ", 1)[-1] + " "
        current += s + " "
    if current.strip():
        chunks.append(current.strip())
    return chunks


def main() -> int:
    domain = sys.argv[1] if len(sys.argv) > 1 else "censo"
    t0 = time.perf_counter()
    create_schema()
    if domain == "censo":
        docs = read_pdfs() + read_variables()
        if "atencion_clientes" in load(domain).doc_groups:
            docs += read_complaints()
        detector = Detector(public_names=public_names())
    else:
        docs = read_domain_docs(domain)
        detector = Detector(public_names=domain_public_names(domain))
    total_frag = total_pii = 0
    with pg_connect() as conn:
        conn.execute("DELETE FROM rag.documentos WHERE dominio = %s", (domain,))
        for d in docs:
            doc_id = conn.execute(
                "INSERT INTO rag.documentos (clave, titulo, tipo, grupos, dominio) VALUES (%s, %s, %s, %s, %s) "
                "RETURNING id", (d.key, d.title, d.kind, d.groups, domain)).fetchone()[0]
            rows = []
            for page, text in d.pages:
                for chunk in split(text):
                    spans = detector.detect(chunk)
                    rows.append((page, mask(chunk, spans), len(spans)))
            # El embedding lleva el título y la página: ayuda a recuperar «según la síntesis…».
            heads = [f"{d.title}" + (f", p. {p}" if p else "") + f"\n{t}" for p, t, _ in rows]
            vectors = [v for i in range(0, len(heads), 32) for v in embed(heads[i:i + 32])]
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO rag.fragmentos (documento_id, pagina, orden, texto, grupos, pii_tapados, embedding, "
                    "dominio) VALUES (%s, %s, %s, %s, %s, %s, %s::vector, %s)",
                    [(doc_id, p, i, t, d.groups, n, to_vector(v), domain)
                     for i, ((p, t, n), v) in enumerate(zip(rows, vectors))])
            total_frag += len(rows)
            total_pii += sum(n for _, _, n in rows)
            if d.kind == "pdf":
                print(f"  {d.title}: {len(rows)} fragmentos, {sum(n for *_, n in rows)} datos enmascarados", flush=True)
        conn.execute("ANALYZE rag.fragmentos")
    print(f"{len(docs)} documentos · {total_frag} fragmentos · {total_pii} datos enmascarados · "
          f"{time.perf_counter() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
