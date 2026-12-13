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
> Licensed under Apache 2.0.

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
| Modelo de lenguaje | **Qwen 3.6 35B-A3B** en [Ollama](https://ollama.com), sin razonamiento (Qwen 3.5 9B en equipos de 16 GB) |
| Embeddings y reranker | **bge-m3** y **bge-reranker-v2-m3** |
| Datos personales | Reglas + **GLiNER** (`urchade/gliner_multi_pii-v1`), en CPU |
| Base de datos | **PostgreSQL 17 + pgvector**: una sola base para las tablas y los vectores |
| Interfaz | **Open WebUI** |
| Orquestación | Python 3.12 + uv, Docker Compose |

El porqué de cada decisión está en [`docs/DECISIONES.md`](docs/DECISIONES.md).

## Resultados medidos

Todo se midió en un equipo de escritorio (Ryzen 9 3900X, 32 GB de RAM, Radeon RX 7600 de 8 GB). Fuente:
[`docs/BITACORA.md`](docs/BITACORA.md), con el detalle en los archivos `docs/EVAL_*.md`.

**Empresa ficticia: Frutícola Las Vertientes** (exportadora del Maule, 3 temporadas, ~210.000 filas en 15 tablas y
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

## Probar la demo

**Requisitos:** Debian 13, x86_64, **32 GB de RAM** y una GPU de 8 GB con ROCm o CUDA para el modelo de 35B. Con 16 GB
de RAM y sin GPU funciona con Qwen 3.5 9B, más lento. Detalle y costos en Chile: [`docs/HARDWARE.md`](docs/HARDWARE.md).

```bash
git clone https://github.com/Pipeno987/don-dato.git
cd don-dato
./instalar.sh --dominio fruticola --demo
```

El instalador revisa el equipo, instala Docker y Ollama, baja el modelo que corresponde a la RAM, genera claves
aleatorias en `.env`, levanta los servicios, crea los datos ficticios de la frutícola, indexa los documentos y crea un
usuario de prueba por área. La primera vez descarga unos 25 GB de modelos; después funciona sin internet.

Luego abre http://localhost:3000 y entra con uno de los usuarios `PRUEBA_*` de `.env` (por ejemplo, el de campo).
Preguntas para partir:

- *¿Cuántos kilos de cereza se cosecharon en la temporada 2025-26?*
- *¿Cuál fue el retorno FOB por caja de cereza en China en cada temporada?* (el área de campo no tiene acceso)
- *¿A qué temperatura y en cuánto tiempo hay que enfriar la cereza después de cosecharla?*

Antes de instalarlo en una empresa real, lee [`docs/LEY_21719.md`](docs/LEY_21719.md) y
[`docs/OPERACION.md`](docs/OPERACION.md) (respaldos, VPN y plazos).

## Límites

- **Es un piloto, no un producto en uso.** Se probó con datos públicos (Censo 2024 del INE) y con una empresa
  **ficticia**. Todavía no hay un cliente real, y los números de arriba no reemplazan una prueba con los datos y las
  preguntas de una pyme de verdad.
- **Falta un cargador para los PDF y Word de cada empresa.** Hoy la demo usa documentos generados en un formato propio.
- **El instalador solo se probó en Debian 13** (una VM limpia sin GPU y el equipo de desarrollo con AMD). Ubuntu 24.04
  y las GPU NVIDIA están contempladas, pero sin probar.
- **La capa semántica se ajustó con las mismas preguntas que la evalúan.** Hace falta un set nuevo antes de prometer
  cifras con otra empresa.
- **La guía de hardware por número de usuarios es una estimación.** Con la frutícola se midió una persona a la vez.
- **El checklist de la Ley 21.719 no es asesoría legal**: necesita la revisión de un abogado.

## Estructura

```
instalar.sh     instalación completa en un equipo nuevo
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

Requisitos: Docker + Compose, [uv](https://docs.astral.sh/uv/) y Ollama en el host con `qwen3.6:35b` (o `qwen3.5:9b`)
y `bge-m3`.

```bash
cp .env.example .env     # completar claves y rutas
docker compose up -d
uv sync
uv run scripts/smoke_test.py
uv run python services/open-webui/configurar.py   # grupos, usuarios de prueba y modelo en Open WebUI
```

## Datos

- **Censo 2024:** microdatos públicos del [Instituto Nacional de Estadísticas (INE)](https://www.ine.gob.cl). No vienen
  en el repo; `ingest/censo/` los carga y valida.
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
