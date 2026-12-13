-- Frutícola Las Vertientes (empresa FICTICIA): esquema de la base.
-- Los COMENTARIOS los lee el modelo: describen cada tabla y columna como las entendería alguien del negocio.
-- Lo crea `uv run python -m ingest.planillas fruticola` (borra y recrea el esquema antes de cargar).

DROP SCHEMA IF EXISTS fruticola CASCADE;
CREATE SCHEMA fruticola;
COMMENT ON SCHEMA fruticola IS 'Frutícola Las Vertientes (ficticia): productora y exportadora de cereza, arándano, manzana y kiwi, con packing propio.';

CREATE TABLE fruticola.temporadas (
    temporada text PRIMARY KEY,
    inicio    date NOT NULL,
    termino   date NOT NULL
);
COMMENT ON TABLE fruticola.temporadas IS 'Temporadas agrícolas, de julio a junio. La temporada 2024-25 incluye la cosecha de cereza de diciembre de 2024 y la de manzana de marzo de 2025.';
COMMENT ON COLUMN fruticola.temporadas.temporada IS 'Código de la temporada, p. ej. 2024-25';

CREATE TABLE fruticola.especies (
    especie            text PRIMARY KEY,
    unidad_cosecha     text NOT NULL,
    kilos_por_unidad   numeric(6,1) NOT NULL,
    caja_estandar_kg   numeric(5,2) NOT NULL
);
COMMENT ON TABLE fruticola.especies IS 'Especies frutales: cereza, arandano, manzana, kiwi (en minúsculas y sin tilde).';
COMMENT ON COLUMN fruticola.especies.unidad_cosecha IS 'Envase en que se cosecha y se paga el trato: balde (cereza), bandeja (arándano) o bin (manzana, kiwi)';
COMMENT ON COLUMN fruticola.especies.kilos_por_unidad IS 'Kilos aproximados de un envase de cosecha lleno';
COMMENT ON COLUMN fruticola.especies.caja_estandar_kg IS 'Kilos de la caja estándar de exportación de la especie (cereza 5, arándano 1,5, manzana 18, kiwi 10). Cajas equivalentes = kilos / caja_estandar_kg';

CREATE TABLE fruticola.variedades (
    variedad text PRIMARY KEY,
    especie  text NOT NULL REFERENCES fruticola.especies,
    epoca    text NOT NULL CHECK (epoca IN ('temprana', 'media', 'tardia'))
);
COMMENT ON TABLE fruticola.variedades IS 'Variedades plantadas (Santina, Lapins, Regina, Kordia, Duke, Legacy, Brigitta, Gala, Fuji, Cripps Pink, Hayward).';
COMMENT ON COLUMN fruticola.variedades.epoca IS 'Época de cosecha dentro de la especie: temprana, media o tardia';

CREATE TABLE fruticola.predios (
    predio text PRIMARY KEY,
    nombre text NOT NULL,
    comuna text NOT NULL
);
COMMENT ON TABLE fruticola.predios IS 'Predios (campos) de la empresa.';

CREATE TABLE fruticola.cuarteles (
    cuartel             text PRIMARY KEY,
    predio              text NOT NULL REFERENCES fruticola.predios,
    especie             text NOT NULL REFERENCES fruticola.especies,
    variedad            text NOT NULL REFERENCES fruticola.variedades,
    hectareas           numeric(6,2) NOT NULL CHECK (hectareas > 0),
    anio_plantacion     int NOT NULL,
    sistema_conduccion  text,
    marco_plantacion    text
);
COMMENT ON TABLE fruticola.cuarteles IS 'Cuarteles: subdivisiones de un predio con una sola variedad. Rendimiento = kilos cosechados / hectareas.';
COMMENT ON COLUMN fruticola.cuarteles.cuartel IS 'Código del cuartel, p. ej. LV-07 (predio LV, cuartel 7)';
COMMENT ON COLUMN fruticola.cuarteles.marco_plantacion IS 'Distancia entre hileras x entre plantas, en metros (p. ej. 4 x 1,5)';

CREATE TABLE fruticola.cuadrillas (
    cuadrilla    text PRIMARY KEY,
    nombre       text NOT NULL,
    contratista  text,
    propia       boolean NOT NULL
);
COMMENT ON TABLE fruticola.cuadrillas IS 'Cuadrillas de cosecha: propias de la empresa o de un contratista.';
COMMENT ON COLUMN fruticola.cuadrillas.contratista IS 'Empresa contratista que aporta la cuadrilla (NULL si es propia)';

CREATE TABLE fruticola.trabajadores (
    trabajador_id  int PRIMARY KEY,
    rut            text NOT NULL UNIQUE,
    nombre         text NOT NULL,
    sexo           text NOT NULL CHECK (sexo IN ('hombre', 'mujer')),
    nacionalidad   text NOT NULL,
    comuna         text NOT NULL,
    tipo           text NOT NULL CHECK (tipo IN ('permanente', 'temporero')),
    cuadrilla      text REFERENCES fruticola.cuadrillas
);
COMMENT ON TABLE fruticola.trabajadores IS 'Trabajadores permanentes y temporeros. El RUT y el nombre son datos personales: el rol del asistente no puede leerlos.';
COMMENT ON COLUMN fruticola.trabajadores.nacionalidad IS 'Chilena, Venezolana, Haitiana, Boliviana, Peruana o Colombiana';
COMMENT ON COLUMN fruticola.trabajadores.comuna IS 'Comuna de residencia';
COMMENT ON COLUMN fruticola.trabajadores.cuadrilla IS 'Cuadrilla habitual (NULL para los permanentes)';

CREATE TABLE fruticola.cosecha (
    id             bigint PRIMARY KEY,
    fecha          date NOT NULL,
    temporada      text NOT NULL REFERENCES fruticola.temporadas,
    cuartel        text NOT NULL REFERENCES fruticola.cuarteles,
    trabajador_id  int NOT NULL REFERENCES fruticola.trabajadores,
    cuadrilla      text NOT NULL REFERENCES fruticola.cuadrillas,
    unidades       numeric(7,1) NOT NULL,
    kilos          numeric(8,1) NOT NULL CHECK (kilos >= 0)
);
COMMENT ON TABLE fruticola.cosecha IS 'Cosecha diaria: una fila por trabajador, día y cuartel (una jornada). Sin pagos (ver pagos_trato).';
COMMENT ON COLUMN fruticola.cosecha.unidades IS 'Envases cosechados (baldes, bandejas o bins según la especie)';

CREATE TABLE fruticola.pagos_trato (
    fecha          date NOT NULL,
    temporada      text NOT NULL REFERENCES fruticola.temporadas,
    trabajador_id  int NOT NULL REFERENCES fruticola.trabajadores,
    cuadrilla      text NOT NULL REFERENCES fruticola.cuadrillas,
    especie        text NOT NULL REFERENCES fruticola.especies,
    unidades       numeric(7,1) NOT NULL,
    tarifa_clp     int NOT NULL,
    monto_clp      int NOT NULL,
    PRIMARY KEY (fecha, trabajador_id)
);
COMMENT ON TABLE fruticola.pagos_trato IS 'Pago a trato de la cosecha: una fila por trabajador y día. Monto = unidades x tarifa (cereza y arándano se pagan por kilo; manzana y kiwi por bin).';
COMMENT ON COLUMN fruticola.pagos_trato.unidades IS 'Unidades pagadas: kilos (cereza, arándano) o bins (manzana, kiwi)';
COMMENT ON COLUMN fruticola.pagos_trato.tarifa_clp IS 'Pesos por kilo o por bin';

CREATE TABLE fruticola.recepciones (
    lote          text PRIMARY KEY,
    fecha         date NOT NULL,
    temporada     text NOT NULL REFERENCES fruticola.temporadas,
    cuartel       text NOT NULL REFERENCES fruticola.cuarteles,
    kilos_brutos  numeric(9,1) NOT NULL,
    envases       int NOT NULL
);
COMMENT ON TABLE fruticola.recepciones IS 'Recepción en el packing: un lote por cuartel y día de cosecha.';

CREATE TABLE fruticola.procesos (
    id             bigint PRIMARY KEY,
    lote           text NOT NULL REFERENCES fruticola.recepciones,
    fecha_proceso  date NOT NULL,
    categoria      text NOT NULL CHECK (categoria IN ('exportacion', 'comercial', 'desecho')),
    calibre        text,
    cajas          int,
    kilos          numeric(9,1) NOT NULL
);
COMMENT ON TABLE fruticola.procesos IS 'Resultado del proceso de cada lote en el packing, por categoría y calibre. Porcentaje exportable = kilos de exportacion / kilos de todas las categorías.';
COMMENT ON COLUMN fruticola.procesos.categoria IS 'exportacion (va a embarque), comercial (mercado nacional) o desecho';
COMMENT ON COLUMN fruticola.procesos.calibre IS 'Solo exportacion. Cereza: L, XL, J, 2J, 3J, 4J. Arándano: regular, large, jumbo, superjumbo. Manzana: frutos por caja (80 a 150). Kiwi: 25 a 42 (frutos por caja)';
COMMENT ON COLUMN fruticola.procesos.cajas IS 'Cajas de exportación (NULL para comercial y desecho)';

CREATE TABLE fruticola.controles_calidad (
    lote                text PRIMARY KEY REFERENCES fruticola.recepciones,
    fecha               date NOT NULL,
    firmeza             numeric(6,1) NOT NULL,
    unidad_firmeza      text NOT NULL,
    solidos_solubles    numeric(4,1) NOT NULL,
    pct_blandos         numeric(4,1) NOT NULL,
    pct_partidura       numeric(4,1) NOT NULL,
    pct_pudricion       numeric(4,1) NOT NULL,
    pct_defectos_total  numeric(4,1) NOT NULL
);
COMMENT ON TABLE fruticola.controles_calidad IS 'Control de calidad de una muestra de cada lote en recepción.';
COMMENT ON COLUMN fruticola.controles_calidad.firmeza IS 'Firmeza de la fruta, en la unidad de unidad_firmeza (g/mm en cereza y arándano, libras en manzana y kiwi)';
COMMENT ON COLUMN fruticola.controles_calidad.solidos_solubles IS 'Sólidos solubles en grados Brix (dulzor)';
COMMENT ON COLUMN fruticola.controles_calidad.pct_defectos_total IS 'Porcentaje de frutos con algún defecto en la muestra';

CREATE TABLE fruticola.clientes (
    cliente              text PRIMARY KEY,
    nombre               text NOT NULL,
    pais                 text NOT NULL,
    mercado              text NOT NULL CHECK (mercado IN ('China', 'Estados Unidos', 'Europa', 'Latinoamérica', 'Nacional')),
    condicion_habitual   text NOT NULL CHECK (condicion_habitual IN ('consignacion', 'firme', 'nacional'))
);
COMMENT ON TABLE fruticola.clientes IS 'Clientes: importadores en el extranjero y compradores de fruta comercial en Chile (mercado Nacional).';

CREATE TABLE fruticola.embarques (
    embarque         text PRIMARY KEY,
    temporada        text NOT NULL REFERENCES fruticola.temporadas,
    especie          text NOT NULL REFERENCES fruticola.especies,
    cliente          text NOT NULL REFERENCES fruticola.clientes,
    via              text NOT NULL CHECK (via IN ('maritima', 'aerea')),
    contenedor       text NOT NULL,
    puerto_embarque  text NOT NULL,
    puerto_destino   text NOT NULL,
    pais_destino     text NOT NULL,
    nave             text,
    fecha_zarpe      date NOT NULL,
    fecha_arribo     date NOT NULL
);
COMMENT ON TABLE fruticola.embarques IS 'Embarques de exportación: un contenedor refrigerado (vía marítima) o una guía aérea, para un solo cliente.';
COMMENT ON COLUMN fruticola.embarques.contenedor IS 'Número de contenedor o de guía aérea';

CREATE TABLE fruticola.ventas (
    id               bigint PRIMARY KEY,
    temporada        text NOT NULL REFERENCES fruticola.temporadas,
    fecha            date NOT NULL,
    embarque         text REFERENCES fruticola.embarques,
    cliente          text NOT NULL REFERENCES fruticola.clientes,
    especie          text NOT NULL REFERENCES fruticola.especies,
    variedad         text NOT NULL REFERENCES fruticola.variedades,
    calibre          text,
    modalidad        text NOT NULL CHECK (modalidad IN ('consignacion', 'firme', 'nacional')),
    cajas            int,
    kilos            numeric(10,1) NOT NULL,
    precio_caja_usd  numeric(7,2),
    monto_usd        numeric(12,2),
    retorno_fob_usd  numeric(12,2),
    precio_kilo_clp  int,
    monto_clp        bigint
);
COMMENT ON TABLE fruticola.ventas IS 'Líneas de venta. Exportación: por embarque, variedad y calibre, en dólares. Nacional (fruta comercial): sin embarque ni cajas, en pesos.';
COMMENT ON COLUMN fruticola.ventas.fecha IS 'Exportación: fecha de zarpe del embarque. Nacional: fecha de la venta';
COMMENT ON COLUMN fruticola.ventas.modalidad IS 'consignacion (el importador vende y liquida después; precio final al liquidar), firme (precio FOB fijado antes del embarque) o nacional';
COMMENT ON COLUMN fruticola.ventas.precio_caja_usd IS 'Precio por caja en destino (consignación) o FOB (firme), en dólares';
COMMENT ON COLUMN fruticola.ventas.monto_usd IS 'Venta bruta de la línea = cajas x precio_caja_usd';
COMMENT ON COLUMN fruticola.ventas.retorno_fob_usd IS 'Retorno FOB de la línea: venta bruta menos comisión, flete y gastos en destino (prorrateados desde la liquidación del embarque). En ventas firmes es igual a monto_usd';
COMMENT ON COLUMN fruticola.ventas.monto_clp IS 'Solo ventas nacionales: kilos x precio_kilo_clp';

CREATE TABLE fruticola.liquidaciones (
    embarque            text PRIMARY KEY REFERENCES fruticola.embarques,
    fecha_liquidacion   date NOT NULL,
    venta_bruta_usd     numeric(12,2) NOT NULL,
    comision_usd        numeric(12,2) NOT NULL,
    flete_usd           numeric(12,2) NOT NULL,
    gastos_destino_usd  numeric(12,2) NOT NULL,
    retorno_fob_usd     numeric(12,2) NOT NULL
);
COMMENT ON TABLE fruticola.liquidaciones IS 'Liquidación de cada embarque. retorno_fob_usd = venta_bruta_usd - comision_usd - flete_usd - gastos_destino_usd. En ventas firmes FOB, comisión, flete y gastos son 0.';

CREATE TABLE fruticola.costos (
    id         bigint PRIMARY KEY,
    temporada  text NOT NULL REFERENCES fruticola.temporadas,
    mes        date NOT NULL,
    cuartel    text NOT NULL REFERENCES fruticola.cuarteles,
    partida    text NOT NULL,
    tipo       text NOT NULL CHECK (tipo IN ('labor', 'insumo')),
    monto_clp  bigint NOT NULL
);
COMMENT ON TABLE fruticola.costos IS 'Costos de campo por cuartel y mes, en pesos. Incluye la partida cosecha (el pago a trato de ese cuartel y mes). No incluye packing ni gastos de exportación (esos están en liquidaciones).';
COMMENT ON COLUMN fruticola.costos.mes IS 'Primer día del mes del costo';
COMMENT ON COLUMN fruticola.costos.partida IS 'poda, raleo, fertilizacion, fitosanitarios, riego, control de heladas, mano de obra permanente, maquinaria, cosecha';

CREATE TABLE fruticola.tipo_cambio (
    fecha            date PRIMARY KEY,
    dolar_observado  numeric(7,2) NOT NULL
);
COMMENT ON TABLE fruticola.tipo_cambio IS 'Dólar observado diario en pesos (días hábiles; cifras ficticias). Para convertir un monto de una fecha sin dato, usar el último día hábil anterior.';

CREATE INDEX ON fruticola.cosecha (temporada, cuartel);
CREATE INDEX ON fruticola.cosecha (fecha);
CREATE INDEX ON fruticola.pagos_trato (temporada);
CREATE INDEX ON fruticola.procesos (lote);
CREATE INDEX ON fruticola.recepciones (temporada, cuartel);
CREATE INDEX ON fruticola.ventas (temporada, especie);
CREATE INDEX ON fruticola.ventas (embarque);
CREATE INDEX ON fruticola.costos (temporada, cuartel);
