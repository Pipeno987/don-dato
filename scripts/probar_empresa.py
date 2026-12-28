"""Prueba empresa.sh con una ferretería FICTICIA y planillas desordenadas, como las que llegan de verdad.

Crea las planillas (títulos arriba, filas de total, una hoja por mes, CSV de Windows, códigos con ceros, RUT, vacíos
escritos como «s/i»), corre crear → leer → llenar la ficha → revisar, y compara las cifras leídas con las que se
escribieron. No usa la base ni el modelo de lenguaje.

Uso:  uv run python scripts/probar_empresa.py            (borra lo que crea)
      uv run python scripts/probar_empresa.py --dejar    (deja data/ferreteria_de_prueba para instalarla o cargarla)
"""

from __future__ import annotations

import csv
import random
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ingest.planillas import read_table, rut_dv  # noqa: E402

COMPANY = "ferreteria_de_prueba"
DATA, DOMAIN = ROOT / "data" / COMPANY, ROOT / "dominios" / COMPANY
MONTHS = ["Enero", "Febrero", "Marzo"]
failures = []


def check(what: str, ok: bool, detail="") -> None:
    print(f"  {'PASA ' if ok else 'FALLA'} {what}" + (f"  ({detail})" if detail and not ok else ""))
    if not ok:
        failures.append(what)


def rut(body: int) -> str:
    return f"{body:,}".replace(",", ".") + "-" + rut_dv(body)


def miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def make_sheets(folder: Path) -> dict:
    """Escribe las planillas y devuelve las cifras correctas."""
    rnd = random.Random(7)
    truth: dict = defaultdict(int)
    families = ["Herramientas", "Pinturas", "Gasfitería", "Electricidad"]
    products = [(f"{i:05d}", f"Producto {i}", families[i % 4], rnd.randrange(990, 89990, 10)) for i in range(1, 81)]
    clients = [(rut(76_000_000 + i * 1013), f"Constructora {i} SpA", rnd.choice(["Talca", "Curicó", "Linares"]),
                f"compras{i}@cliente{i}.example", f"+56 9 {rnd.randrange(10**7, 10**8)}") for i in range(1, 41)]
    staff = [(rut(50_000_000 - i * 7919), f"Persona Inventada {i}", cargo, 620_000 + i * 15_000)
             for i, cargo in enumerate(["Vendedor"] * 4 + ["Bodega"] * 3 + ["Administración"], start=1)]

    # 1. Ventas: un libro por año, una hoja por mes, título arriba y total abajo
    folio = 1000
    for year in (2025, 2026):
        wb = Workbook()
        wb.remove(wb.active)
        for m, month in enumerate(MONTHS, start=1):
            ws = wb.create_sheet(month)
            ws.append(["FERRETERÍA DE PRUEBA LTDA."])
            ws.append([f"Informe de ventas {month} {year}"])
            ws.append([])
            ws.append(["Folio", "Fecha", "RUT Cliente", "Cód. Producto", "Cantidad", "Monto Neto", "Estado", "RUT Vendedor"])
            total = 0
            for _ in range(150):
                folio += 1
                p, c, v = rnd.choice(products), rnd.choice(clients), rnd.choice(staff[:4])
                n = rnd.randint(1, 12)
                state = "Anulada" if rnd.random() < 0.08 else "Pagada"
                amount = n * p[3]
                ws.append([folio, datetime(year, m, rnd.randint(1, 28)), c[0], p[0], n, amount, state, v[0]])
                total += amount
                truth["filas"] += 1
                truth["neto"] += amount
                if state == "Pagada":
                    truth["pagado"] += amount
                    truth["pagado", year] += amount
                    truth["familia", p[2]] += amount
                    truth["ciudad", c[2]] += amount
            ws.append(["Total", None, None, None, None, total])
        wb.save(folder / f"ventas_{year}.xlsx")
    # 2. Productos: hoja con nombre genérico; precio con decimales
    wb = Workbook()
    ws = wb.active
    ws.append(["Código", "Descripción", "Familia", "Precio lista", "Stock"])
    for code, name, family, price in products:
        ws.append([code, name, family, price * 1.19, rnd.randint(0, 300)])
    wb.save(folder / "Productos (copia).xlsx")
    # 3. Clientes: CSV de Excel en Windows, con vacíos escritos
    with (folder / "clientes.csv").open("w", encoding="cp1252", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["RUT", "Razón Social", "Ciudad", "Correo", "Teléfono", "Límite de crédito"])
        for i, c in enumerate(clients):
            w.writerow([*c, "s/i" if i % 9 == 0 else f"$ {miles(rnd.randrange(100, 5000) * 1000)}"])
    # 4. Personal
    wb = Workbook()
    ws = wb.active
    ws.append(["RUT", "Nombre completo", "Cargo", "Sueldo base", "Fecha ingreso"])
    for i, s in enumerate(staff):
        ws.append([*s, date(2018, 3, 1) + timedelta(days=200 * i)])
    wb.save(folder / "personal.xlsx")
    # 5. Gastos: CSV con coma, punto decimal y fecha con barras
    with (folder / "gastos.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Fecha", "Proveedor", "Tipo de gasto", "Monto", "Observaciones"])
        for i in range(60):
            amount = rnd.randrange(10_000, 900_000) + 0.5
            truth["gastos"] += amount
            w.writerow([(date(2026, 1, 1) + timedelta(days=i)).strftime("%d/%m/%Y"), f"Proveedor {i % 7}",
                        rnd.choice(["Arriendo", "Luz", "Fletes"]), f"{amount:,.2f}",
                        "Se conversó con la señora Ficticia Pérez, que vive en Los Copihues 123, y pidió boleta aparte."])
    # 6. Lo que no sirve
    (folder / "antiguo.xls").write_bytes(b"\xd0\xcf\x11\xe0")
    (folder / "roto.xlsx").write_bytes(b"no soy un excel")
    truth["productos"], truth["clientes"], truth["personas"] = len(products), len(clients), len(staff)
    return truth


def run(*args: str) -> subprocess.CompletedProcess:
    r = subprocess.run([sys.executable, "-m", "empresa", *args], cwd=ROOT, capture_output=True, text=True)
    if "Traceback" in r.stderr:
        print(r.stderr)
    return r


def edit(sheet: str, find: dict | None, change: dict) -> None:
    """Cambia una fila de la ficha (o agrega una nueva si find es None), como lo haría una persona."""
    path = DATA / "ficha.xlsx"
    wb = load_workbook(path)
    ws = wb[sheet]
    if sheet == "Empresa":
        for r in ws.iter_rows(max_col=2):
            if r[0].value in change:
                r[1].value = change[r[0].value]
    else:
        head = {c.value: c.column for c in ws[1]}
        rows = range(2, ws.max_row + 2)
        if find is None:
            row = next(i for i in rows if not any(c.value for c in ws[i]))
        else:
            row = next(i for i in rows if all(ws.cell(i, head[k]).value == v for k, v in find.items()))
        for k, v in change.items():
            ws.cell(row, head[k]).value = v
    wb.save(path)


def fill_form(truth: dict) -> None:
    edit("Empresa", None, {"A qué se dedica": "Ferretería de Talca que vende a constructoras y maestros del Maule."})
    for table, about, areas in (("ventas", "Una línea vendida de una factura", "ventas"),
                                ("productos", "Un producto del catálogo", "todas"),
                                ("clientes", "Una empresa cliente", "ventas"),
                                ("personal", "Un trabajador", "gerencia"), ("gastos", "Un gasto pagado", "gerencia")):
        edit("Tablas", {"Nombre de la tabla": table}, {"Qué contiene cada fila": about, "Áreas que la ven": areas})
    edit("Áreas", None, {"Área": "ventas", "Quiénes son": "Equipo de ventas"})
    edit("Usuarios", None, {"Nombre": "Dueña", "Correo": "gerencia@ferreteria.example", "Áreas": "gerencia"})
    edit("Usuarios", None, {"Nombre": "Mesón", "Correo": "meson@ferreteria.example", "Áreas": "ventas"})
    edit("Definiciones", {"Término": "Venta"}, {"Qué significa en tu empresa": "Monto neto (sin IVA) de las filas con estado "
                         "Pagada. Las anuladas no se cuentan nunca."})
    edit("Medidas", {"Columna": "monto_neto"}, {"Nombre": "Ventas netas", "También le dicen": "ventas, facturación",
         "Filtrar por columna": "estado", "Todos menos estos valores": "Anulada", "¿Está bien?": "sí"})
    for q, a, area in (
            ("¿Cuánto vendimos en 2026?", miles(truth["pagado", 2026]), "gerencia"),
            ("¿Cuánto vendimos en total?", miles(truth["pagado"]), "ventas"),
            ("¿Cuánto vendimos de pinturas?", miles(truth["familia", "Pinturas"]), "ventas"),
            ("¿Cuánto les vendimos a los clientes de Curicó?", miles(truth["ciudad", "Curicó"]), "ventas"),
            ("¿Cuántos trabajadores tenemos?", str(truth["personas"]), "gerencia"),
            ("¿Cuántos vendedores distintos hicieron ventas?", "4", "gerencia"),
            ("¿Cuánto hemos gastado en total?", f"{truth['gastos']:,.0f}".replace(",", "."), "gerencia"),
            ("¿Cuál es el sueldo base promedio?", "sin acceso", "ventas")):
        edit("Preguntas", None, {"Pregunta": q, "Respuesta correcta": a, "Área": area})


def loaded() -> dict:
    """Lee las planillas con el carga.yml generado, como lo hace la carga real."""
    spec = yaml.safe_load((DOMAIN / "carga.yml").read_text(encoding="utf-8"))
    out, errors, lookups = {}, [], {}
    for entry in spec["tablas"]:
        rows = read_table(entry, DATA / "planillas", spec["csv"], lookups, errors)
        out[entry["tabla"]] = [dict(zip(entry["columnas"], r)) for r in rows]
    check("las planillas se leen sin errores", not errors, errors[:3])
    return out


def main() -> int:
    if DATA.exists() or DOMAIN.exists():
        print(f"Ya existe {COMPANY} (de una prueba anterior con --dejar). Bórrala para repetir: data/{COMPANY} y "
              f"dominios/{COMPANY}")
        return 2
    try:
        print("Crear y leer")
        r = run("crear", "Ferretería de Prueba")
        check("crear", r.returncode == 0 and (DATA / "planillas").is_dir(), r.stderr)
        check("no se puede crear dos veces", run("crear", "Ferretería de Prueba").returncode == 1)
        check("no acepta pisar la frutícola", run("crear", "Frutícola").returncode == 1)
        check("carpeta vacía: avisa", "vacía" in run("leer", COMPANY).stderr)
        truth = make_sheets(DATA / "planillas")
        r = run("leer", COMPANY)
        check("leer", r.returncode == 0, r.stderr)
        check("avisa del .xls antiguo y del archivo dañado", "antiguo.xls" in r.stdout and "roto.xlsx" in r.stdout)
        from empresa.ficha import read as read_form
        form = read_form(DATA / "ficha.xlsx")
        tables = {t["Nombre de la tabla"]: t for t in form["Tablas"]}
        check("cinco tablas, con las ventas en una sola", set(tables) == {"ventas", "productos", "clientes", "personal",
                                                                          "gastos"}, set(tables))
        check("cuenta las ventas sin las filas de total", tables.get("ventas", {}).get("Filas") == str(truth["filas"]))
        cols = {(c["Tabla"], c["Columna en tu planilla"]): c for c in form["Columnas"]}
        for key, field, want in (
                (("productos", "Código"), "Tipo", "texto"), (("productos", "Precio lista"), "Tipo", "número con decimales"),
                (("ventas", "Fecha"), "Tipo", "fecha"), (("gastos", "Fecha"), "Tipo", "fecha"),
                (("gastos", "Monto"), "Tipo", "número con decimales"), (("clientes", "Límite de crédito"), "Tipo", "número entero"),
                (("personal", "RUT"), "Qué hacer", "código"), (("personal", "Nombre completo"), "Qué hacer", "código"),
                (("ventas", "RUT Vendedor"), "Qué hacer", "código"), (("ventas", "RUT Cliente"), "Qué hacer", "cargar"),
                (("clientes", "Correo"), "Qué hacer", "no cargar"), (("clientes", "Teléfono"), "Qué hacer", "no cargar"),
                (("gastos", "Observaciones"), "Qué hacer", "no cargar"),
                (("ventas", "Cód. Producto"), "Se une con", "productos.codigo"),
                (("ventas", "RUT Cliente"), "Se une con", "clientes.rut"),
                (("ventas", "RUT Vendedor"), "Se une con", "personal.rut")):
            got = cols.get(key, {}).get(field)
            check(f"{key[0]}, «{key[1]}»: {field} = {want}", got == want, got)
        check("avisa de las ventas anuladas", "Anulada" in cols["ventas", "Estado"]["Aviso"])
        check("la ficha no muestra RUT ni nombres de personas", "Persona Inventada" not in str(form)
              and rut(50_000_000 - 7919) not in str(form))

        print("Revisar")
        r = run("revisar", COMPANY)
        check("sin completar la ficha no sigue y dice qué falta", r.returncode == 1 and "A qué se dedica" in r.stdout)
        fill_form(truth)
        r = run("leer", COMPANY)
        form = read_form(DATA / "ficha.xlsx")
        check("volver a leer conserva lo escrito", r.returncode == 0 and len(form["Preguntas"]) == 8
              and "Ventas netas" in [m["Nombre"] for m in form["Medidas"]] and form["Empresa"]["A qué se dedica"] != "", r.stderr)
        edit("Usuarios", {"Nombre": "Mesón"}, {"Áreas": "bodega"})
        r = run("revisar", COMPANY)
        check("un área que no existe se informa", r.returncode == 1 and "bodega" in r.stdout)
        edit("Usuarios", {"Nombre": "Mesón"}, {"Áreas": "ventas"})
        r = run("revisar", COMPANY)
        check("ficha completa: pasa", r.returncode == 0, r.stdout[-1500:] + r.stderr)

        print("Cifras")
        data = loaded()
        check("monto neto total", sum(v["monto_neto"] for v in data["ventas"]) == truth["neto"])
        check("ventas sin anuladas", sum(v["monto_neto"] for v in data["ventas"] if v["estado"] != "Anulada") == truth["pagado"])
        check("gastos con decimales", float(sum(g["monto"] for g in data["gastos"])) == truth["gastos"])
        codes = {p["codigo"]: p["familia"] for p in data["productos"]}
        check("los códigos conservan los ceros y calzan", "00001" in codes and all(v["cod_producto"] in codes for v in data["ventas"]))
        staff = {p["rut"] for p in data["personal"]}
        check("vendedores como código, y calzan con personal", staff == {f"P{i:04d}" for i in range(1, 9)} or
              ({v["rut_vendedor"] for v in data["ventas"]} <= staff and all(s.startswith("P") for s in staff)), staff)
        check("«s/i» queda vacío", sum(c["limite_de_credito"] is None for c in data["clientes"]) == 5)
        text = str(data)
        check("ningún nombre, correo ni teléfono de personas", "Persona Inventada" not in text and "@" not in text
              and "+56" not in text and "Copihues" not in text)
        sem = yaml.safe_load((DOMAIN / "semantica.yml").read_text(encoding="utf-8"))
        check("la medida excluye las anuladas", "IS DISTINCT FROM 'Anulada'" in sem["metricas"][0]["sql"], sem["metricas"])

        print("El mes siguiente")
        from openpyxl import load_workbook as open_book
        path = DATA / "planillas" / "ventas_2026.xlsx"
        wb = open_book(path)
        ws = wb.create_sheet("Abril")
        ws.append(["Informe de ventas Abril 2026"])           # dos filas menos de título que los otros meses
        ws.append(["Folio", "Fecha", "RUT Cliente", "Cód. Producto", "Cantidad", "Monto Neto", "Estado", "RUT Vendedor"])
        ws.append([9001, datetime(2026, 4, 2), data["ventas"][0]["rut_cliente"], "00001", 1, 1000, "Pagada", None])
        ws.append(["TOTAL", None, None, None, None, 1000])
        wb.save(path)
        shutil.copy(DATA / "planillas" / "ventas_2025.xlsx", DATA / "planillas" / "ventas_2027.xlsx")
        r = run("revisar", COMPANY)
        rows = loaded()["ventas"]
        check("la hoja nueva se suma sin tocar la ficha", r.returncode == 0 and len(rows) == truth["filas"] + 1
              and sum(v["monto_neto"] for v in rows) == truth["neto"] + 1000, r.stdout[-900:] + str(len(rows)))
        check("una copia del mismo archivo no se suma dos veces", "copia idéntica" in r.stdout)
        (DATA / "planillas" / "ventas_2027.xlsx").unlink()
        wb = open_book(path)
        del wb["Abril"]
        wb.save(path)
        wb = open_book(DATA / "planillas" / "personal.xlsx")
        wb.active["D1"] = "Sueldo"
        wb.save(DATA / "planillas" / "personal.xlsx")
        r = run("revisar", COMPANY)
        check("un título que cambió se informa", r.returncode == 1 and "ya no trae «Sueldo base»" in r.stdout, r.stdout[-900:])
        wb.active["D1"] = "Sueldo base"
        wb.save(DATA / "planillas" / "personal.xlsx")
        edit("Tablas", {"Nombre de la tabla": "productos"}, {"Fila de los títulos": 2})
        r = run("leer", COMPANY)
        check("se respeta la fila de títulos corregida a mano", "Columna nueva en productos: 00001" in r.stdout, r.stdout[-600:])
        edit("Tablas", {"Nombre de la tabla": "productos"}, {"Fila de los títulos": 1})
        run("leer", COMPANY)
        form = read_form(DATA / "ficha.xlsx")
        check("y se puede volver atrás", ("productos", "Código") in {(c["Tabla"], c["Columna en tu planilla"]) for c in form["Columnas"]})

        from empresa.probar import matches
        check("la comparación de respuestas es exacta", matches("1.234.567", [(1234567,)], "")
              and not matches("1.234.567", [(1235567,)], "") and matches("1,2 millones", [(1234567,)], "")
              and matches("12,5 %", [(12.53,)], "") and matches("Curicó", [("Curicó", 5)], "")
              and not matches("Curicó", [("Talca", 5)], ""))

        print("Errores en las planillas")
        with (DATA / "planillas" / "gastos.csv").open("a", encoding="utf-8") as f:
            f.write('31/02/2026,Proveedor 1,Luz,"1,000.00",\n')
        r = run("revisar", COMPANY)
        check("una fecha imposible se informa con su fila", r.returncode == 1 and "fila 62" in r.stdout, r.stdout[-600:])
        lines = (DATA / "planillas" / "gastos.csv").read_text(encoding="utf-8").splitlines()[:-1]
        (DATA / "planillas" / "gastos.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        shutil.copy(DATA / "planillas" / "gastos.csv", DATA / "planillas" / "cobranza.csv")
        r = run("revisar", COMPANY)
        check("una planilla nueva se informa", r.returncode == 1 and "cobranza.csv" in r.stdout, r.stdout[-600:])
        (DATA / "planillas" / "cobranza.csv").unlink()
        (DOMAIN / "semantica.yml").write_text("version: 1  # a mano\n", encoding="utf-8")
        r = run("revisar", COMPANY)
        check("no pisa un archivo editado a mano", "No toqué semantica.yml" in r.stdout)
        (DOMAIN / "semantica.yml").unlink()
        check("queda lista", run("revisar", COMPANY).returncode == 0)
        if (ROOT / ".git").exists():
            ignored = subprocess.run(["git", "check-ignore", str(DATA / "ficha.xlsx"), str(DOMAIN / "dominio.yml")], cwd=ROOT,
                                     capture_output=True, text=True).stdout.splitlines()
            listed = subprocess.run(["git", "status", "--porcelain", "-uall"], cwd=ROOT, capture_output=True, text=True).stdout
            check("nada de la empresa queda en git", len(ignored) == 2 and COMPANY not in listed)
    finally:
        if "--dejar" not in sys.argv:
            for d in (DATA, DOMAIN):
                shutil.rmtree(d, ignore_errors=True)
    print(f"\n{len(failures)} fallas" if failures else "\nTodo pasa")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
