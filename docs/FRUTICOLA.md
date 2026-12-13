# Frutícola Las Vertientes (empresa ficticia): diseño de datos

Es el caso de pyme de la Fase 6. La empresa, sus personas y sus cifras son **inventadas**. Las magnitudes buscan ser verosímiles para un productor-exportador mediano de Chile, y las que hay que validar están marcadas con **(validar)**.

## 1. La empresa

- **Rubro:** productora y exportadora, con huertos propios y packing propio, en la comuna de San Clemente (Maule).
- **Superficie:** 250 ha plantadas en 3 predios y 46 cuarteles:

  | Especie | Hectáreas | Variedades |
  |---|---|---|
  | Cereza | 90 | Santina, Lapins, Regina, Kordia |
  | Arándano | 40 | Legacy, Duke, Brigitta |
  | Manzana | 80 | Gala, Fuji, Cripps Pink |
  | Kiwi | 40 | Hayward |

- **Temporadas:** 2023-24, 2024-25 y 2025-26. Cada temporada va de julio a junio. La cosecha ocurre:

  | Especie | Cosecha |
  |---|---|
  | Cereza | noviembre a enero |
  | Arándano | noviembre a febrero |
  | Manzana | febrero a abril |
  | Kiwi | marzo a mayo |

- **Personas:**
  - 25 trabajadores permanentes.
  - Unos 650 trabajadores por temporada, con 390–485 cosechando el día peak, organizados en cuadrillas, propias o de contratistas.
- **Clientes:** 12 importadores en China, Estados Unidos, Europa (Países Bajos y Reino Unido) y Latinoamérica (Colombia y Brasil), más 3 clientes de mercado nacional (para la fruta comercial).
- **Ventas:** en consignación o a precio firme. Los embarques a China en consignación son lo habitual en cereza.

## 2. Tablas (esquema `fruticola`)

Los nombres van en español, como en el resto del proyecto. Montos en pesos (`_clp`) o en dólares (`_usd`), siempre con la moneda en el nombre.

| Tabla | Qué guarda | Filas aprox. (3 temporadas) |
|---|---|---|
| `temporadas` | Código (`2024-25`), fecha de inicio y de término | 3 |
| `predios` | Nombre y comuna | 3 |
| `cuarteles` | Predio, especie, variedad, hectáreas, año de plantación, sistema de conducción, marco de plantación | 46 |
| `especies`, `variedades` | Catálogo; la unidad de cosecha y la caja de exportación de cada especie | 4 / 11 |
| `trabajadores` | **RUT, nombre**, sexo, comuna, nacionalidad, tipo (permanente o temporero), cuadrilla habitual | 1.025 |
| `cuadrillas` | Nombre, contratista (o propia) | 24 |
| `cosecha` | Fecha, cuartel, trabajador, cuadrilla, unidades (balde, bandeja o bin) y kilos | 62.282 |
| `pagos_trato` | Pago a trato por trabajador y día: especie, unidades, tarifa y monto en pesos | 62.282 |
| `recepciones` | Lote que entra al packing: fecha, cuartel, kilos brutos y número de envases | 3.143 |
| `procesos` | Resultado de cada lote: cajas por calibre y categoría (exportación, comercial o desecho) y kilos | 24.810 |
| `controles_calidad` | Muestra por lote: firmeza, sólidos solubles (°Brix) y % de defectos (blandos, partidura, pudrición) | 3.143 |
| `clientes` | Importador o cliente nacional, país, condición de venta habitual | 15 |
| `embarques` | Contenedor o guía aérea, vía (marítima o aérea), puerto, destino, nave, fecha de zarpe y de arribo | 947 |
| `ventas` | Línea de venta: embarque, cliente, especie, variedad, calibre, cajas, modalidad (consignación o firme), precio por caja en dólares (y las ventas nacionales en pesos) | 9.271 |
| `liquidaciones` | Por embarque: venta bruta, comisión, flete y gastos en destino, y **retorno FOB** en dólares (en firme, sin descuentos) | 947 |
| `costos` | Por cuartel y mes: labor o insumo (poda, raleo, fertilización, fitosanitarios, riego, cosecha), monto en pesos | 6.872 |
| `tipo_cambio` | Dólar observado diario (cifras **inventadas**, verosímiles) | 870 |

**Dato personal en tablas:** el RUT y el nombre de los trabajadores están en la base, porque la empresa los necesita para pagar. El rol del modelo **no puede leer esas dos columnas**. Puede responder "cuánto se pagó a la cuadrilla 3" o "cuántos temporeros venezolanos hubo", pero nunca "el RUT o el nombre de X". Aplica el principio 3 a la parte de números.

## 3. Diccionario: conceptos y métricas

Irán en `semantica.yml` con su SQL, igual que el censo.

| Métrica | Definición |
|---|---|
| Kilos cosechados | Suma de kilos de `cosecha` |
| Rendimiento | Kilos cosechados ÷ hectáreas del cuartel (kg/ha; se informa también en t/ha) |
| Kilos exportables | Kilos de `procesos` en categoría exportación |
| Porcentaje exportable | Kilos exportables ÷ kilos procesados del lote, cuartel o variedad |
| Cajas equivalentes | Cajas expresadas en la caja estándar de la especie **(validar)**: cereza 5 kg, arándano 1,5 kg (12 × 125 g), manzana 18 kg, kiwi 10 kg |
| Venta bruta | Cajas × precio por caja (USD) |
| Retorno FOB | Venta bruta − comisión − flete − gastos en destino (USD), por caja o por kilo exportable |
| Retorno en pesos | Retorno FOB × dólar observado de la fecha de liquidación |
| Costo por hectárea | Costos del cuartel en la temporada ÷ hectáreas |
| Margen por hectárea | (Retorno en pesos − costos) ÷ hectáreas |
| Productividad | Kilos cosechados por trabajador por día |
| Pago a trato promedio | Pago a trato ÷ jornadas trabajadas |
| Tasa de reclamos | Cajas con reclamo ÷ cajas vendidas, por cliente o variedad |

**Conceptos:**
- **Temporada:** julio a junio; la "temporada 2024-25" incluye la cosecha de cereza de diciembre de 2024.
- **Fruta comercial:** la que no califica para exportación y se vende en el mercado nacional.
- **Desecho:** lo que no se vende.
- **Consignación:** el importador vende y liquida después, así que el precio final se conoce al liquidar. **Precio firme:** el precio se fija antes del embarque.
- **Calibres:**
  - cereza L, XL, J, 2J, 3J, 4J;
  - arándano superjumbo, jumbo, large y regular **(validar)**;
  - manzana por número de frutos por caja (80 a 150);
  - kiwi 25 a 42.

## 4. Documentos (preguntas de texto)

Todos son inventados y escritos con el modelo local. Llevan datos personales ficticios para probar el enmascarado.

| Tipo | Cantidad | Quién lo ve |
|---|---|---|
| Reclamos de importadores por la calidad en destino (blandos, pudrición, partidura, temperatura de la cadena de frío) | ~60 | comercial, calidad, gerencia |
| Informes de control de calidad del packing | ~30 | calidad, gerencia |
| Manual de cosecha (cuándo cosechar, manejo de bins, inocuidad) | 1 | todos |
| Manual de packing y protocolo de exportación a China | 2 | todos |
| Contratos de temporada (con nombre, RUT y domicilio del temporero) | ~20 | administración, gerencia |
| Correos y actas de reunión comercial | ~20 | comercial, gerencia |

## 5. Áreas: qué ve cada una

| Grupo | Tablas | Documentos |
|---|---|---|
| `gerencia` | Todas | Todos |
| `comercial` | Clientes, embarques, ventas, liquidaciones, tipo de cambio, más especies, variedades y temporadas | Reclamos, manuales, correos comerciales |
| `campo` | Predios, cuarteles, cosecha (sin pagos), costos de campo, cuadrillas | Manuales |
| `calidad` | Recepciones, procesos, controles de calidad, cuarteles | Reclamos, informes de calidad, manuales |
| `administracion` | Cosecha con pagos, trabajadores (sin RUT ni nombre para el modelo), cuadrillas, costos | Contratos, manuales |

- **Quien está en varios grupos** ve la suma de lo que ve cada uno.
- **El filtro lo aplica la base, no el modelo.** Las preguntas sobre datos que el usuario no puede ver reciben "no tienes acceso a esa información".

## 6. Ejemplos de preguntas que debe responder

**Números:**
- ¿Cuántos kilos de cereza cosechamos esta temporada y cómo se compara con la anterior?
- ¿Qué variedad de cereza tuvo el mejor rendimiento por hectárea en 2024-25?
- ¿Qué cuartel tiene el peor porcentaje exportable de manzana?
- ¿Cuál fue el retorno FOB por caja de cereza en China por semana de zarpe?
- ¿Qué cliente nos dejó mejor retorno por kilo?
- ¿Cuánto pagamos a trato en enero de 2025 y cuál fue el promedio por jornada?
- ¿Cuántos temporeros extranjeros trabajaron en la cosecha de arándano?
- ¿Cuál fue el margen por hectárea de los kiwis?

**Texto:**
- ¿De qué se quejaron los clientes chinos la temporada pasada?
- ¿Qué dice el manual sobre cosechar con lluvia?
- ¿Qué temperatura exige el protocolo de exportación a China?

## 7. Supuestos por validar

1. Especies, hectáreas y variedades. ¿Calzan con una frutícola típica del Maule? ¿Agregamos uva de mesa o ciruela?
2. Cajas estándar y calibres, sobre todo los del arándano.
3. Rendimientos esperados:

   | Especie | Rendimiento | Exportable |
   |---|---|---|
   | Cereza | 8–14 t/ha | 75–85% |
   | Arándano | 10–15 t/ha | — |
   | Manzana | 50–70 t/ha | 60–75% |
   | Kiwi | 25–35 t/ha | — |

4. Precios FOB por caja (USD):

   | Especie | Precio |
   |---|---|
   | Cereza | 25–45, con una caída fuerte en 2024-25 |
   | Arándano | 8–14 |
   | Manzana | 15–22 |
   | Kiwi | 10–14 |

5. Pago a trato:

   | Especie | Pago |
   |---|---|
   | Cereza | ~$350/kg |
   | Arándano | ~$700/kg |
   | Manzana | ~$12.000/bin |
   | Kiwi | ~$9.000/bin |

6. ¿Exporta directo, como acá, o a través de una exportadora que le liquida? Cambia cómo se calcula el retorno.
7. Áreas y permisos (sección 5).
