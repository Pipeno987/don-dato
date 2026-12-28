# Don Dato

**El que sabe todo de tu empresa, y nunca sale de la oficina.**

En toda pyme hay alguien a quien todos le preguntan: cuánto se vendió, qué dice el contrato, dónde está esa planilla.
Don Dato es ese colega, pero con IA: le preguntas en palabras simples y responde con las cifras y documentos de la
propia empresa. No hace falta saber SQL ni tener un equipo de datos, y todo corre en un equipo de la oficina: ningún
dato, pregunta ni respuesta sale a un servicio en la nube.

> **English summary.** The name is a Spanish pun: *Don* is the respectful title for the long-time employee everyone
> goes to with questions, and *dato* means both "data" and "a useful tip". Don Dato is a self-hosted assistant that
> lets a small business ask questions about its own data in plain Spanish, with no data team and no SQL knowledge
> needed. Questions about numbers go through text-to-SQL over a semantic layer, and the SQL is always shown. Questions
> about documents go through RAG, with personal data masked *before* indexing. Department-level permissions are
> enforced by PostgreSQL row-level security, not by the app. Everything runs on one local machine (Ollama + Qwen,
> PostgreSQL + pgvector, Open WebUI) with no outbound network access. Pilot results on a fictional fruit exporter:
> 47/48 correct numeric answers, 15/15 document answers citing the right source, and 0 of 435 personal data items in
> the index. It is a pilot built with public census data and a fictional company, not a production deployment.
> It installs on a dedicated Linux machine, or on Windows and macOS through Docker Desktop (not yet tested on real Windows or
> Mac hardware). Licensed under Apache 2.0.

![Una pregunta sobre cifras: el asistente responde con el número, el SQL que usó y la tabla de resultados](docs/img/01-cifra-con-sql.png)

## El problema

Las pymes tienen datos de sobra, repartidos entre el ERP, planillas Excel, correos y PDF, pero casi nunca los usan
para decidir. No es falta de interés: no tienen a alguien técnico, no tienen tiempo o no saben por dónde partir. Para
responder «¿cuántos kilos de cereza cosechamos esta temporada?» o «¿a qué temperatura hay que enfriar la cereza?»,
alguien tiene que saber dónde buscar y armar la consulta, y esa persona suele ser una sola.

Los asistentes de IA en la nube resuelven eso, pero obligan a enviar los datos de la empresa a un tercero. Desde el
1 de diciembre de 2026 rige en Chile la **Ley 21.719** de protección de datos personales, que exige proporcionalidad,
seguridad y control sobre a quién se entregan los datos de trabajadores, clientes y proveedores. Este proyecto prueba
que una pyme puede tener el asistente **sin sacar los datos del equipo**, con un computador de escritorio de cerca de
$1 millón (CLP).

## Cómo funciona

```
                    Open WebUI (chat, usuarios y grupos)
                                  │  identidad del usuario en un JWT firmado
                                  ▼
                       asistente (FastAPI, red interna)
                     ┌────────────┴────────────┐
           pregunta sobre cifras        pregunta sobre documentos
                     │                           │
   capa semántica + el LLM escribe SQL    búsqueda híbrida + reranker
                     │                           │
   PostgreSQL: rol de solo lectura y     pgvector: solo los fragmentos que
   seguridad por fila según el área      el grupo del usuario puede ver
                     │                           │
        cifra + SQL + tabla              respuesta + cita del documento
```

- **Cifras → text-to-SQL sobre una capa semántica.** Un archivo YAML por empresa define las métricas aprobadas, las
  convenciones (temporada de julio a junio, monedas, cajas por especie) y los conceptos del negocio. El modelo escribe
  el SQL y lo ejecuta con un rol de PostgreSQL **de solo lectura**. Cada respuesta muestra el SQL y los filtros que usó.
  Si trae varias filas, se puede bajar completa en Excel: el enlace solo sirve a quien hizo la pregunta y respeta sus
  permisos.
- **Documentos → RAG con los datos personales tapados antes de indexar.** Reglas para lo que tiene formato (RUT con
  dígito verificador, teléfonos, correos, direcciones) más GLiNER para nombres y direcciones. Lo que no se necesita
  para responder nunca entra al índice.
- **Permisos por área en la base, no en la aplicación.** Gerencia, comercial, campo, calidad y administración ven solo
  sus tablas (seguridad por fila de PostgreSQL) y sus documentos (el filtro se aplica *antes* de la búsqueda
  vectorial). El modelo no puede leer columnas sensibles, como el RUT de los trabajadores, ni cambiar sus propios
  permisos.
- **Red cerrada.** Los contenedores están en una red Docker sin salida a internet. El chat solo se publica en
  `127.0.0.1` y, para trabajar desde fuera de la oficina, dentro de una VPN.
- **Operación.** Plazos de retención (90 días para chats y registros), respaldos diarios con prueba de restauración y
  un registro de uso que guarda quién preguntó y con qué SQL, pero no la respuesta.

| Capa | Elección |
|---|---|
| Modelo de lenguaje | **Qwen 3.6 35B-A3B** o **Qwen 3.5 9B** en [Ollama](https://ollama.com), sin razonamiento, según la RAM ([cuál usa cada instalación](#qué-modelo-usa)) |
| Embeddings y reranker | **bge-m3** y **bge-reranker-v2-m3** |
| Datos personales | Reglas + **GLiNER** (`urchade/gliner_multi_pii-v1`), en CPU |
| Base de datos | **PostgreSQL 17 + pgvector**: una sola base para las tablas y los vectores |
| Interfaz | **Open WebUI** |
| Orquestación | Python 3.12 + uv, Docker Compose |

El porqué de cada decisión está en [`docs/DECISIONES.md`](docs/DECISIONES.md).

### Qué modelo usa

| Dónde | Modelo |
|---|---|
| Linux con `instalar.sh`, 32 GB de RAM o más | Qwen 3.6 35B-A3B, el de los resultados de abajo |
| Linux con `instalar.sh`, 16 GB | Qwen 3.5 9B |
| Windows y Mac con tus datos | Qwen 3.5 9B; Qwen 3.6 35B-A3B desde 48 GB |
| Demos con Docker | Qwen 3.5 9B |

En el equipo de desarrollo se usa además **Qwen 4 35B-A3B**, con una calidad pareja a la de 3.6
([comparación](docs/DECISIONES.md#16-qwen-4-35b-a3b-en-el-equipo-de-desarrollo-con-ollama-04026-y-rocm-27-dic-2026)). Todavía no lo
instala: la versión que publica Ollama pesa 37 GB, contra 23 GB de 3.6, y no se ha probado.

## Resultados medidos

Todo se midió en un equipo de escritorio (Ryzen 9 3900X, 32 GB de RAM, Radeon RX 7600 de 8 GB). Fuente:
[`docs/BITACORA.md`](docs/BITACORA.md), con el detalle en los archivos `docs/EVAL_*.md`.

**Empresa ficticia: Frutícola Las Vertientes** (exportadora del Maule, 3 temporadas, ~176.000 filas en 18 tablas y
133 documentos):

| Prueba | Resultado |
|---|---|
| Preguntas de cifras, por área | **47/48 (98 %)** |
| Preguntas sobre documentos, con la fuente correcta citada | **15/15** |
| Datos personales visibles en el índice | **0 de 435** |
| Permisos | 4/4 preguntas fuera del área rechazadas sin ejecutar SQL · documentos 5/5 |
| Elección entre cifras y documentos | 20/20 |
| Tiempo de respuesta | la mitad de las preguntas de cifras, 6–8 s · documentos, 8–10 s |

**Piloto con el Censo 2024 del INE** (18,5 millones de personas):

| Prueba | Resultado |
|---|---|
| Carga validada contra las cifras oficiales del INE | 566/566 comprobaciones |
| Text-to-SQL, 30 preguntas: solo el esquema vs. con capa semántica | 33 % → **90 %** (35B) · 23 % → 83 % (9B) |
| Las 50 preguntas desde el chat | cifras 28/30 · documentos 20/20 con la fuente citada · permisos 4/4 |
| Detección de datos personales en 50 reclamos ficticios | 177/177 datos tapados enteros |

Lo que más pesó en el acierto no fue el modelo sino la **capa semántica**: describir las métricas y las trampas de
conteo subió el acierto de 33 % a 90 % con el mismo modelo.

## Capturas

| Permiso denegado | Respuesta con cita a un documento |
|---|---|
| ![Un usuario de campo pregunta por el retorno FOB y el asistente responde que su área no tiene acceso](docs/img/02-permiso-denegado.png) | ![El asistente responde a qué temperatura enfriar la cereza y cita el manual](docs/img/03-documento-con-cita.png) |

## Usarlo

Hay tres caminos:

| | Para qué | Datos | Dónde |
|---|---|---|---|
| [**Docker**](#probarlo-con-docker) | Probarlo en tu computador | A elección: Censo 2024 (reales) o frutícola (ficticios) | Windows, Mac o Linux |
| [**`instalar.sh`**](#instalarlo-en-un-equipo-linux) | Ver cómo rinde en un equipo dedicado | Los mismos dos | Debian 13 o Ubuntu 24.04 |
| [**`empresa.sh`**](#usarlo-con-tus-datos) | Usarlo en tu empresa | Tus planillas | Linux; Windows y Mac, sin probar en equipos reales |

### Probarlo con Docker

Hay dos demos, para que elijas con qué datos preguntar:

- **Censo 2024, datos reales:** 18,5 millones de personas, publicados y anonimizados por el INE. Las cifras se pueden comparar
  con las oficiales.
- **Frutícola, datos ficticios:** una empresa inventada, con ventas, cosecha y personal. Muestra los permisos por área.

Instala [Docker Desktop](https://www.docker.com/products/docker-desktop/) y [Ollama](https://ollama.com/download), abre los
dos y baja el proyecto:

```bash
git clone https://github.com/Pipeno987/don-dato.git
cd don-dato
```

Levanta la que prefieras. El censo:

```bash
docker compose -f demo/censo.yml up -d
```

O la frutícola:

```bash
docker compose -f demo/fruticola.yml up -d
```

La primera vez descarga unos 15 GB. Al terminar, abre http://localhost:3000:

| Demo | Usuario | Clave |
|---|---|---|
| Censo 2024 | `visita@censo.test` | `demo-censo` |
| Frutícola | `gerencia@lasvertientes.test` | `demo-gerencia` |

Requisitos, los otros usuarios, cómo cambiar de una a otra y problemas comunes: [`demo/README.md`](demo/README.md).

La de la frutícola se probó completa en una máquina virtual Linux sin tarjeta de video, y las dos, en un equipo Linux con una
Radeon RX 7600. Las imágenes también se construyen para ARM, la
arquitectura de los Mac con chip M, pero **todavía no se ha probado en un Windows ni en un Mac de verdad**: si lo haces,
cuéntame cómo te fue en un *issue*.

### Instalarlo en un equipo Linux

**Qué necesitas**

| | Modelo grande (el de los resultados) | Modelo chico |
|---|---|---|
| RAM | 32 GB | 16 GB |
| GPU | 8 GB, AMD con ROCm o NVIDIA con CUDA | la misma; sin GPU funciona, pero lento: entre 1 y 6 minutos por respuesta |
| Disco libre | 50 GB | 35 GB |
| Descarga | ~27 GB de modelos | ~11 GB de modelos |

- **Sistema:** Linux x86_64 con Debian 13 o Ubuntu 24.04, y un usuario con `sudo`. En Windows y Mac se usa Docker: las
  [demos](#probarlo-con-docker) o la [instalación con tus datos](#usarlo-con-tus-datos). WSL2 no se ha probado.
- El instalador elige el modelo según la RAM. Detalle y costos en Chile: [`docs/HARDWARE.md`](docs/HARDWARE.md).

**1. Clona e instala**

```bash
sudo apt install -y git
git clone https://github.com/Pipeno987/don-dato.git
cd don-dato
./instalar.sh --dominio fruticola --demo
```

El instalador revisa el equipo y pregunta antes de instalar Docker, Ollama y uv. Después baja los modelos, genera claves
aleatorias en `.env`, levanta los servicios, crea los datos ficticios de la frutícola, indexa los documentos y crea un
usuario de prueba por área. En una máquina virtual con internet rápida (~100 MB/s) tardó unos 10 minutos con el modelo
chico; lo que más varía es la descarga. Si se corta, vuelve a correr el mismo comando: lo que ya está
hecho se salta. Una vez instalado, funciona sin internet.

**Para instalar el Censo 2024 en vez de la frutícola:** `./instalar.sh --dominio censo`. Necesita 7 GB más de disco, descarga los
datos del INE y crea un usuario, `visita@ia-local.test`. Cada instalación atiende un solo conjunto de datos.

**2. Entra al chat**

Abre http://localhost:3000. Hay un usuario por área, y cada uno ve solo lo suyo:

| Usuario | Ve |
|---|---|
| `gerencia@lasvertientes.test` | todo |
| `comercial@lasvertientes.test` | clientes, embarques, ventas y liquidaciones |
| `campo@lasvertientes.test` | cuarteles, cosecha y costos |
| `calidad@lasvertientes.test` | packing y control de calidad |
| `administracion@lasvertientes.test` | personal, pagos a trato y costos |

Las claves son distintas en cada instalación y quedan en `.env`:

```bash
grep '^PRUEBA_.*_PASSWORD' .env
```

**3. Pregunta**

- *¿Cuántos kilos de cereza se cosecharon en la temporada 2025-26?*
- *¿Cuál fue el retorno FOB por caja de cereza en China en cada temporada?* (pruébala con gerencia y después con campo,
  que no tiene acceso)
- *¿A qué temperatura y en cuánto tiempo hay que enfriar la cereza después de cosecharla?*

**Si algo falla**

| Qué pasa | Qué hacer |
|---|---|
| El puerto 3000 o el 5432 está ocupado | `WEBUI_PORT=3001 POSTGRES_PORT=5433 ./instalar.sh --dominio fruticola --demo` |
| `permission denied` al usar `docker` | Cierra la sesión y vuelve a entrar: el instalador te agregó al grupo `docker` |
| El chat no responde | `docker compose ps` y `docker compose logs asistente` |
| Responde muy lento | `ollama ps` muestra cuánto del modelo quedó en la GPU |

**Para desinstalar:** `docker compose down -v` borra los servicios y **todos sus datos**; `ollama rm <modelo>` borra cada
modelo. Docker y Ollama quedan instalados.

Antes de instalarlo en una empresa real, lee [`docs/LEY_21719.md`](docs/LEY_21719.md) y
[`docs/OPERACION.md`](docs/OPERACION.md) (respaldos, VPN y plazos).

### Usarlo con tus datos

Parte de tus planillas Excel o CSV, sin programar:

```bash
./empresa.sh crear "Ferretería El Tornillo"      # y copias tus planillas en la carpeta que te indica
./empresa.sh leer ferreteria_el_tornillo         # escribe la ficha: un Excel con lo que entendió de ellas
./empresa.sh revisar ferreteria_el_tornillo      # después de corregirla; revisa la ficha y cada fila
./instalar.sh --dominio ferreteria_el_tornillo   # instala, carga los datos y crea las cuentas
./empresa.sh probar ferreteria_el_tornillo       # hace tus preguntas de prueba y compara las respuestas
```

Eso es en Linux. En Windows y Mac necesitas [Docker Desktop](https://www.docker.com/products/docker-desktop/) y
[Ollama](https://ollama.com/download), y cambian dos cosas: se instala con `./empresa.sh instalar ferreteria_el_tornillo`, y en Windows se
escribe `.\empresa` en vez de `./empresa.sh`.

Con la ficha se crea una base de datos en el mismo equipo, y el chat consulta esa base, no las planillas. Cuando cambien, corre
`./empresa.sh cargar` para actualizarla.

Lo importante es la ficha: ahí explicas qué es una venta, si va con IVA o qué área ve cada tabla. Los datos personales que
detecta quedan fuera de la base o entran como un código, y tú revisas la propuesta. La guía completa está en
[`docs/DATOS_PROPIOS.md`](docs/DATOS_PROPIOS.md).

## Límites

- **Es un piloto, no un producto en uso.** Se probó con datos públicos (Censo 2024 del INE) y con una empresa
  **ficticia**. Todavía no hay un cliente real, y los números de arriba no reemplazan una prueba con los datos y las
  preguntas de una pyme de verdad.
- **Con datos propios, por ahora solo planillas.** Falta un cargador para los PDF y Word de cada empresa; la demo usa
  documentos generados en un formato propio.
- **`empresa.sh` se probó con planillas ficticias**, hechas para parecer desordenadas. Todavía no con las de una empresa real.
- **Nada se ha probado en un Windows ni en un Mac de verdad**: ni las demos ni la instalación con tus datos. Las dos se probaron
  con Docker en Linux.
- **Windows y Mac son para empezar.** Para varias personas todo el día conviene un equipo Linux dedicado: el chat se cae si alguien
  apaga o suspende el computador.
- **El instalador se probó en máquinas virtuales limpias de Debian 13 y Ubuntu 24.04, sin GPU y con el modelo chico.** El
  modelo grande solo se ha usado en el equipo de desarrollo, con una AMD RX 7600. NVIDIA está contemplada, pero sin probar.
- **La capa semántica se ajustó con las mismas preguntas que la evalúan.** Hace falta un set nuevo antes de prometer
  cifras con otra empresa.
- **La guía de hardware por número de usuarios es una estimación.** Con la frutícola se midió una persona a la vez.
- **El checklist de la Ley 21.719 no es asesoría legal**: necesita la revisión de un abogado.

## Estructura

```
instalar.sh     instalación completa en un equipo nuevo
demo/           demos con Docker para Windows, Mac o Linux: censo.yml y fruticola.yml
escritorio/     instalación con datos propios en Windows y Mac, con Docker (empresa.cmd y empresa.sh)
empresa/        lee las planillas de una empresa nueva y arma su configuración desde la ficha (empresa.sh)
dominios/       una carpeta por empresa: permisos por área, capa semántica, carga y evaluación
asistente/      servicio que decide entre SQL y documentos (API compatible con OpenAI)
rag/            ingesta con enmascarado de datos personales, permisos, búsqueda híbrida y reranker
semantica/      capa semántica del censo y armado del contexto del prompt
ingest/         carga del Censo 2024 y cargador genérico de planillas Excel/CSV de un ERP
eval/           evaluaciones de text-to-SQL, RAG, datos personales, chat y concurrencia
services/       Postgres (roles y seguridad), Open WebUI, mantención y respaldos
scripts/        prueba rápida, mediciones y prueba del instalador en una VM
docs/           plan, decisiones, bitácora, evaluaciones, hardware, operación y Ley 21.719
```

Plan por fases: [`docs/PLAN.md`](docs/PLAN.md) · Comparación con servicios similares:
[`docs/COMPARACION.md`](docs/COMPARACION.md).

## Desarrollo

Lo más simple es partir de la demo instalada: deja `.env`, los modelos y la base listos. Después:

```bash
docker compose up -d --build asistente     # reconstruye el asistente tras cambiar asistente/, rag/ o dominios/
uv run scripts/smoke_test.py               # prueba rápida: base, permisos, Ollama y embeddings
uv run python -m eval.dominio fruticola    # evaluación por área: cifras, documentos y permisos
```

**Agregar una empresa:** con [`empresa.sh`](docs/DATOS_PROPIOS.md), que escribe `dominios/<nombre>/`. Si prefieres hacerlo a
mano, usa `dominios/fruticola/` como base (`dominio.yml`, `semantica.yml`, `esquema.sql` y `carga.yml`). Los cambios en
`empresa/` se prueban con `uv run python scripts/probar_empresa.py`.

**Repetir las evaluaciones del censo.** El piloto se midió con el censo y, además, 50 reclamos ficticios para probar el
enmascarado. Con `DOMINIOS=censo` y `DOMINIO_VARIANTE=` (vacío) en `.env`:

```bash
uv run python -m ingest.censo.descargar    # microdatos, diccionario y documentos del INE (~480 MB)
uv run python -m ingest.censo.cargar       # unos 5 GB en la base; valida contra las cifras oficiales
uv run python -m rag.ingesta
docker compose up -d asistente
uv run python services/open-webui/configurar.py
uv run python -m eval.text2sql --modelos qwen3.5:9b --contextos B
```

Las preguntas sobre documentos (`eval/rag.py`) usan también tres notas técnicas y otros dos PDF del INE para los que no encontré
un enlace público vigente: sin ellos, algunas no se pueden responder.

## Datos

- **Censo 2024:** microdatos públicos y anonimizados del [Instituto Nacional de Estadísticas (INE)](https://censo2024.ine.gob.cl),
  Censo de Población y Vivienda 2024, licencia [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es). No vienen
  en el repo: `ingest/censo/` los descarga del INE, los carga y los valida. Los
  [términos de uso](https://www.ine.gob.cl/terminos-de-uso-y-licencia-de-datos-abiertos) prohíben intentar identificar a las
  personas.
- **Frutícola Las Vertientes:** empresa, cifras y documentos **inventados** (`dominios/fruticola/generar_datos.py` y
  `generar_documentos.py`). Cualquier parecido con una empresa real es coincidencia.
- **Datos personales de prueba:** nombres, direcciones y teléfonos generados con Faker. Los RUT tienen dígito
  verificador válido, pero con números sobre 50 millones, un rango que no usan las personas naturales. Los correos usan
  dominios `.example`.

## Créditos

Este proyecto se apoya en software, modelos y datos abiertos:

- [Ollama](https://ollama.com), para servir los modelos en el equipo.
- [Qwen](https://github.com/QwenLM) (Alibaba Cloud), los modelos de lenguaje.
- [bge-m3 y bge-reranker-v2-m3](https://huggingface.co/BAAI) (BAAI), embeddings y reranker.
- [GLiNER](https://github.com/urchade/GLiNER) y el modelo `urchade/gliner_multi_pii-v1`, para detectar datos personales.
- [Open WebUI](https://github.com/open-webui/open-webui), la interfaz de chat. Se usa con su marca original, como pide su
  licencia (BSD-3 con cláusula de marca).
- [PostgreSQL](https://www.postgresql.org) y [pgvector](https://github.com/pgvector/pgvector).
- El **Instituto Nacional de Estadísticas (INE)** de Chile, por los microdatos del Censo 2024.

Cada uno conserva su propia licencia.

## Licencia

[Apache 2.0](LICENSE).
