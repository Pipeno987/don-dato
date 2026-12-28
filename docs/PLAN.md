# Plan de implementación

Objetivo del piloto: entender cómo se comporta la solución (cómo hay que hacerle las preguntas, cómo entrega los resultados, dónde se equivoca y cuánto tarda) usando los **microdatos públicos del Censo 2024**, todo en la máquina de desarrollo y sin que los datos salgan del equipo. Después se adapta a datos de una pyme (Fase 6).

Cada fase tiene un criterio de **listo**. No se avanza sin cumplirlo.

---

## Fase 0 · Entorno y esqueleto del repo

- [x] Verificar Docker y Docker Compose; verificar que los contenedores pueden llegar a Ollama del host.
- [x] Verificar qué backend usa Ollama con la RX 7600 (Vulkan o ROCm) y anotar la velocidad base de un 9B.
- [x] Descargar `bge-m3` en Ollama.
- [x] Estructura del repo (`services/`, `ingest/`, `eval/`, `data/`, `docs/`) y `docker-compose.yml` con PostgreSQL + pgvector.
- [x] `.env.example`, `.gitignore`, `docs/BITACORA.md`.
- [x] Script de prueba rápida: conecta a Postgres, crea la extensión `vector`, pide un embedding a Ollama y una respuesta al LLM.

**Listo cuando:** `docker compose up` levanta la base y el script de prueba pasa entero.

## Fase 1 · Carga del Censo 2024

Fuente: base de datos del Censo de Población y Vivienda 2024 publicada por el INE (4-dic-2025): microdatos de personas, hogares y viviendas a nivel comuna-área, con manual de uso y diccionario de variables.

- [x] Descargar microdatos, manual y diccionario desde ine.gob.cl a `data/raw/` (no versionar; anotar URL y fecha de descarga). _(El manual de uso de microdatos no se encontró publicado; se usan la Síntesis, la presentación de microdatos y la nota técnica N6. Ver bitácora.)_
- [x] Revisar el diccionario y proponer el esquema `censo` en Postgres: tablas `personas`, `hogares`, `viviendas` y sus llaves de unión.
- [x] Cargar los datos (la tabla de personas tiene ~18,5 millones de filas: usar `COPY`, no inserts fila a fila) e indexar por región y comuna.
- [x] **Catálogos**: tablas de código → etiqueta a partir del diccionario (región, comuna, sexo, nivel educativo, tipo de vivienda, etc.). Las variables vienen codificadas, así que sin esto el modelo no puede responder.
- [x] **Diccionario semántico** en YAML: glosario de variables y métricas (población total, razón hombre-mujer, índice de envejecimiento, años de escolaridad promedio, etc.) con su definición, su SQL y la fuente en el manual del INE. Es el artefacto de gobierno de datos y la base de la capa semántica.
- [x] Validar contra cifras oficiales: total de personas censadas = **18.480.432**; razón hombre-mujer = **94,3** hombres por cada 100 mujeres.

**Listo cuando:** la base se carga con un comando, las dos cifras oficiales cuadran y el diccionario cubre al menos 10 métricas.

## Fase 2 · Text-to-SQL con capa semántica + evaluación

- [x] Levantar WrenAI conectado a Postgres (rol de solo lectura) y a Ollama. *WrenAI 0.18 ya no trae LLM: se usa como motor (traduce SQL sobre el MDL) y el ciclo con Ollama es nuestro (DECISIONES §9).*
- [x] Cargar el diccionario de la Fase 1 como MDL (modelos, relaciones, métricas). *`semantica/generar_wren.py`.*
- [x] Set de evaluación: 30 preguntas sobre el censo con su SQL correcto (simples, con joins persona-hogar-vivienda, por territorio, ambiguas). Cuando exista, contrastar la respuesta con la cifra publicada por el INE.
- [x] Registrar cómo conviene formular las preguntas: qué falla al preguntar "en lenguaje de calle" y qué mejora al agregar definiciones a la capa semántica.
- [x] Harness `eval/text2sql.py` que mida: acierto por ejecución (mismas filas que el SQL correcto), tiempo total y tiempo al primer token.
- [x] Comparar: Qwen3.6 35B-A3B, Qwen 3.5 9B y SQRL-9B (si hay GGUF o se puede convertir). *SQRL-9B pospuesto: sin GGUF, 19 GB BF16.*
- [x] Probar caché de prefijo: el esquema y la capa semántica siempre primero y en el mismo orden.

**Listo cuando:** existe una tabla comparativa en `docs/` y una decisión de qué modelo usa la oferta base.

✅ Cumplido (11-dic-2026): `docs/EVAL_TEXT2SQL.md` y DECISIONES §10 (Qwen 3.6 35B-A3B + capa semántica en el prompt).

## Fase 3 · RAG sobre documentos

Corpus del piloto: los PDF del INE (manual de uso, diccionario de variables, síntesis de resultados). No tienen datos personales, así que el enmascarado se prueba aparte con textos ficticios.

- [x] Pipeline de ingesta: extraer texto → cortar en fragmentos → enmascarar PII (GLiNER + regex RUT con dígito verificador) → embeddings `bge-m3` → pgvector.
- [x] Generar ~50 reclamos ficticios con datos personales falsos (nombres, RUT, teléfonos, direcciones), etiquetarlos y comparar los tres modelos GLiNER; priorizar *recall*.
- [x] Metadata de permisos por fragmento y filtro **antes** de la búsqueda.
- [x] Reranker y respuesta del LLM con cita de los fragmentos usados.
- [x] Evaluación: 20 preguntas sobre la metodología del censo ("¿qué cuenta como hogar?", "¿cómo se define el área rural?"). Incluir preguntas que en realidad son de números, para comprobar que se derivan a SQL y no a RAG.

**Listo cuando:** cero PII visible en lo indexado y respuestas con citas en las 20 preguntas.

✅ Cumplido (11-dic-2026): 0 de 177 datos personales en lo indexado; 20/20 respuestas citan la fuente correcta; 28/28 preguntas bien enrutadas (`docs/EVAL_RAG.md`).

## Fase 4 · Interfaz única

- [x] Open WebUI con usuarios y roles (grupos `usuarios` y `atencion_clientes`; registro cerrado).
- [x] ~~WrenAI conectado por MCP; RAG como herramienta.~~ Reemplazado por un servicio `asistente` propio que llama a los dos caminos (DECISIONES §12).
- [x] El chat decide si la pregunta va a SQL o a RAG, y muestra el SQL o las citas.

**Listo cuando:** una persona puede hacer las 50 preguntas de evaluación desde un solo chat.

## Fase 5 · Endurecimiento

- [x] Rol de BD de solo lectura revisado; límites de tiempo y de filas por consulta.
- [x] Logs con plazo de retención definido; respaldos de la base.
- [x] Acceso remoto por VPN (Tailscale o WireGuard), documentado.
- [x] Telemetría de todas las herramientas desactivada y verificada.

Detalle en `docs/OPERACION.md` y DECISIONES §13.

**Después de la Fase 5:** evaluar SQRL-9B para la versión de equipos con 16 GB de RAM, donde hoy el Qwen 3.5 9B acierta 83% contra 90–93% del 35B. No reemplaza al 35B en equipos de 32 GB: no sería más rápido y sus fallas pendientes son de significado, no de SQL. Requiere convertirlo a GGUF (hoy son 19 GB en BF16).

## Fase 6 · Empaquetado para un cliente

- [x] Adaptar a datos de pyme (ventas, clientes, productos, reclamos), ficticios o de un cliente piloto: nuevo esquema y nueva capa semántica, reutilizando el resto.
- [x] Script de instalación del "equipo" (de máquina limpia a funcionando).
- [x] Guía de dimensionamiento de hardware según usuarios.
- [x] Checklist de Ley 21.719 para la implementación (base legal, encargo de tratamiento, retención).
- [x] Datos propios desde planillas, sin escribir código (`empresa.sh`, DECISIONES §17), también en Windows y Mac (§19).
- [ ] Probar las demos y los datos propios en un Windows y un Mac de verdad.
