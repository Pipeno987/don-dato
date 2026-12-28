"""Comandos de empresa.sh y empresa.cmd: crear, leer, revisar, cargar, usuarios y probar. La guía está en
docs/DATOS_PROPIOS.md. Los de STEPS son los pasos internos de la instalación en Windows y Mac (empresa/escritorio.py)."""

from __future__ import annotations

import json
import os
import sys

from empresa import (ROOT, CompanyError, RESERVED_COMPANIES, check_company, command, data_dir, domain_dir, form_path, protect,
                     sheets_dir, shown, slug)
from empresa import escritorio, ficha
from empresa.analizar import analyze
from empresa.generar import Plan


COMMANDS = ("crear", "leer", "revisar", "cargar", "usuarios", "probar")
STEPS = ("preparar", "instalada", "datos", "cuentas", "listo")
SYNCED = ("onedrive", "dropbox", "google drive", "googledrive", "cloudstorage", "mobile documents", "icloud")


def create(name: str) -> None:
    synced = next((s for s in SYNCED if s in os.getenv("EMPRESA_CARPETA", "").lower()), None)
    if synced:
        raise CompanyError(f"Esta carpeta se copia a la nube ({synced}) y tus planillas se subirían a internet. Mueve el "
                           "proyecto a otra, por ejemplo directo en tu carpeta de usuario, y repite el comando.")
    company = slug(name, "", 30)
    if len(company) < 2 or company in RESERVED_COMPANIES or company.endswith("_"):
        raise CompanyError(f"«{name}» no sirve como nombre; prueba con el nombre completo de la empresa")
    if data_dir(company).exists() or domain_dir(company).exists():
        raise CompanyError(f"Ya existe «{company}» (data/{company})")
    sheets_dir(company).mkdir(parents=True)
    protect(data_dir(company), 0o700)
    (data_dir(company) / "nombre.txt").write_text(name.strip() + "\n", encoding="utf-8")
    print(f"""Empresa creada. Su nombre corto es «{company}».

1. Copia tus planillas (Excel .xlsx o CSV) en:
     {shown(sheets_dir(company))}
2. Corre:
     {command('leer', company)}""")


def look(company: str, form: dict | None) -> tuple[list, list[str]]:
    """Analiza las planillas respetando la fila de los títulos si alguien la corrigió en la ficha."""
    state = data_dir(company) / "lectura.json"   # la fila que se detectó en la última lectura
    detected = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
    fixed = []
    for t in (form or {}).get("Tablas", []):
        row, before = t["Fila de los títulos"], detected.get(f"{t['Archivo']}|{t['Hoja']}")
        if not row.isdigit() or not 1 <= int(row) <= 1000:
            raise CompanyError(f"Tablas: la fila de los títulos de {t['Archivo']} debe ser un número")
        if before is not None and int(row) != before:
            fixed.append((t["Archivo"], t["Hoja"], int(row)))
    return analyze(sheets_dir(company), fixed)


def read(company: str) -> None:
    path = form_path(company)
    old = ficha.read(path) if path.exists() else None
    tables, notes = look(company, old)
    if not tables:
        raise CompanyError(f"No encontré tablas en {shown(sheets_dir(company))}\n  " + "\n  ".join(notes or ["La carpeta está vacía"]))
    form, changes = ficha.propose(tables), []
    if old:
        form, changes = ficha.merge(old, form, tables)
    else:
        saved = data_dir(company) / "nombre.txt"
        name = saved.read_text(encoding="utf-8").strip() if saved.exists() else company
        form["Empresa"] = {"Nombre": name, "Nombre corto": company}
    ficha.write(path, form, company)
    (data_dir(company) / "lectura.json").write_text(
        json.dumps({f"{t.pattern}|{t.sheet_label}": t.detected_row for t in tables}, ensure_ascii=False), encoding="utf-8")
    print(f"Encontré {len(tables)} tablas:")
    for t in tables:
        where = ", ".join(t.files) + (f" · {len(t.sheets)} hojas iguales" if len(t.sheets) > 1 else "")
        rows = f"{t.rows:,}".replace(",", ".")
        print(f"  {t.name:24} {rows:>9} filas · {len(t.columns):>3} columnas · {where}")
    show("No se usan", notes)
    show("Cambios en la ficha", changes)
    print(f"\n{'Actualicé' if old else 'Creé'} la ficha: {shown(path)}\n"
          f"Ábrela, corrígela, ciérrala y corre:  {command('revisar', company)}")


def show(title: str, items: list[str]) -> None:
    if items:
        print(f"\n{title}:")
        for x in items:
            print(f"  · {x}")


def review(company: str) -> Plan:
    form = ficha.read(form_path(company))
    tables, notes = look(company, form)
    plan = Plan(company, form, tables)
    show("No se usan", notes)
    show("Conviene completar", plan.notes)
    if plan.errors:
        show("Hay que corregir en la ficha", plan.errors)
        raise CompanyError(f"{len(plan.errors)} problema(s) en la ficha. Corrígelos y vuelve a correr el comando.")
    manual = plan.write()
    if manual:
        print(f"\nNo toqué {', '.join(manual)}: están editados a mano (no tienen la marca de empresa.sh).")
    return plan


def load_sheets(company: str, validate_only: bool) -> None:
    from ingest.planillas import load

    print("\nRevisando cada fila de las planillas:")
    if load(company, None, validate_only):
        raise CompanyError("Las planillas tienen errores (arriba). Corrígelos en la planilla, o cambia el tipo de la "
                           "columna o «Puede venir vacía» en la ficha.")


def check_size(company: str) -> None:
    """El modelo lee la descripción de todas las tablas en cada pregunta: si no cabe, no puede responder."""
    from asistente import sql as sql_path

    tokens = len(sql_path.system_prompt(company, ("gerencia",))) / 3    # estimación prudente para español y SQL
    model = os.getenv("MODELO_BASE") or os.getenv("LLM_MODEL", "")       # en Windows y Mac, LLM_MODEL es un alias
    limit = 24_000 if "35b" in model else 12_000                        # el contexto que fija instalar.sh, con holgura
    if tokens > limit:
        print(f"\nOJO: la descripción de tus tablas ocupa unos {tokens:,.0f} tokens y el modelo tiene espacio para "
              f"{limit:,}. Puede dejar de responder: marca con «no cargar» las columnas que nadie consulta."
              .replace(",", "."))


def is_installed(company: str) -> bool:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    return (ROOT / ".env").exists() and company in [d.strip() for d in os.getenv("DOMINIOS", "").split(",")]


def installed(company: str) -> None:
    if not is_installed(company):
        raise CompanyError(f"«{company}» todavía no está instalada. Corre: {command('instalar', company)}")


def main() -> int:
    action, args = (sys.argv[1].lower() if len(sys.argv) > 1 else ""), sys.argv[2:]
    if action not in COMMANDS + STEPS or not args:
        print(f"Uso: {command('|'.join(COMMANDS))} <empresa>")
        return 2
    try:
        if action == "crear":
            create(" ".join(args))
            return 0
        company = check_company(args[0])
        if action == "leer":
            read(company)
        elif action == "revisar":
            review(company)
            load_sheets(company, validate_only=True)
            print("\nTodo en orden.")
            if not os.getenv("INSTALANDO"):   # instalar.sh también revisa, y sigue solo
                print(f"Para aplicar los cambios: {command('cargar', company)}" if is_installed(company)
                      else f"Para instalar: {command('instalar', company)}")
        elif action == "cargar":
            installed(company)
            review(company)
            load_sheets(company, validate_only=False)
            check_size(company)
        elif action == "preparar":
            review(company)
            load_sheets(company, validate_only=True)
            escritorio.prepare(company)
        elif action == "instalada":
            installed(company)
        elif action == "datos":
            installed(company)
            review(company)
            escritorio.wait_for_database()
            escritorio.prepare_model()
            load_sheets(company, validate_only=False)
            escritorio.document_schema()
            check_size(company)
        elif action == "listo":
            escritorio.ready(company)
        elif action in ("usuarios", "cuentas"):
            installed(company)
            if action == "cuentas":
                escritorio.configure_chat()
            from empresa.usuarios import sync
            form = ficha.read(form_path(company))
            plan = Plan(company, form, look(company, form)[0])
            bad = [e for e in plan.errors if e.startswith("Usuarios")]
            if bad:
                show("Hay que corregir en la ficha", bad)
                return 1
            sync(plan.users, list(plan.areas))
        elif action == "probar":
            installed(company)
            from empresa.probar import run
            questions = [q for q in ficha.read(form_path(company))["Preguntas"] if q["Pregunta"]]
            if not questions:
                raise CompanyError("La hoja «Preguntas» de la ficha está vacía")
            return run(company, questions)
    except CompanyError as e:
        print(f"\n{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
