"""Convierte la ficha en los archivos técnicos de dominios/<empresa>/: carga.yml, esquema.sql, semantica.yml y
dominio.yml. Antes revisa que la ficha sea coherente y junta todos los problemas, no solo el primero.

Cada archivo parte con una marca. Si alguien técnico lo edita a mano y borra esa línea, no se vuelve a tocar.
"""

from __future__ import annotations

import re

import yaml

from empresa import CompanyError, command, domain_dir, plain, slug
from empresa.analizar import EMPTY_MARKS, Column, Table
from empresa.ficha import KINDS, OPERATIONS, match, split_list, yes
from ingest.planillas import SHEET_COLUMN

MARK = "Generado por empresa.sh desde data/{company}/ficha.xlsx. Si lo editas a mano, borra esta línea para que no se reemplace."
SQL_TYPES = {"texto": "text", "entero": "bigint", "decimal": "numeric", "fecha": "date", "fecha_hora": "timestamp", "mes": "date",
             "booleano": "boolean", "rut": "text", "codigo": "text"}
IDENT = re.compile(r"[a-z][a-z0-9_]{0,39}")


def quote(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def one_line(text: str) -> str:
    return " ".join(str(text).split())


class Plan:
    """La ficha ya interpretada y cruzada con lo que hay en las planillas."""

    def __init__(self, company: str, form: dict, analyzed: list[Table]):
        self.company, self.form = company, form
        self.errors: list[str] = []
        self.notes: list[str] = []
        self.name = one_line(form["Empresa"].get("Nombre", ""))
        self.about = one_line(form["Empresa"].get("A qué se dedica", ""))
        # el nombre llega a .env y a la pantalla del chat
        if not re.fullmatch(r"[^\W_][\w .,&()+/-]{1,60}", self.name) or not re.search(r"[^\W\d_]", self.name):
            self.errors.append("Empresa: el nombre debe tener entre 2 y 60 letras, números o espacios, sin comillas")
        if not self.about:
            self.errors.append("Empresa: falta «A qué se dedica»")
        self._areas()
        self._tables(analyzed)
        self._columns(analyzed)
        self._measures()
        self._users()
        self.definitions = [(d["Término"], one_line(d["Qué significa en tu empresa"])) for d in form["Definiciones"]
                            if d["Término"] and d["Qué significa en tu empresa"]]
        if not self.definitions:
            self.notes.append("Definiciones: están vacías. Es lo que más mejora las respuestas")
        self.questions = [q for q in form["Preguntas"] if q["Pregunta"]]
        for q in self.questions:
            if q["Área"] and slug(q["Área"]) not in self.areas:
                self.errors.append(f"Preguntas: el área «{q['Área']}» no está en la hoja «Áreas»")
        if len(self.questions) < 10:
            self.notes.append(f"Preguntas: hay {len(self.questions)}; con 10 o más de respuesta conocida puedes confiar "
                              "en la prueba")

    def _areas(self) -> None:
        self.areas = {slug(a["Área"]): one_line(a["Quiénes son"]) for a in self.form["Áreas"] if a["Área"]}
        self.areas.setdefault("gerencia", "Dirección. Ve todas las tablas")
        self.area_tables: dict[str, list[str]] = {a: [] for a in self.areas}

    def _tables(self, analyzed: list[Table]) -> None:
        self.tables: list[tuple[Table, dict]] = []
        found = match(self.form, analyzed)
        names = set()
        for i, t in enumerate(analyzed):
            row = found.get(i)
            if row is None:
                self.errors.append(f"{t.pattern}" + (f" ({t.sheet_label})" if t.sheet_label else "")
                                   + f" no está en la ficha: corre {command('leer', self.company)}")
                continue
            if not yes(row["Usar"]):
                continue
            name = row["Nombre de la tabla"]
            if not IDENT.fullmatch(name) or name != slug(name):
                self.errors.append(f"Tablas: «{name}» no sirve como nombre; prueba con «{slug(name, 'tabla')}»")
            if name in names:
                self.errors.append(f"Tablas: el nombre «{name}» está repetido")
            names.add(name)
            self.tables.append((t, row))
            if not row["Qué contiene cada fila"]:
                self.notes.append(f"Tablas: falta explicar qué contiene cada fila de «{name}»")
            for area in split_list(row["Áreas que la ven"]):
                keys = list(self.areas) if plain(area) in ("todas", "todos") else [slug(area)]
                for key in keys:
                    if key not in self.areas:
                        self.errors.append(f"Tablas: «{name}» nombra el área «{area}», que no está en la hoja «Áreas»")
                    else:
                        self.area_tables[key].append(name)
        for t in self.form["Tablas"]:
            if yes(t["Usar"]) and not any(t is r for r in found.values()):
                self.errors.append(f"Tablas: no encuentro {t['Archivo']} {t['Hoja']}".rstrip() + " en planillas/. "
                                   f"Agrégalo o corre {command('leer', self.company)}")
        if not self.tables:
            self.errors.append("Tablas: no hay ninguna para usar")

    def _columns(self, analyzed: list[Table]) -> None:
        self.columns: dict[str, list[tuple[Column, dict, str]]] = {}
        by_key = {(c["Tabla"], c["Columna en tu planilla"]): c for c in self.form["Columnas"]}
        kinds = {plain(v): k for k, v in KINDS.items()}
        for t, row in self.tables:
            name, used, out = row["Nombre de la tabla"], set(), []
            gone = [c for (table, c), r in by_key.items() if table == name and c not in t.headers | {SHEET_COLUMN}
                    and plain(r["Qué hacer"]) in ("cargar", "codigo")]
            for c in gone:
                self.errors.append(f"Columnas: {name} ya no trae «{c}». Si le cambiaron el título, vuelve a ponerlo en la "
                                   f"planilla; si ya no existe, corre {command('leer', self.company)}")
            for c in t.columns:
                r = by_key.get((name, c.source))
                where = f"Columnas: {name}, «{c.source}»"
                if r is None and c.source == SHEET_COLUMN:
                    continue      # recién ahora hay más de una hoja; la agrega el próximo «leer»
                if r is None:
                    self.errors.append(f"{where} no está en la ficha: corre {command('leer', self.company)}")
                    continue
                action = plain(r["Qué hacer"])
                if action in ("no cargar", "no"):
                    continue
                if action not in ("cargar", "codigo"):
                    self.errors.append(f"{where}: «Qué hacer» debe ser cargar, código o no cargar")
                    continue
                db = r["Nombre en la base"]
                if not IDENT.fullmatch(db) or db != slug(db):
                    self.errors.append(f"{where}: «{db}» no sirve como nombre; prueba con «{slug(db)}»")
                if db in used:
                    self.errors.append(f"{where}: el nombre «{db}» está repetido en la tabla")
                used.add(db)
                kind = "codigo" if action == "codigo" else kinds.get(plain(r["Tipo"]))
                if kind is None:
                    self.errors.append(f"{where}: el tipo «{r['Tipo']}» no existe; usa {', '.join(KINDS.values())}")
                    continue
                out.append((c, r, kind))
            self.columns[name] = out
            if not out:
                self.errors.append(f"Columnas: la tabla {name} queda sin columnas; ponla con «no» en «Usar»")
        self.db_columns = {t: {r["Nombre en la base"]: k for _, r, k in cols} for t, cols in self.columns.items()}
        for t, cols in self.columns.items():
            for c, r, kind in cols:
                target = r["Se une con"]
                if not target:
                    continue
                table, _, column = target.partition(".")
                other = self.db_columns.get(table, {}).get(column)
                if other is None:
                    r["Se une con"] = ""   # la otra tabla o columna no se carga
                    self.notes.append(f"Columnas: {t}, «{c.source}» se unía con {target}, que no se carga")
                elif (other == "codigo") != (kind == "codigo"):
                    self.errors.append(f"Columnas: {t}, «{c.source}» y {target} deben ir las dos como «código» o las dos "
                                       "como «cargar»; si no, no calzan")

    def _measures(self) -> None:
        self.measures = []
        pending = 0
        for m in self.form["Medidas"]:
            if not m["Nombre"]:
                continue
            if not yes(m["¿Está bien?"]):
                pending += plain(m["¿Está bien?"]) != "no"
                continue
            where, table = f"Medidas: «{m['Nombre']}»", m["Tabla"]
            columns = self.db_columns.get(table)
            operation = plain(m["Operación"])
            if columns is None:
                self.errors.append(f"{where}: la tabla «{table}» no existe o no se usa")
                continue
            if operation not in OPERATIONS:
                self.errors.append(f"{where}: la operación debe ser {', '.join(OPERATIONS)}")
                continue
            if operation != "contar filas" and m["Columna"] not in columns:
                self.errors.append(f"{where}: la columna «{m['Columna']}» no existe en {table}")
                continue
            if operation in ("suma", "promedio") and columns[m["Columna"]] not in ("entero", "decimal"):
                self.errors.append(f"{where}: «{m['Columna']}» no es un número")
                continue
            filters, column = "", m["Filtrar por columna"]
            only, but = split_list(m["Solo estos valores"]), split_list(m["Todos menos estos valores"])
            if (only or but) and column not in columns:
                self.errors.append(f"{where}: la columna para filtrar «{column}» no existe en {table}")
                continue
            if column and not (only or but):
                self.errors.append(f"{where}: falta decir qué valores de «{column}» se incluyen o se dejan fuera")
                continue
            seen = next((c.values for c, r, _ in self.columns[table] if r["Nombre en la base"] == column), set())
            unknown = [v for v in only + but if seen and v not in seen]
            if unknown:
                self.errors.append(f"{where}: «{unknown[0]}» no aparece en la columna {column}; escríbelo igual que en la "
                                   "planilla")
                continue
            if only:
                filters = f" WHERE {column} IN ({', '.join(map(quote, only))})"
            elif but:
                filters = f" WHERE {column} IS DISTINCT FROM {quote(but[0])}" if len(but) == 1 else \
                          f" WHERE ({column} IS NULL OR {column} NOT IN ({', '.join(map(quote, but))}))"
            expression = {"suma": f"sum({m['Columna']})", "promedio": f"round(avg({m['Columna']}), 2)",
                          "contar filas": "count(*)", "contar distintos": f"count(DISTINCT {m['Columna']})"}[operation]
            alias = slug(m["Nombre"], "valor")
            self.measures.append({
                "nombre": alias, "etiqueta": one_line(m["Nombre"]),
                "definicion": one_line(m["Qué significa"]) or f"{m['Operación'].capitalize()} de {m['Columna'] or 'filas'} "
                                                              f"en {table}.",
                "tablas": [table], "sql": f"SELECT {expression} AS {alias} FROM {self.company}.{table}{filters}",
                **({"sinonimos": split_list(m["También le dicen"])} if m["También le dicen"] else {})})
        if pending:
            self.notes.append(f"Medidas: {pending} sin revisar; mientras no digan «sí» en «¿Está bien?» no se usan")

    def _users(self) -> None:
        self.users, emails = [], set()
        for u in self.form["Usuarios"]:
            email = u["Correo"].lower()
            if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[a-z]{2,}", email):
                self.errors.append(f"Usuarios: el correo «{u['Correo']}» de {u['Nombre'] or 'una fila sin nombre'} no es válido")
                continue
            if email in emails:
                self.errors.append(f"Usuarios: {email} está repetido")
            emails.add(email)
            areas = [slug(a) for a in split_list(u["Áreas"])]
            bad = [a for a in areas if a not in self.areas]
            if bad or not areas:
                self.errors.append(f"Usuarios: {email} " + (f"tiene el área «{bad[0]}», que no está en la hoja «Áreas»"
                                                            if bad else "no tiene ningún área"))
            self.users.append({"nombre": u["Nombre"] or email, "correo": email, "areas": areas})
        if not self.users:
            self.notes.append("Usuarios: no hay ninguno; solo podrá entrar el administrador")

    # --------------------------------------------------------------------------------------- archivos
    def load_yml(self) -> str:
        tables = []
        for t, row in self.tables:
            columns = {}
            for c, r, kind in self.columns[row["Nombre de la tabla"]]:
                spec: dict = {"de": c.source}
                if kind != "texto":
                    spec["tipo"] = kind
                if kind == "codigo":
                    spec["grupo"] = c.group or slug(c.source)
                if c.fmt and kind.startswith("fecha"):
                    spec["formato"] = c.fmt
                if c.decimal == "." and kind in ("entero", "decimal"):
                    spec["decimal"] = "."
                if yes(r["Puede venir vacía"]) or c.source == SHEET_COLUMN:
                    spec["opcional"] = True
                columns[r["Nombre en la base"]] = spec
            entry = {"tabla": row["Nombre de la tabla"], "archivo": t.files}
            if t.sheets != [None]:
                entry["hoja"] = t.sheets if len(t.sheets) > 1 else t.sheets[0]
            if len(set(t.header_rows.values())) > 1:
                entry["fila_encabezado"] = t.header_rows
            elif t.header_row != 1:
                entry["fila_encabezado"] = t.header_row
            entry["omitir_totales"] = True
            if t.csv:
                entry["csv"] = t.csv
            tables.append({**entry, "columnas": columns})
        return dump({"esquema": self.company, "ddl": "esquema.sql", "directorio": f"data/{self.company}/planillas",
                     "csv": {"separador": ";", "decimal": ",", "fecha": "%d-%m-%Y", "codificacion": "utf-8-sig",
                             "vacios": EMPTY_MARKS}, "tablas": tables})

    def schema_sql(self) -> str:
        s = self.company
        out = [f"DROP SCHEMA IF EXISTS {s} CASCADE;", f"CREATE SCHEMA {s};",
               f"COMMENT ON SCHEMA {s} IS {quote(self.name + ': ' + self.about)};"]
        for t, row in self.tables:
            name = row["Nombre de la tabla"]
            lines, comments = [], []
            for c, r, kind in self.columns[name]:
                db = r["Nombre en la base"]
                required = "" if yes(r["Puede venir vacía"]) or c.source == SHEET_COLUMN else " NOT NULL"
                lines.append(f"    {db} {SQL_TYPES[kind]}{required}")
                parts = [r["Qué significa"]]
                if slug(c.source) != db and c.source != SHEET_COLUMN:
                    parts.append(f"En la planilla: {c.source}")
                if c.source == SHEET_COLUMN and not r["Qué significa"]:
                    parts.append("Hoja de la planilla de donde salió la fila")
                if kind == "codigo":
                    parts.append("Código que reemplaza un dato personal; sirve para contar y cruzar")
                if kind == "mes":
                    parts.append("Primer día del mes")
                if r["Se une con"]:
                    parts.append(f"Se une con {s}.{r['Se une con']}")
                text = ". ".join(one_line(p).rstrip(".") for p in parts if p)
                if text:
                    comments.append(f"COMMENT ON COLUMN {s}.{name}.{db} IS {quote(text)};")
            about = one_line(row["Qué contiene cada fila"]) or f"Datos de {t.pattern}"
            out += ["", f"CREATE TABLE {s}.{name} (", ",\n".join(lines), ");",
                    f"COMMENT ON TABLE {s}.{name} IS {quote(about)};", *comments]
        return "\n".join(out) + "\n"

    def semantics_yml(self) -> str:
        conventions = {
            "periodos": "«Hoy» es CURRENT_DATE. «Este mes», «el mes pasado», «este año» se calculan desde CURRENT_DATE "
                        "con date_trunc. Cada columna de fecha dice desde y hasta cuándo hay datos: si la pregunta no "
                        "dice periodo, usa todos los datos.",
            "textos": "Para buscar un nombre o una palabra dentro de un texto usa ILIKE con % a ambos lados. Los valores "
                      "que aparecen en el esquema se escriben exactamente igual.",
            "dinero": "Los montos están en pesos chilenos, salvo que la columna diga otra moneda."}
        for term, meaning in self.definitions:
            conventions[term] = meaning
        return dump({"version": 1, "rango_fechas": True, "convenciones": conventions, "metricas": self.measures})

    def domain_yml(self, documents: bool) -> str:
        names = ", ".join(row["Nombre de la tabla"] for _, row in self.tables)
        areas = {a: t for a, t in self.area_tables.items() if a != "gerencia"}
        spec = {
            "nombre": self.name, "esquema": self.company, "modelo_id": f"asistente-{self.company.replace('_', '-')}",
            "modelo_nombre": f"Asistente {self.name}", "descripcion": f"{self.name} ({self.about.rstrip('.')})",
            "descripcion_datos": f"la base de datos de la empresa: {names}",
            "descripcion_documentos": "documentos de texto de la empresa" if documents else "",
            "areas": {"gerencia": "todas", **{a: sorted(set(t)) for a, t in areas.items()}},
            "grupos_documentos": {"*": ["todos"], **{a: ["todos", a] for a in self.areas}} if documents else {},
            "nombres_publicos": [self.name], "fuente": f"base de datos de {self.name}",
            "sugerencias": [q["Pregunta"] for q in self.questions if plain(q["Respuesta correcta"]) != "sin acceso"][:4],
            "open_webui": {"grupos": self.areas,
                           "descripcion": "Pregunta por las cifras de la empresa. Cada área ve solo lo suyo."}}
        return dump(spec)

    def write(self) -> list[str]:
        """Escribe los cuatro archivos; devuelve los que no tocó porque alguien los editó a mano."""
        if self.errors:
            raise CompanyError("La ficha tiene problemas")
        folder = domain_dir(self.company)
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").touch()
        mark, manual = MARK.format(company=self.company), []
        for name, text, comment in (("carga.yml", self.load_yml(), "#"), ("esquema.sql", self.schema_sql(), "--"),
                                    ("semantica.yml", self.semantics_yml(), "#"),
                                    ("dominio.yml", self.domain_yml((folder / "documentos.jsonl").exists()), "#")):
            path = folder / name
            if path.exists() and mark not in path.read_text(encoding="utf-8").split("\n", 1)[0]:
                manual.append(name)
                continue
            path.write_text(f"{comment} {mark}\n{text}", encoding="utf-8")
        return manual


def dump(data: dict) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000)
