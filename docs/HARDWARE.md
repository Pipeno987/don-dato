# Hardware para el cliente: requisitos y costo en Chile

Para el modelo actual (Qwen3.6 35B-A3B, sin razonamiento) y el resto del sistema (Postgres, Open WebUI, asistente, reranker y GLiNER en CPU). Las mediciones son del equipo de desarrollo (Ryzen 9 3900X, 32 GB DDR4, RX 7600); lo que no se midió se indica.

> **¿Windows o Mac?** Todo lo que sigue es para un equipo Linux dedicado, que es donde se midió. En Windows y Mac se instala el modelo
> chico (Qwen 3.5 9B), salvo desde 48 GB de RAM, porque la memoria se comparte con Docker y con los demás programas. Qué necesitas:
> [`DATOS_PROPIOS.md`](DATOS_PROPIOS.md#0-prepara-el-equipo). No hay mediciones de velocidad en esos equipos.

## Qué limita a cada componente

- **El modelo no cabe en una GPU de 8 GB.** Pesa 22 GB: parte queda en la RAM y la calcula el procesador en cada token. La velocidad de generación depende del **ancho de banda de la memoria**, no de los núcleos (BITACORA, "Exploración · ¿Un VPS solo con CPU?": de 8 a 12 hilos no cambia).
- **La GPU procesa el prompt.** Con GPU, el primer token tarda 4–12 s; solo en CPU, 75–200 s.
- **El reranker y GLiNER corren en CPU.** Aquí sí cuentan los núcleos (ver abajo).

## Requisitos

| Componente | Mínimo aceptable | Recomendado |
|---|---|---|
| Procesador | 6 núcleos / 12 hilos con AVX2 (Ryzen 5 5600, Core i5-12400) | 8 núcleos de generación reciente (Ryzen 7 7700) |
| RAM | 32 GB DDR4-3200 **en dos módulos** (uno solo deja la mitad del ancho de banda), solo en un equipo dedicado y con Postgres ajustado | **64 GB DDR4 (2 × 32 GB)**: casi el mismo precio y el modelo queda entero en la RAM |
| GPU | 8 GB con ROCm o CUDA: RX 7600 o RTX 4060. Las AMD RDNA2 (RX 6600) no tienen soporte oficial de ROCm | 12–16 GB: RTX 3060 12 GB, RTX 5060 Ti 16 GB, RX 9060 XT 16 GB |
| Placa | PCIe 4.0 (la RX 7600 y la RTX 4060 usan 8 líneas) | — |
| Disco | NVMe de 512 GB | NVMe de 1 TB |
| Otros | Linux, conexión por cable, UPS, gabinete ventilado | — |

## Simulación de un procesador de 6 núcleos

Medición válida: 12-dic-2026, recién reiniciado el PC, con `bash scripts/medir_memoria.sh`. Ollama cargó el modelo 2 veces y recibió 12 solicitudes, todas de la medición.

**LLM** (`bench_ollama.py`, prompt de ~4.500 tokens):

| Hilos | 1er token, prefijo nuevo | 1er token, prefijo en caché | Generación | Leído del disco por ronda |
|---|---|---|---|---|
| Por defecto (12), 3 rondas | 12,4 s | 1,6 s | 38–39 tok/s | 4 MiB, luego 0 |
| 6 | 12,3 s | 1,6 s | 40 tok/s | 3,5 GB (recarga del modelo con otro número de hilos) |

**Con 6 núcleos el LLM rinde igual.** La parte del modelo que corre en CPU está limitada por el ancho de banda de la memoria, no por los núcleos. Son los mismos tiempos de la Fase 0.

**Reranker** (bge-reranker-v2-m3 sobre 20 candidatos, mediana de 10 preguntas; 6 núcleos simulados con `taskset` sobre 6 núcleos físicos y sus 12 hilos):

| Núcleos | Reranker por pregunta |
|---|---|
| 12 | 6,0 s |
| 6 | 7,9 s |

Con 6 núcleos, una pregunta sobre documentos tarda ~2 s más. El reranker sigue siendo el primer candidato a optimizar.

Las mediciones anteriores (11 y 12-dic, antes del reinicio) no valen: daban 23–25 s, 6–7 s y 26–30 tok/s para el LLM y 11,4 s para el reranker con 6 núcleos. Una vez porque `eval.concurrencia` usaba el modelo al mismo tiempo, y después por falta de RAM (sección siguiente).

## La RAM: el modelo tiene que caber entero en la caché

**Cómo se carga.** Ollama deja en la GPU las capas densas y la caché de contexto (~3 GB), y lee los expertos del MoE desde el archivo del modelo con mmap: **18,9 GB que viven en la caché de páginas de la RAM**. Esa memoria no está reservada, así que el kernel la libera cuando otro programa pide RAM, y después el modelo tiene que volver a leerla desde el disco.

**Antes y después de reiniciar** (equipo de desarrollo, 31,3 GB):

| Uso | Antes (tras un día de trabajo) | Recién reiniciado |
|---|---|---|
| Expertos del modelo (mmap) | 18,9 GB | 18,9 GB |
| Memoria compartida (casi toda `shared_buffers=4GB` de Postgres) | 5,6 GB | 0,1 GB |
| Programas (escritorio, navegadores, VS Code, VM de Claude, asistente) | 8,8 GB | 4,3 GB |
| **Total** | **≈ 33 GB: no cabe** | **≈ 23 GB: cabe** |
| Leído del disco por ronda del benchmark | 1,3–5,9 GB | 0 |
| 1er token con caché / generación | 1,7–7 s / 26–36 tok/s | 1,6 s / 38–40 tok/s |

El reinicio liberó ~10 GB: ~5,5 GB de memoria compartida de Postgres y ~4,5 GB de programas de escritorio que ya no estaban abiertos. **Lo de Postgres volvía con el uso:** `shared_buffers` se llenaba con las consultas hasta 4 GB, y esa memoria no se libera.

**Cambio (12-dic-2026): `shared_buffers=1GB`** en `docker-compose.yml`. Las consultas tardan lo mismo, porque las tablas quedan en la caché del sistema operativo, que sí se libera cuando el modelo necesita la RAM:

| Consulta (en caliente) | Con 4 GB | Con 1 GB |
|---|---|---|
| Personas por región (18,5 M de filas, 3,1 GB) | 0,33 s | 0,32 s |
| Edad promedio por comuna y sexo en hogares particulares (join) | 1,7 s | 1,7 s |

**Qué significa para el cliente:**
- **32 GB alcanzan si el equipo está dedicado** (sin escritorio ni navegador). Con `shared_buffers=1GB`, que ya es el valor del repo, quedan ~5 GB de margen.
- **64 GB dan margen para todo lo demás** y en DDR4 cuestan solo ~$65.000 más (ver costos). Para el cliente conviene 64 GB.
- No se pueden reservar los expertos en la RAM sin mmap: el reempaquetado pide ~21 GB y ya provocó que el kernel matara a Ollama por falta de memoria (BITACORA).

## Por número de usuarios

El equipo responde **una pregunta a la vez**: si llegan dos juntas, la segunda espera en fila (OPERACION §7). Lo que importa no es cuántas cuentas hay, sino cuántas preguntas llegan por minuto. Una persona que usa el asistente en su trabajo pregunta, en la práctica, una vez cada pocos minutos, no sin parar.

**Medido** en el equipo de desarrollo (opción mínima con 32 GB, modelo ya cargado):

| | Censo | Frutícola |
|---|---|---|
| Una pregunta de cifras, sola | 3–7 s | 6–8 s (la mitad de las 48 preguntas; la más lenta, 40 s) |
| Una de documentos, sola | 7–13 s | 8–10 s (entre 6 y 13 s) |
| 3 personas preguntando en el mismo instante | la última espera 18 s (cifras) y 26 s (mezcla) | — |

El contexto de la frutícola es más largo para gerencia (≈ 8.600 tokens, ve todas las tablas) que para un área (≈ 4.000 tokens). Por eso las preguntas de gerencia tardan algo más.

**Estimación** (no medida): con una pregunta cada 3 minutos por persona activa y ~8 s por respuesta, la espera promedio en fila (modelo de fila simple M/M/1) es esta:

| Personas activas a la vez | Equipo ocupado | Espera promedio en fila | Equipo sugerido |
|---|---|---|---|
| 1–5 | ≤ 22 % | 2 s o menos | Mínima (con 64 GB) |
| 6–12 | 27–53 % | 3–9 s | Mínima (con 64 GB) |
| 13–20 | 58–89 % | 11 s a más de 1 minuto | Intermedia o recomendada (16 GB de VRAM, sin medir) |
| Más de 20 | sobre 90 % | la fila crece | Dos equipos, o un servidor con GPU de 24 GB o más (fuera del alcance de este piloto) |

Cuántas personas *trabajan* en la empresa no es lo mismo que cuántas preguntan a la vez. En una frutícola de 250 ha con ~650 temporeros, solo usan el asistente la gerencia y las jefaturas de comercial, campo, calidad y administración: 5–10 personas, en la parte baja de la tabla.

**Para menos plata:** con 16 GB de RAM se puede usar Qwen 3.5 9B, que acertó 83 % en la Fase 2 contra 90 % del 35B. Sirve para 1–3 personas que acepten más errores. No se evaluó con la frutícola.

## Costo en Chile (búsqueda del 11-dic-2026, CLP con IVA)

Precios de tiendas y comparadores (SoloTodo, Framerate, ComparaFácil). Muchas páginas no tienen fecha, así que confirmar antes de comprar. Con factura, la empresa normalmente recupera el IVA como crédito fiscal (precio neto ≈ precio / 1,19). No incluye armado, instalación ni soporte.

### Opción mínima (AM4, DDR4, 8 GB de VRAM)

| Componente | Modelo | Precio |
|---|---|---|
| Procesador | Ryzen 5 5600 (con cooler en caja) | $130.000–170.000 |
| Placa | MSI B550M-A PRO | $89.000 |
| RAM | 2 × 16 GB DDR4-3200 | $135.000–196.000 |
| GPU | RX 7600 8 GB | $310.000–340.000 |
| Disco | Kingston NV3 1 TB | $131.000–150.000 |
| Fuente | 650 W 80 Plus Bronze | $50.000–53.000 |
| Gabinete | ATX con ventiladores | $37.000–50.000 |
| UPS | 1000 VA / 600 W | $45.000–54.000 |
| **Total** | | **≈ $0,93–1,10 millones** |

Cambiar la RX 7600 por una RTX 3060 12 GB ($360.000–371.000) suma unos $40.000 y da 4 GB más de VRAM.

**Recomendación: 64 GB en vez de 32 GB.** Un kit Crucial Pro de 2 × 32 GB DDR4-3200 cuesta ~$200.000, unos $65.000 más que el de 32 GB, y evita que el modelo se salga de la RAM (ver "La RAM: el modelo tiene que caber entero en la caché"). Con eso, la opción mínima queda en **≈ $0,99–1,11 millones**.

### Opción intermedia (AM4, DDR4, 16 GB de VRAM)

La mínima con una RTX 5060 Ti 16 GB ($648.000–720.000) en vez de la RX 7600: **≈ $1,27–1,48 millones**. Con 16 GB, una parte mayor del modelo queda en la GPU y depende menos de la RAM. Sin medir.

### Opción recomendada (AM5, DDR5, 16 GB de VRAM)

| Componente | Modelo | Precio |
|---|---|---|
| Procesador | Ryzen 7 7700 (con cooler) | $340.000–380.000 |
| Placa | B650 (MSI B650 Gaming Plus WiFi y similares) | $230.000–320.000 |
| RAM | 2 × 16 GB DDR5 | $660.000–690.000 (solo se encontró en Lider) |
| GPU | RTX 5060 Ti 16 GB o RX 9060 XT 16 GB | $648.000–720.000 |
| Disco, fuente, gabinete | igual que la mínima | $231.000–272.000 |
| UPS | 1000 VA (Hikvision a APC) | $50.000–136.000 |
| **Total** | | **≈ $2,2–2,5 millones** |

La DDR5 cuesta hoy unas 4–5 veces lo que la DDR4: es la razón principal de la diferencia. Mientras siga así, la opción intermedia parece la mejor relación precio/rendimiento.

### Fuentes

- Procesadores: [SoloTodo Ryzen 5 5600](https://www.solotodo.cl/products/135981-amd-ryzen-5-5600), [Lotendras](https://www.lotendras.cl/procesador-amd-ryzen-5-5600-hasta-44-ghz-am4), [Megabytes](https://www.megabytes.cl/sitio-nuevo/producto/amd-ryzen-5-5600-am4-solo-cpu/), [SoloTodo Ryzen 7 7700](https://www.solotodo.cl/products/166286-amd-ryzen-7-7700-100-100000592box), [SP Digital Ryzen 7 7700](https://www.spdigital.cl/procesador-amd-ryzen-7-7700-wraith-prism-65w/)
- GPU: [Chilepc](https://chilepc.cl/categoria-producto/tarjetas-graficas/), [Chilegatillos](https://www.chilegatillos.cl/collections/tarjeta-de-video), [SIPO RX 7600](https://sipoonline.cl/producto/tarjeta-grafica-sapphire-pulse-amd-radeon-rx-7600-8gb-gddr6/), [Framerate](https://framerate.cl/categoria/tarjetas-de-video), [Gamingx RTX 5060 Ti](https://gamingx.cl/productos/rtx-5060-ti-16g-gaming-oc/), [SoloTodo tarjetas de video](https://www.solotodo.cl/tarjetas_de_video)
- RAM: [SoloTodo Team Elite+](https://www.solotodo.cl/products/117871-team-elite-tpd416g3200hc22bk-2-x-8gb-dimm-ddr4-3200), [SP Digital Corsair DDR4](https://www.spdigital.cl/kit-de-memoria-dram-ddr4-a-3200-mhz-vengeancer-rgb-rs-de-32-gb-2-x-16-gb-c18/), [Lider DDR4/DDR5](https://www.lider.cl/v/ddr4-3200-32gb), [SP Digital Crucial Pro 64 GB DDR4](https://www.spdigital.cl/crucial-pro-64gb-kit-2x32gb-ddr4-3200-udimm-cl22-16gbit/), [Mercado Libre 64 GB DDR4](https://listado.mercadolibre.cl/memoria-ram-64gb-ddr4)
- Placas: [SIPO MSI B550M-A PRO](https://sipoonline.cl/producto/placa-madre-msi-b550m-a-pro-am4-ddr4-m2-micro-atx/), [SoloTodo MSI B550M PRO-VDH](https://www.solotodo.cl/products/83694-msi-b550m-pro-vdh-wifi), [Mercado Libre B650](https://listado.mercadolibre.cl/tarjeta-madre-b650)
- Disco: [SoloTodo Kingston NV3](https://www.solotodo.cl/products/253373-kingston-nv3-1-tb-snv3s1000g), [ComparaFácil](https://www.comparafacil.cl/producto/kingston-nv3-1-tb-snv3s1000g)
- Fuente, gabinete, UPS: [Todoclick fuente](https://todoclick.cl/fuentes-de-poder/7532-fuente-de-poder-morpheus-650w-80-plus-bronze-certificada-e-atx.html), [Lotendras MSI A650BN](https://www.lotendras.cl/fuente-de-poder-msi-mag-a650bn-650w-80-plus-bronze-no-modular), [Playfactory gabinete](https://playfactory.cl/gabinete-xpg-valor-air-plus-s-fuente-atx-negro-incluye-4-ventiladores-argb-de-120-mm/), [EYL Store gabinetes](https://www.eylstore.cl/categorias/gabinetes), [Notebookstore UPS Hikvision](https://notebookstore.cl/ups-interactivo-hikvision-1000va-600w-avr-reinicio-auto-bateria), [Interstock APC](https://interstock.cl/producto/apc-easy-ups-bv-1000va-avr-u/)
