"""Validación de la carga del Censo 2024 contra cifras oficiales del INE.

1. Total de filas por tabla = conteo del diccionario.
2. Cifras publicadas: 18.480.432 personas y razón hombre-mujer 94,3.
3. Cada código de cada variable = conteo oficial del diccionario (una pasada por tabla).
4. Integridad territorial: toda región/provincia/comuna existe en su tabla.
5. Métricas de semantica/censo.yml que declaran `cifra_oficial`.

Uso:  uv run python -m ingest.censo.validar
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import yaml

from ingest.censo.cargar import ROOT, TABLES, pg_connect

SEMANTIC_FILE = ROOT / "semantica" / "censo.yml"
OFFICIAL = {"personas": 18_480_432, "razon_hombre_mujer": 94.3}
SPECIAL = {"-99", "-66", "NA"}


class Report:
    def __init__(self) -> None:
        self.ok = 0
        self.failures: list[str] = []

    def check(self, cond: bool, msg: str) -> None:
        if cond:
            self.ok += 1
        else:
            self.failures.append(msg)


def category_checks(conn, report: Report) -> None:
    rows = conn.execute("""
        SELECT c.tabla, c.variable, v.tipo, c.codigo, c.es_rango, c.conteo_oficial
        FROM censo.catalogo c JOIN censo.variables v USING (tabla, variable)
        WHERE c.conteo_oficial IS NOT NULL
        ORDER BY c.tabla, c.variable, c.codigo
    """).fetchall()
    by_table = defaultdict(list)
    for r in rows:
        by_table[r[0]].append(r[1:])

    for table in TABLES:
        exprs, expected = [], []
        # Variables de cantidad: los especiales (-99/-66/NA) se comparan sumados contra NULL.
        quantity_nulls: dict[str, int] = defaultdict(int)
        for variable, kind, code, is_range, official in by_table[table]:
            if kind == "cantidad" and code in SPECIAL:
                quantity_nulls[variable] += official
                continue
            if is_range:
                lo, hi = code.split(":")
                cond = f"{variable} BETWEEN {int(lo)} AND {int(hi)}"
            elif code == "NA":
                cond = f"{variable} IS NULL"
            else:
                cond = f"{variable}::text = '{code}'"
            exprs.append(f"count(*) FILTER (WHERE {cond})")
            expected.append((f"{table}.{variable} = {code}", official))
        for variable, official in quantity_nulls.items():
            exprs.append(f"count(*) FILTER (WHERE {variable} IS NULL)")
            expected.append((f"{table}.{variable} NULL (-99/-66/NA)", official))
        got = conn.execute(f"SELECT {', '.join(exprs)} FROM censo.{table}").fetchone()
        for (label, official), value in zip(expected, got):
            report.check(value == official, f"{label}: carga {value:,} ≠ oficial {official:,}")
        print(f"· {table}: {len(expected)} conteos por categoría comparados")


def headline_checks(conn, report: Report) -> None:
    for table in TABLES:
        official = conn.execute(
            "SELECT conteo_oficial FROM censo.catalogo WHERE tabla = %s AND variable = 'region'", (table,)
        ).fetchone()[0]
        n = conn.execute(f"SELECT count(*) FROM censo.{table}").fetchone()[0]
        report.check(n == official, f"filas de {table}: {n:,} ≠ {official:,}")
        print(f"· filas {table}: {n:,} (diccionario: {official:,})")
    n = conn.execute("SELECT count(*) FROM censo.personas").fetchone()[0]
    report.check(n == OFFICIAL["personas"], f"personas censadas {n:,} ≠ {OFFICIAL['personas']:,}")
    ratio = conn.execute(
        "SELECT round(100.0 * count(*) FILTER (WHERE sexo = 1) / count(*) FILTER (WHERE sexo = 2), 1) FROM censo.personas"
    ).fetchone()[0]
    report.check(float(ratio) == OFFICIAL["razon_hombre_mujer"], f"razón hombre-mujer {ratio} ≠ 94,3")
    print(f"· personas censadas: {n:,} (oficial 18.480.432) · razón hombre-mujer: {ratio} (oficial 94,3)")


def territory_checks(conn, report: Report) -> None:
    for table in TABLES:
        orphans = conn.execute(f"""
            SELECT count(*) FROM (SELECT DISTINCT region, provincia, comuna FROM censo.{table}) t
            WHERE NOT EXISTS (SELECT 1 FROM censo.comunas c
                              WHERE c.comuna = t.comuna AND c.provincia = t.provincia AND c.region = t.region)
        """).fetchone()[0]
        report.check(orphans == 0, f"{table}: {orphans} combinaciones región/provincia/comuna sin catálogo")
    print("· integridad territorial revisada")


def metric_checks(conn, report: Report) -> None:
    if not SEMANTIC_FILE.exists():
        print("· (sin semantica/censo.yml: se omiten las métricas)")
        return
    spec = yaml.safe_load(SEMANTIC_FILE.read_text(encoding="utf-8"))
    for m in spec.get("metricas", []):
        value = conn.execute(metric_sql(m)).fetchone()[0]
        official = m.get("cifra_oficial")
        if official is None:
            report.check(value is not None, f"métrica {m['nombre']}: no devolvió valor")
            print(f"· métrica {m['nombre']}: {value} (sin cifra oficial)")
            continue
        tol = m.get("tolerancia", 0.05)
        ok = value is not None and abs(float(value) - float(official["valor"])) <= tol
        report.check(ok, f"métrica {m['nombre']}: {value} vs oficial {official['valor']} (±{tol})")
        print(f"· métrica {m['nombre']}: {value} (oficial {official['valor']}, {official['fuente']}) {'OK' if ok else 'FALLA'}")


def metric_sql(m: dict) -> str:
    """SQL nacional de una métrica: `sql` explícito o SELECT expresion FROM tabla WHERE filtro."""
    if "sql" in m:
        return m["sql"]
    where = f" WHERE {m['filtro']}" if m.get("filtro") else ""
    return f"SELECT {m['expresion']} FROM censo.{m['tabla']}{where}"


def main() -> int:
    report = Report()
    with pg_connect() as conn:
        headline_checks(conn, report)
        category_checks(conn, report)
        territory_checks(conn, report)
        metric_checks(conn, report)
    total = report.ok + len(report.failures)
    print(f"\nValidación: {report.ok}/{total} comprobaciones OK")
    for f in report.failures[:50]:
        print(f"  ✗ {f}")
    return 0 if not report.failures else 1


if __name__ == "__main__":
    sys.exit(main())
