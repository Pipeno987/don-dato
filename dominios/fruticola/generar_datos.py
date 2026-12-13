"""Genera los datos FICTICIOS de Frutícola Las Vertientes, como planillas exportadas de su ERP.

Salida (data/fruticola/planillas/, fuera de git):
  maestros.xlsx            temporadas, especies, variedades, predios, cuarteles, cuadrillas, clientes
  personal.xlsx            trabajadores (con RUT y nombre ficticios)
  cosecha_<temporada>.csv  una fila por trabajador, día y cuartel
  pagos_trato_<temporada>.csv
  recepciones.csv, procesos.csv, calidad.csv, embarques.csv, ventas.csv, liquidaciones.csv,
  costos.csv, dolar.csv
Formato de los CSV, como los exporta un ERP chileno: separador ';', coma decimal, fechas dd-mm-aaaa, UTF-8 con BOM.

Es determinista (semilla fija): dos corridas dan los mismos archivos. Magnitudes en docs/FRUTICOLA.md.
Uso:  uv run python -m dominios.fruticola.generar_datos
"""

from __future__ import annotations

import csv
import math
import random
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from faker import Faker
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "fruticola" / "planillas"
SEED = 2026

SEASONS = ["2023-24", "2024-25", "2025-26"]
# Año nuevo chino (los precios de la cereza caen si la fruta llega después)
LUNAR_NEW_YEAR = {"2023-24": date(2024, 2, 10), "2024-25": date(2025, 1, 29), "2025-26": date(2026, 2, 17)}
# Lluvia en plena cosecha de cereza 2025-26: partidura y menos exportable
RAIN = (date(2025, 12, 11), date(2025, 12, 16))

SPECIES = {
    #           unidad, kg/unidad, caja kg, ha, exportable, desecho, pago: (por, tarifas por temporada), jornada
    "cereza":   dict(unit="balde", kg_unit=6.0, box=5.0, ha=90, export=0.80, waste=0.05,
                     pay_by="kilo", rates=(330, 350, 370), prod=(110, 30)),
    "arandano": dict(unit="bandeja", kg_unit=2.0, box=1.5, ha=40, export=0.86, waste=0.04,
                     pay_by="kilo", rates=(650, 690, 720), prod=(45, 12)),
    "manzana":  dict(unit="bin", kg_unit=400.0, box=18.0, ha=80, export=0.70, waste=0.06,
                     pay_by="bin", rates=(11000, 11800, 12500), prod=(5.0, 1.2)),
    "kiwi":     dict(unit="bin", kg_unit=380.0, box=10.0, ha=40, export=0.82, waste=0.05,
                     pay_by="bin", rates=(8500, 9000, 9500), prod=(6.0, 1.5)),
}
SEASON_YIELD = {"cereza": (1.0, 1.12, 0.92), "arandano": (1.0, 1.05, 0.97),
                "manzana": (1.0, 0.95, 1.04), "kiwi": (1.0, 1.08, 0.90)}

# variedad: especie, época, cuarteles, kg/ha, ventana de cosecha ((mes, día, año relativo) inicio, fin)
VARIETIES = {
    "Santina":     ("cereza", "temprana", 4, 9000, ((11, 12, 0), (12, 5, 0))),
    "Lapins":      ("cereza", "media", 5, 12000, ((12, 1, 0), (12, 28, 0))),
    "Kordia":      ("cereza", "media", 4, 9500, ((12, 8, 0), (1, 5, 1))),
    "Regina":      ("cereza", "tardia", 4, 10000, ((12, 18, 0), (1, 18, 1))),
    "Duke":        ("arandano", "temprana", 3, 11000, ((11, 20, 0), (12, 25, 0))),
    "Legacy":      ("arandano", "media", 4, 13000, ((12, 15, 0), (2, 10, 1))),
    "Brigitta":    ("arandano", "tardia", 2, 12000, ((1, 5, 1), (2, 25, 1))),
    "Gala":        ("manzana", "temprana", 5, 55000, ((2, 5, 1), (3, 5, 1))),
    "Fuji":        ("manzana", "media", 4, 60000, ((3, 25, 1), (4, 25, 1))),
    "Cripps Pink": ("manzana", "tardia", 4, 58000, ((4, 10, 1), (5, 10, 1))),
    "Hayward":     ("kiwi", "media", 7, 26000, ((4, 1, 1), (5, 15, 1))),
}
PREDIOS = [("LV", "Las Vertientes", "San Clemente", ("cereza", "arandano")),
           ("EB", "El Boldo", "San Clemente", ("manzana",)),
           ("SE", "Santa Elena", "Molina", ("kiwi",))]
TRAINING = {"cereza": ["KGB", "UFO", "eje central"], "arandano": ["arbusto"],
            "manzana": ["eje central", "tall spindle"], "kiwi": ["parrón"]}
SPACING = {"cereza": ["4 x 1,5", "4,5 x 2", "4 x 1"], "arandano": ["3 x 0,8", "3 x 1"],
           "manzana": ["4 x 1", "3,5 x 0,8"], "kiwi": ["5 x 2,5", "4,5 x 3"]}
PLANTED = {"cereza": (2012, 2020), "arandano": (2010, 2016), "manzana": (2005, 2015), "kiwi": (2000, 2010)}

CALIBERS = {
    "cereza": {"L": 0.03, "XL": 0.12, "J": 0.30, "2J": 0.33, "3J": 0.17, "4J": 0.05},
    "arandano": {"regular": 0.25, "large": 0.40, "jumbo": 0.25, "superjumbo": 0.10},
    "manzana": {"80": 0.08, "88": 0.14, "100": 0.22, "113": 0.22, "125": 0.17, "138": 0.11, "150": 0.06},
    "kiwi": {"25": 0.06, "27": 0.12, "30": 0.22, "33": 0.25, "36": 0.20, "39": 0.10, "42": 0.05},
}
CALIBER_PRICE = {
    "cereza": {"L": 0.55, "XL": 0.75, "J": 0.95, "2J": 1.15, "3J": 1.35, "4J": 1.55},
    "arandano": {"regular": 0.85, "large": 1.0, "jumbo": 1.12, "superjumbo": 1.25},
    "manzana": {"80": 1.12, "88": 1.08, "100": 1.04, "113": 1.0, "125": 0.96, "138": 0.92, "150": 0.88},
    "kiwi": {"25": 1.12, "27": 1.08, "30": 1.04, "33": 1.0, "36": 0.96, "39": 0.92, "42": 0.88},
}
# Precio en destino por caja (USD) por temporada
BASE_PRICE = {"cereza": (35.0, 24.0, 31.0), "arandano": (10.5, 9.5, 10.0),
              "manzana": (19.0, 18.0, 19.5), "kiwi": (12.5, 11.5, 13.0)}
NATIONAL_PRICE = {"cereza": 900, "arandano": 1500, "manzana": 250, "kiwi": 350}  # CLP/kg, comercial
MARKETS = {"cereza": {"China": 0.85, "Estados Unidos": 0.08, "Europa": 0.04, "Latinoamérica": 0.03},
           "arandano": {"Estados Unidos": 0.55, "Europa": 0.30, "China": 0.15},
           "manzana": {"Latinoamérica": 0.40, "Europa": 0.30, "Estados Unidos": 0.15, "China": 0.15},
           "kiwi": {"Europa": 0.45, "China": 0.25, "Latinoamérica": 0.20, "Estados Unidos": 0.10}}
MARKET_PRICE = {"China": 1.0, "Estados Unidos": 1.05, "Europa": 1.0, "Latinoamérica": 0.85}
CONTAINER_BOXES = {"cereza": 4000, "arandano": 4800, "manzana": 1100, "kiwi": 2000}
CLIENTS = [
    ("CN01", "Guangzhou Hengfeng Fruit Co.", "China", "China", "consignacion"),
    ("CN02", "Shanghai Jinyuan Imports Ltd.", "China", "China", "consignacion"),
    ("CN03", "Shenzhen Ruiguo Trading Co.", "China", "China", "consignacion"),
    ("CN04", "Beijing Lvzhou Fresh Co.", "China", "China", "consignacion"),
    ("US01", "Delaware Valley Produce LLC", "Estados Unidos", "Estados Unidos", "firme"),
    ("US02", "Pacific Coast Berry Imports Inc.", "Estados Unidos", "Estados Unidos", "consignacion"),
    ("US03", "Sunbelt Fresh Distributors Inc.", "Estados Unidos", "Estados Unidos", "firme"),
    ("EU01", "Van der Meer Fruit Import B.V.", "Países Bajos", "Europa", "consignacion"),
    ("EU02", "Hollandia Versgroep B.V.", "Países Bajos", "Europa", "firme"),
    ("EU03", "Thames Fresh Produce Ltd.", "Reino Unido", "Europa", "firme"),
    ("LA01", "Frutas del Valle Andino S.A.S.", "Colombia", "Latinoamérica", "firme"),
    ("LA02", "Hortifruti Paulista Ltda.", "Brasil", "Latinoamérica", "firme"),
    ("NA01", "Comercializadora Lo Valledor Sur SpA", "Chile", "Nacional", "nacional"),
    ("NA02", "Distribuidora Frutícola del Maule Ltda.", "Chile", "Nacional", "nacional"),
    ("NA03", "Agroindustrial Río Claro SpA", "Chile", "Nacional", "nacional"),
]
DESTINATIONS = {  # mercado: [(puerto, país, días de tránsito marítimo)]
    "China": [("Shanghái", "China", (28, 34)), ("Cantón (Nansha)", "China", (26, 32))],
    "Estados Unidos": [("Filadelfia", "Estados Unidos", (18, 22)), ("Los Ángeles", "Estados Unidos", (15, 19))],
    "Europa": [("Róterdam", "Países Bajos", (25, 30)), ("London Gateway", "Reino Unido", (26, 31))],
    "Latinoamérica": [("Buenaventura", "Colombia", (8, 11)), ("Santos", "Brasil", (12, 15))],
}
FREIGHT = {"China": (7500, 6000, 6500), "Estados Unidos": (5500, 5300, 5600),
           "Europa": (6000, 5800, 6100), "Latinoamérica": (3000, 2900, 3100)}
SHIPS = ["Cap Lircay", "Maule Express", "Pacific Cerezo", "Andes Reefer", "Austral Bay", "Rapel Star",
         "Itata Bridge", "Ruta del Pacífico", "Cordillera Spirit", "Mataquito"]
CONTRACTORS = ["Servicios Agrícolas Río Lircay SpA", "Contratista Los Maitenes Ltda.",
               "Agroservicios El Parrón SpA", "Mano de Obra Agrícola Ruta 115 SpA"]
COMMUNES = ["San Clemente", "San Clemente", "San Clemente", "Talca", "Talca", "Pencahue", "Molina",
            "Maule", "Pelarco", "Río Claro"]
NATIONALITIES = [("Chilena", 0.70, "es_CL"), ("Venezolana", 0.12, "es_CO"), ("Haitiana", 0.08, "fr_FR"),
                 ("Boliviana", 0.05, "es_ES"), ("Peruana", 0.03, "es_ES"), ("Colombiana", 0.02, "es_CO")]
# Costo anual de campo por hectárea sin cosecha (CLP, temporada 2023-24; +4% por temporada)
COST_HA = {"cereza": 9_500_000, "arandano": 11_000_000, "manzana": 7_000_000, "kiwi": 6_000_000}
# partida: (tipo, participación, meses de la temporada en que se gasta: 1 = julio … 12 = junio)
ITEMS = {
    "poda": ("labor", 0.15, (1, 2, 12)),
    "raleo": ("labor", 0.08, (4, 5)),
    "fertilizacion": ("insumo", 0.15, (3, 4, 5, 6, 9)),
    "fitosanitarios": ("insumo", 0.18, (3, 4, 5, 6, 7, 8)),
    "riego": ("insumo", 0.10, (4, 5, 6, 7, 8, 9)),
    "control de heladas": ("insumo", 0.06, (2, 3, 4)),
    "mano de obra permanente": ("labor", 0.18, tuple(range(1, 13))),
    "maquinaria": ("labor", 0.10, tuple(range(1, 13))),
}


def season_index(s: str) -> int:
    return SEASONS.index(s)


def season_year(s: str) -> int:
    return int(s[:4])


def rut_dv(n: int) -> str:
    total, factor = 0, 2
    for d in reversed(str(n)):
        total += int(d) * factor
        factor = 2 if factor == 7 else factor + 1
    r = 11 - total % 11
    return "0" if r == 11 else "K" if r == 10 else str(r)


def rut_text(n: int) -> str:
    return f"{n:,}".replace(",", ".") + "-" + rut_dv(n)


def dec(x: float, nd: int = 1) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def dmy(d: date) -> str:
    return d.strftime("%d-%m-%Y")


@dataclass
class Worker:
    id: int
    rut: int
    name: str
    sex: str
    nationality: str
    commune: str
    kind: str
    crew: str | None
    skill: float = 1.0


@dataclass
class Lot:
    code: str
    day: date
    season: str
    block: str
    kilos: float
    containers: int
    species: str
    variety: str


@dataclass
class State:
    rng: random.Random
    blocks: list[dict] = field(default_factory=list)
    workers: list[Worker] = field(default_factory=list)
    harvest: list[tuple] = field(default_factory=list)
    payments: list[tuple] = field(default_factory=list)
    lots: list[Lot] = field(default_factory=list)
    processes: list[tuple] = field(default_factory=list)
    quality: list[tuple] = field(default_factory=list)
    shipments: list[tuple] = field(default_factory=list)
    sales: list[tuple] = field(default_factory=list)
    settlements: list[tuple] = field(default_factory=list)
    costs: list[tuple] = field(default_factory=list)
    fx: dict[date, float] = field(default_factory=dict)


def make_blocks(st: State) -> None:
    rng = st.rng
    for predio, _, _, species in PREDIOS:
        n = 0
        for sp in species:
            vs = [(v, cfg) for v, cfg in VARIETIES.items() if cfg[0] == sp]
            count = sum(cfg[2] for _, cfg in vs)
            weights = [rng.uniform(0.7, 1.3) for _ in range(count)]
            scale = SPECIES[sp]["ha"] / sum(weights)
            i = 0
            for v, cfg in vs:
                for _ in range(cfg[2]):
                    n += 1
                    lo, hi = PLANTED[sp]
                    year = rng.randint(lo, hi)
                    young = 0.75 if sp == "cereza" and year >= 2018 else 1.0
                    st.blocks.append(dict(
                        code=f"{predio}-{n:02d}", predio=predio, species=sp, variety=v,
                        ha=round(weights[i] * scale, 2), year=year,
                        training=rng.choice(TRAINING[sp]), spacing=rng.choice(SPACING[sp]),
                        factor=max(0.6, rng.gauss(1.0, 0.12)) * young))
                    i += 1


def make_workers(st: State) -> list[tuple]:
    rng = st.rng
    fakers = {loc: Faker(loc) for _, _, loc in NATIONALITIES}
    for loc, f in fakers.items():
        f.seed_instance(SEED + len(loc))
    crews = [(f"C{i:02d}", f"Cuadrilla propia {i}", None, True) for i in range(1, 9)]
    for i in range(9, 25):
        c = CONTRACTORS[(i - 9) % 4]
        crews.append((f"C{i:02d}", f"Cuadrilla {i} ({c.split()[-2]})", c, False))
    used: set[int] = set()

    def person(kind: str, crew: str | None) -> Worker:
        r = rng.random()
        acc = 0.0
        for nat, p, loc in NATIONALITIES:
            acc += p
            if r <= acc:
                break
        if kind == "permanente":
            nat, loc = "Chilena", "es_CL"
        sex = "mujer" if rng.random() < (0.2 if kind == "permanente" else 0.45) else "hombre"
        f = fakers[loc]
        first = f.first_name_female() if sex == "mujer" else f.first_name_male()
        name = f"{first} {f.last_name()} {f.last_name()}" if loc.startswith("es") else f"{first} {f.last_name()}"
        while True:
            # Cuerpos sobre 50 millones (los de personas naturales + 50.000.000): no pueden ser de alguien real.
            n = rng.randint(76_000_000, 78_900_000) if nat != "Chilena" else rng.randint(56_000_000, 72_500_000)
            if n not in used:
                used.add(n)
                break
        return Worker(len(st.workers) + 1, n, name, sex, nat, rng.choice(COMMUNES), kind, crew,
                      skill=max(0.55, rng.gauss(1.0, 0.18)))

    for _ in range(25):
        st.workers.append(person("permanente", None))
    for _ in range(1000):
        st.workers.append(person("temporero", rng.choice(crews)[0]))
    return crews


def window(variety: str, season: str) -> tuple[date, date]:
    y = season_year(season)
    (m1, d1, a1), (m2, d2, a2) = VARIETIES[variety][4]
    return date(y + a1, m1, d1), date(y + a2, m2, d2)


def harvest(st: State) -> None:
    rng = st.rng
    temps = [w for w in st.workers if w.kind == "temporero"]
    row_id = 0
    lot_n = defaultdict(int)
    for s in SEASONS:
        si = season_index(s)
        active = rng.sample(temps, 650)  # los que vuelven esa temporada
        # kilos objetivo por cuartel y día
        plan: dict[date, list[tuple[dict, float]]] = defaultdict(list)
        for b in st.blocks:
            sp = b["species"]
            target = b["ha"] * VARIETIES[b["variety"]][3] * b["factor"] * SEASON_YIELD[sp][si] * rng.gauss(1, 0.06)
            start, end = window(b["variety"], s)
            shift = rng.randint(-3, 3)
            start, end = start + timedelta(days=shift), end + timedelta(days=shift)
            days = [start + timedelta(d) for d in range((end - start).days + 1)]
            days = [d for d in days if d.weekday() != 6]  # sin domingos
            mid = (len(days) - 1) / 2
            weights = [math.exp(-((i - mid) / (len(days) / 3.2)) ** 2) * rng.uniform(0.8, 1.2) for i in range(len(days))]
            # Pasadas: algunos días el cuartel no se cosecha
            weights = [w if rng.random() > 0.25 else 0.0 for w in weights]
            tot = sum(weights) or 1
            for d, w in zip(days, weights):
                if w > 0:
                    plan[d].append((b, target * w / tot))
        for d in sorted(plan):
            pool = active[:]
            rng.shuffle(pool)
            for b, kilos_day in plan[d]:
                sp = b["species"]
                cfg = SPECIES[sp]
                mean, sd = cfg["prod"]
                done, lot_kilos, lot_units = 0.0, 0.0, 0.0
                while done < kilos_day and pool:
                    w = pool.pop()
                    q = min(mean + 2.5 * sd, max(mean * 0.3, rng.gauss(mean, sd) * w.skill))
                    if cfg["pay_by"] == "bin":
                        units = max(1.0, round(q * 2) / 2)
                        kilos = round(units * cfg["kg_unit"] * rng.uniform(0.96, 1.04), 1)
                        paid = units
                    else:
                        kilos = round(q, 1)
                        units = round(kilos / cfg["kg_unit"], 1)
                        paid = kilos
                    row_id += 1
                    st.harvest.append((row_id, d, s, b["code"], w.id, w.crew, units, kilos))
                    rate = cfg["rates"][si]
                    st.payments.append((d, s, w.id, w.crew, sp, paid, rate, round(paid * rate), b["code"]))
                    done += kilos
                    lot_kilos += kilos
                    lot_units += units
                if lot_kilos:
                    lot_n[s] += 1
                    code = f"R{s[2:4]}{s[5:7]}-{lot_n[s]:05d}"
                    containers = math.ceil(lot_units) if cfg["unit"] == "bin" else math.ceil(lot_kilos / 6.0)
                    st.lots.append(Lot(code, d, s, b["code"], round(lot_kilos * rng.uniform(0.993, 0.999), 1),
                                       containers, sp, b["variety"]))


def pack(st: State) -> dict:
    """Proceso en packing y control de calidad. Devuelve el inventario exportable por especie, temporada y semana."""
    rng = st.rng
    proc_id = 0
    inventory: dict = defaultdict(lambda: defaultdict(float))  # (s, sp, lunes) -> {(variedad, calibre): cajas}
    national: dict = defaultdict(float)  # (s, sp, variedad, lunes) -> kilos comerciales
    for lot in st.lots:
        cfg = SPECIES[lot.species]
        rain = lot.species == "cereza" and RAIN[0] <= lot.day <= RAIN[1] + timedelta(days=4)
        exp = min(0.95, max(0.35, rng.gauss(cfg["export"] - (0.24 if rain else 0.0), 0.04)))
        waste = min(0.2, max(0.01, rng.gauss(cfg["waste"] + (0.06 if rain else 0.0), 0.015)))
        com = max(0.0, 1 - exp - waste)
        day = lot.day + timedelta(days=rng.choice((0, 0, 1)))
        week = day - timedelta(days=day.weekday())
        cal = CALIBERS[lot.species]
        big = 1.25 if lot.variety in ("Regina", "Kordia") else 1.0
        ws = {c: p * rng.uniform(0.8, 1.2) * (big if i >= len(cal) // 2 else 1) for i, (c, p) in enumerate(cal.items())}
        tw = sum(ws.values())
        export_kilos = lot.kilos * exp
        for c, w in ws.items():
            boxes = round(export_kilos * w / tw / cfg["box"])
            if boxes <= 0:
                continue
            proc_id += 1
            st.processes.append((proc_id, lot.code, day, "exportacion", c, boxes, round(boxes * cfg["box"], 1)))
            inventory[(lot.season, lot.species, week)][(lot.variety, c)] += boxes
        for cat, share in (("comercial", com), ("desecho", waste)):
            proc_id += 1
            st.processes.append((proc_id, lot.code, day, cat, None, None, round(lot.kilos * share, 1)))
        national[(lot.season, lot.species, lot.variety, week)] += lot.kilos * com
        # control de calidad
        if lot.species in ("cereza", "arandano"):
            firm, unit = (rng.gauss(250 if rain else 290, 22) if lot.species == "cereza" else rng.gauss(190, 15)), "g/mm"
        else:
            firm, unit = (rng.gauss(17, 1.2) if lot.species == "manzana" else rng.gauss(14.5, 1.5)), "lb"
        brix = {"cereza": (19.5, 1.5), "arandano": (13, 1), "manzana": (13.5, 0.8), "kiwi": (7, 0.6)}[lot.species]
        soft = max(0, rng.gauss(2.0, 1.0))
        crack = max(0, rng.gauss(12, 4) if rain else rng.gauss(2.0, 1.0)) if lot.species == "cereza" else max(0, rng.gauss(0.6, 0.4))
        rot = max(0, rng.gauss(0.8, 0.5))
        other = max(0, rng.gauss(1.5, 0.7))
        st.quality.append((lot.code, lot.day, round(firm, 1), unit, round(rng.gauss(*brix), 1), round(soft, 1),
                           round(crack, 1), round(rot, 1), round(soft + crack + rot + other, 1)))
    return {"inventory": inventory, "national": national}


def fx_rates(st: State) -> None:
    rng = st.rng
    d, v = date(2023, 7, 3), 805.0
    targets = [(date(2024, 6, 30), 935.0), (date(2025, 6, 30), 950.0), (date(2026, 10, 31), 925.0)]
    for t_end, t_val in targets:
        while d <= t_end:
            if d.weekday() < 5:
                days_left = max(1, (t_end - d).days)
                v += (t_val - v) / days_left * 1.5 + rng.gauss(0, 4.5)
                st.fx[d] = round(v, 2)
            d += timedelta(days=1)


def fx_on(st: State, d: date) -> float:
    while d not in st.fx:
        d -= timedelta(days=1)
    return st.fx[d]


def ship(st: State, packed: dict) -> None:
    rng = st.rng
    clients_by_market = defaultdict(list)
    for c in CLIENTS:
        clients_by_market[c[3]].append(c)
    sale_id = 0
    ship_n = defaultdict(int)
    inventory = packed["inventory"]
    carry: dict = defaultdict(lambda: defaultdict(float))
    for key in sorted(inventory, key=lambda k: (k[0], k[1], k[2])):
        s, sp, week = key
        si = season_index(s)
        stock = carry[(s, sp)]
        for k, v in inventory[key].items():
            stock[k] += v
        cap = CONTAINER_BOXES[sp]
        total = sum(stock.values())
        if total < cap and week < max(w for (s2, sp2, w) in inventory if s2 == s and sp2 == sp):
            continue  # se junta con la semana siguiente
        season_start = min(w for (s2, sp2, w) in inventory if s2 == s and sp2 == sp)
        early_air = sp == "cereza" and (week - season_start).days < 14
        n_containers = max(1, round(total / cap))
        markets = list(MARKETS[sp].items())
        for _ in range(n_containers):
            remaining = sum(stock.values())
            if remaining <= 0:
                break
            market = rng.choices([m for m, _ in markets], [p for _, p in markets])[0]
            client = rng.choice(clients_by_market[market])
            air = early_air and market == "China" and rng.random() < 0.6
            size = min(remaining, 1500 if air else cap)
            port, country, (t1, t2) = rng.choice(DESTINATIONS[market])
            zarpe = week + timedelta(days=rng.randint(2, 6))
            if air:
                port, transit = {"China": "Shanghái (PVG)"}.get(market, port), rng.randint(2, 3)
                origin, vessel, box = "Aeropuerto de Santiago", None, f"045-{rng.randint(10_000_000, 99_999_999)}"
            else:
                transit = rng.randint(t1, t2) - (5 if sp == "cereza" and market == "China" else 0)  # Cherry Express
                origin = rng.choice(("San Antonio", "Valparaíso"))
                vessel, box = rng.choice(SHIPS), f"LVFU{rng.randint(1_000_000, 9_999_999)}"
            arribo = zarpe + timedelta(days=transit)
            ship_n[s] += 1
            code = f"EMB-{s[2:4]}{s[5:7]}-{ship_n[s]:04d}"
            st.shipments.append((code, s, sp, client[0], "aerea" if air else "maritima", box, origin, port,
                                 country, vessel, zarpe, arribo))
            # líneas de venta: proporcional al inventario
            share = size / remaining
            lines = []
            for (var, cal), boxes in list(stock.items()):
                take = round(boxes * share)
                if take <= 0:
                    continue
                stock[(var, cal)] -= take
                price = BASE_PRICE[sp][si] * CALIBER_PRICE[sp][cal] * MARKET_PRICE[market] * rng.gauss(1, 0.05)
                if sp == "cereza" and market == "China":
                    lny = LUNAR_NEW_YEAR[s]
                    price *= 1.15 if arribo < lny - timedelta(days=10) else (1.0 if arribo <= lny + timedelta(days=7) else 0.65)
                if sp == "arandano":
                    price *= 1.3 if zarpe.month in (11, 12) else 0.9
                modality = client[4]
                if modality == "firme":
                    price *= 0.80  # precio FOB, sin flete ni gastos en destino
                lines.append([var, cal, take, round(price, 2)])
            if not lines:
                continue
            gross = sum(l[2] * l[3] for l in lines)
            kilos = sum(l[2] for l in lines) * SPECIES[sp]["box"]
            if client[4] == "consignacion":
                commission = gross * 0.08
                freight = kilos * rng.uniform(4.2, 4.8) if air else FREIGHT[market][si] * rng.uniform(0.95, 1.05)
                dest = gross * rng.uniform(0.05, 0.07) + 1200
                settle = arribo + timedelta(days=rng.randint(35, 70))
            else:
                commission = freight = dest = 0.0
                settle = zarpe + timedelta(days=rng.randint(25, 40))
            net = gross - commission - freight - dest
            st.settlements.append((code, settle, round(gross, 2), round(commission, 2), round(freight, 2),
                                   round(dest, 2), round(net, 2)))
            for var, cal, take, price in lines:
                sale_id += 1
                amount = take * price
                st.sales.append((sale_id, s, zarpe, code, client[0], sp, var, cal, client[4], take,
                                 round(take * SPECIES[sp]["box"], 1), price, round(amount, 2),
                                 round(net * amount / gross, 2), None, None))
    # Ventas nacionales de fruta comercial: una línea semanal por variedad
    nationals = [c for c in CLIENTS if c[3] == "Nacional"]
    for (s, sp, var, week), kilos in sorted(packed["national"].items(), key=lambda kv: (kv[0][0], kv[0][3], kv[0][2])):
        if kilos < 50:
            continue
        sale_id += 1
        client = rng.choice(nationals)
        price = round(NATIONAL_PRICE[sp] * (1 + 0.04 * season_index(s)) * rng.gauss(1, 0.08))
        st.sales.append((sale_id, s, week + timedelta(days=5), None, client[0], sp, var, None, "nacional",
                         None, round(kilos, 1), None, None, None, price, round(kilos * price)))


def costs(st: State) -> None:
    rng = st.rng
    cost_id = 0
    harvest_pay: dict = defaultdict(int)  # (s, cuartel, mes) -> CLP
    for d, s, _, _, _, _, _, amount, block in st.payments:
        harvest_pay[(s, block, date(d.year, d.month, 1))] += amount
    for s in SEASONS:
        si = season_index(s)
        y = season_year(s)
        months = [date(y + (1 if m > 6 else 0), (m + 6 - 1) % 12 + 1, 1) for m in range(1, 13)]
        for b in st.blocks:
            annual = COST_HA[b["species"]] * b["ha"] * (1.04 ** si) * rng.gauss(1, 0.06)
            for item, (kind, share, ms) in ITEMS.items():
                if item == "raleo" and b["species"] == "arandano":
                    continue
                if item == "control de heladas" and b["species"] == "manzana":
                    continue
                for m in ms:
                    cost_id += 1
                    amount = round(annual * share / len(ms) * rng.gauss(1, 0.1))
                    st.costs.append((cost_id, s, months[m - 1], b["code"], item, kind, amount))
            for mon in months:
                amount = harvest_pay.get((s, b["code"], mon))
                if amount:
                    cost_id += 1
                    st.costs.append((cost_id, s, mon, b["code"], "cosecha", "labor", amount))


def write_csv(name: str, header: list[str], rows) -> int:
    with (OUT / name).open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(header)
        n = 0
        for r in rows:
            w.writerow(r)
            n += 1
    return n


def write_files(st: State, crews: list[tuple]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    def sheet(title: str, header: list[str], rows) -> None:
        ws = wb.create_sheet(title)
        ws.append(header)
        for r in rows:
            ws.append(list(r))

    sheet("Temporadas", ["Temporada", "Inicio", "Término"],
          [(s, date(season_year(s), 7, 1), date(season_year(s) + 1, 6, 30)) for s in SEASONS])
    sheet("Especies", ["Especie", "Unidad cosecha", "Kg por unidad", "Caja estándar (kg)"],
          [(sp, c["unit"], c["kg_unit"], c["box"]) for sp, c in SPECIES.items()])
    sheet("Variedades", ["Variedad", "Especie", "Época"], [(v, c[0], c[1]) for v, c in VARIETIES.items()])
    sheet("Predios", ["Código", "Nombre", "Comuna"], [(p[0], p[1], p[2]) for p in PREDIOS])
    sheet("Cuarteles", ["Código", "Predio", "Especie", "Variedad", "Hectáreas", "Año plantación", "Conducción", "Marco"],
          [(b["code"], b["predio"], b["species"], b["variety"], b["ha"], b["year"], b["training"], b["spacing"])
           for b in st.blocks])
    sheet("Cuadrillas", ["Código", "Nombre", "Contratista", "Propia"],
          [(c[0], c[1], c[2], "Sí" if c[3] else "No") for c in crews])
    sheet("Clientes", ["Código", "Razón social", "País", "Mercado", "Condición"], CLIENTS)
    wb.save(OUT / "maestros.xlsx")

    wb = Workbook()
    ws = wb.active
    ws.title = "Personal"
    ws.append(["Ficha", "RUT", "Nombre completo", "Sexo", "Nacionalidad", "Comuna", "Tipo contrato", "Cuadrilla"])
    for w in st.workers:
        ws.append([w.id, rut_text(w.rut), w.name, "M" if w.sex == "mujer" else "H", w.nationality, w.commune,
                   w.kind.capitalize(), w.crew])
    wb.save(OUT / "personal.xlsx")

    ruts = {w.id: rut_text(w.rut) for w in st.workers}
    counts = {}
    for s in SEASONS:
        counts[f"cosecha_{s}"] = write_csv(
            f"cosecha_{s}.csv", ["Folio", "Fecha", "Temporada", "Cuartel", "RUT", "Cuadrilla", "Envases", "Kilos"],
            ((i, dmy(d), s2, b, ruts[w], c, dec(u), dec(k)) for i, d, s2, b, w, c, u, k in st.harvest if s2 == s))
        # pagos: una fila por trabajador y día (suma si cosechó en más de un cuartel)
        agg: dict = {}
        for d, s2, w, c, sp, units, rate, amount, _ in st.payments:
            if s2 != s:
                continue
            k = (d, w)
            if k in agg:
                agg[k][4] += units
                agg[k][6] += amount
            else:
                agg[k] = [d, w, c, sp, units, rate, amount]
        counts[f"pagos_trato_{s}"] = write_csv(
            f"pagos_trato_{s}.csv", ["Fecha", "Temporada", "RUT", "Cuadrilla", "Especie", "Unidades", "Tarifa", "Monto"],
            ((dmy(d), s, ruts[w], c, sp, dec(u), rate, amount) for d, w, c, sp, u, rate, amount in agg.values()))
    counts["recepciones"] = write_csv(
        "recepciones.csv", ["Lote", "Fecha", "Temporada", "Cuartel", "Kilos brutos", "Envases"],
        ((l.code, dmy(l.day), l.season, l.block, dec(l.kilos), l.containers) for l in st.lots))
    cat = {"exportacion": "Exportación", "comercial": "Comercial", "desecho": "Desecho"}
    counts["procesos"] = write_csv(
        "procesos.csv", ["Id", "Lote", "Fecha proceso", "Categoría", "Calibre", "Cajas", "Kilos"],
        ((i, l, dmy(d), cat[c], cal or "", "" if b is None else b, dec(k)) for i, l, d, c, cal, b, k in st.processes))
    counts["calidad"] = write_csv(
        "calidad.csv", ["Lote", "Fecha", "Firmeza", "Unidad", "Brix", "% Blandos", "% Partidura", "% Pudrición", "% Defectos"],
        ((l, dmy(d), dec(f), u, dec(b), dec(a), dec(p), dec(r), dec(t)) for l, d, f, u, b, a, p, r, t in st.quality))
    via = {"maritima": "Marítima", "aerea": "Aérea"}
    counts["embarques"] = write_csv(
        "embarques.csv", ["Embarque", "Temporada", "Especie", "Cliente", "Vía", "Contenedor/Guía", "Puerto embarque",
                          "Puerto destino", "País destino", "Nave", "Zarpe", "Arribo"],
        ((e[0], e[1], e[2], e[3], via[e[4]], e[5], e[6], e[7], e[8], e[9] or "", dmy(e[10]), dmy(e[11]))
         for e in st.shipments))
    mod = {"consignacion": "Consignación", "firme": "Firme", "nacional": "Nacional"}

    def opt(x, nd=2):
        return "" if x is None else dec(x, nd) if isinstance(x, float) else x

    counts["ventas"] = write_csv(
        "ventas.csv", ["Id", "Temporada", "Fecha", "Embarque", "Cliente", "Especie", "Variedad", "Calibre", "Modalidad",
                       "Cajas", "Kilos", "Precio caja USD", "Monto USD", "Retorno FOB USD", "Precio kilo CLP", "Monto CLP"],
        ((v[0], v[1], dmy(v[2]), v[3] or "", v[4], v[5], v[6], v[7] or "", mod[v[8]], opt(v[9]), dec(v[10]),
          opt(v[11]), opt(v[12]), opt(v[13]), opt(v[14]), opt(v[15])) for v in st.sales))
    counts["liquidaciones"] = write_csv(
        "liquidaciones.csv", ["Embarque", "Fecha liquidación", "Venta bruta USD", "Comisión USD", "Flete USD",
                              "Gastos destino USD", "Retorno FOB USD"],
        ((e, dmy(d), dec(g, 2), dec(c, 2), dec(f, 2), dec(x, 2), dec(n, 2)) for e, d, g, c, f, x, n in st.settlements))
    counts["costos"] = write_csv(
        "costos.csv", ["Id", "Temporada", "Mes", "Cuartel", "Partida", "Tipo", "Monto"],
        ((i, s, m.strftime("%m-%Y"), b, p, t, a) for i, s, m, b, p, t, a in st.costs))
    counts["dolar"] = write_csv("dolar.csv", ["Fecha", "Dólar observado"],
                                ((dmy(d), dec(v, 2)) for d, v in sorted(st.fx.items())))
    for k, v in counts.items():
        print(f"  {k:24s} {v:>8,} filas")


def main() -> int:
    st = State(random.Random(SEED))
    make_blocks(st)
    crews = make_workers(st)
    harvest(st)
    packed = pack(st)
    fx_rates(st)
    ship(st, packed)
    costs(st)
    write_files(st, crews)
    print(f"Planillas en {OUT.relative_to(ROOT)}  ({len(st.blocks)} cuarteles, {len(st.workers)} trabajadores)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
