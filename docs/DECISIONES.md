# Decisiones y su porqué

Registro de lo decidido al diseñar la idea (dic-2026). Si algo cambia, agregar una entrada nueva en vez de borrar la anterior.

## 1. Dos caminos: text-to-SQL para números, RAG para texto

RAG recupera unos pocos fragmentos parecidos; no recorre todas las filas. Una pregunta como "¿cuánto vendí en marzo?" necesita sumar todo, así que con RAG el LLM inventaría un total. Para tablas se usa text-to-SQL (la base calcula, el LLM explica). RAG queda para texto libre: reclamos, tickets, contratos, políticas.

## 2. La capa semántica es el diferencial

El text-to-SQL rara vez falla por sintaxis; falla por significado ("cliente activo", "venta neta"). Definir glosario y métricas es gobierno de datos aplicado, y eso es lo que una pyme no puede comprar armado. El hardware y el software base sí se venden armados (p. ej. NAS de QNAP con RAG local), así que no se compite como "la caja".

## 3. Todo local

Argumento de venta y de cumplimiento (Ley 21.719 vigente desde 1-dic-2026). Correr en local no basta por sí solo: también hay que enmascarar PII antes de indexar, filtrar por permisos antes de buscar y definir retención de logs. Los vectores también se tratan como datos personales.

## 4. Modelo de 9B como objetivo de costo (por validar)

Para text-to-SQL, un 9B especializado rinde casi igual que uno grande: SQRL-9B con votación de 8 intentos queda a menos de 1 punto del modelo de 35B de su misma familia en BIRD. Un 9B general (sin especializar) se queda corto en algunas tareas. En RAG de síntesis y en preguntas ambiguas sí se nota la diferencia; se compensa con capa semántica, ejemplos validados y mostrando el SQL.

## 5. Hardware

- **Descartada:** RX 580 (sin soporte ROCm, ~58 s al primer token con un prompt de 4.000 tokens, 185 W, riesgo de tarjeta gastada).
- **Solo piloto o presupuesto mínimo:** RX 6600 / tarjetas de 8 GB (~20 s al primer token con 4.000 tokens; no caben dos modelos a la vez).
- **Oferta base (≤ 5–6 usuarios):** GPU de 12–16 GB, de preferencia NVIDIA (procesa más rápido los prompts largos). Referencias en Chile, dic-2026: RTX 5060 Ti 16 GB sola ~$1,18 M; PC armado con ella y 32 GB ~$2,18 M. Ahorro real si se reutiliza un PC del cliente.
- **Alternativa de igual precio y más capacidad:** mini PC Ryzen AI Max+ 395 de 64 GB (~USD 2.200), que corre el 35B-A3B. Precios al alza por la DRAM.
- **10–30 usuarios simultáneos:** GPU NVIDIA de 24–32 GB + vLLM.

## 6. Interfaz

Open WebUI por ser el chat autoalojado más maduro y por soportar MCP (para conectar WrenAI). Su licencia es BSD-3 con una cláusula de marca: revisar antes de rebrandear. Alternativas: AnythingLLM (MIT, más simple, centrado en documentos) y RAGFlow (documentos largos y desordenados; más pesado).

## 7. Modelo de negocio (borrador)

Implementación (con o sin hardware incluido) + mensualidad de soporte y mejoras. Por decidir: equipo en la oficina del cliente vs. servidores propios con un espacio aislado por cliente (cambia costos, contratos y obligaciones legales).

## 8. Piloto con los microdatos del Censo 2024

El objetivo del piloto es aprender cómo se le hacen las preguntas al sistema y cómo entrega los resultados, no vender aún. El censo sirve bien para eso:
- Es público y viene innominado: no hay riesgo legal al trabajar con él.
- Es grande (~18,5 millones de personas): pone a prueba la carga y los tiempos de consulta.
- Sus variables vienen codificadas: obliga a construir catálogos y capa semántica, que es justo el diferencial del producto.
- Tiene cifras oficiales publicadas: hay contra qué validar las respuestas.

Limitaciones: no tiene preguntas de negocio (ventas, márgenes) ni texto libre con datos personales. Por eso el RAG del piloto usa los PDF del INE, el enmascarado se prueba con textos ficticios y la adaptación a datos de pyme queda para la Fase 6.

## 9. WrenAI ya no trae su propio LLM: el agente lo ponemos nosotros (11-dic-2026)

Al empezar la Fase 2 se vio que WrenAI cambió. La app con Docker (interfaz, servicio de IA con su propio pipeline de LLM, Qdrant) quedó retirada como "GenBI Classic". El proyecto actual (`wrenai` 0.18.1, Apache-2.0 en todo el código) es:
- un **motor de capa semántica**: el MDL se escribe en YAML (modelos, columnas calculadas, relaciones, vistas, cubes, reglas y métricas en `knowledge/`), y el SQL escrito sobre los modelos se traduce al dialecto de la base;
- un **servidor MCP** (`wren serve mcp`) para que un agente consulte el esquema y ejecute SQL;
- **sin LLM propio**: `wren ask` solo arma un prompt para un agente externo.

Consecuencias:
- El ciclo pregunta → SQL lo controlamos nosotros, con Qwen vía Ollama. El harness de `eval/text2sql.py` es el prototipo de ese ciclo.
- `semantica/censo.yml` sigue siendo la fuente de verdad. El proyecto Wren (`semantica/wren/`) se genera desde ese archivo y la base con `semantica/generar_wren.py`.
- Auditoría del paquete: sin telemetría. Solo llaman a servicios externos `wren cloud` y el despliegue de "genbi" (Vercel/unpkg), que no se usan.
- En la Fase 4 Open WebUI puede conectarse a `wren serve mcp`. Si la evaluación muestra que Wren no mejora el acierto, la alternativa es un MCP propio pequeño sobre la capa semántica en YAML.

## 10. Modelo de la oferta base: Qwen 3.6 35B-A3B con la capa semántica en el prompt (11-dic-2026)

> Desde el 27-dic-2026 el equipo de desarrollo usa Qwen 4 35B-A3B (§16). El instalador sigue con Qwen 3.6.

Decidido por el responsable del proyecto a partir de la evaluación de la Fase 2 (`docs/EVAL_TEXT2SQL.md`).

**Modelo: Qwen 3.6 35B-A3B (Q4_K_M), sin razonamiento ni voto.**
- Acierta 90% contra 83% del 9B.
- Es mejor justo en las trampas de significado (5/5 contra 3/5). Un número equivocado dicho con seguridad es el peor error para el cliente.
- Al ser MoE, genera tan rápido como el 9B (42 contra 36 tok/s).
- Ocupa 21 GB: unos 6 GB en una GPU de 8 GB y el resto en RAM.

**Requisitos del equipo:** 32 GB de RAM y una GPU de 8 GB.
- Para equipos de 16 GB de RAM, la alternativa es Qwen 3.5 9B (83%), reforzando la capa semántica con las trampas que falla.

**Contexto: la capa semántica (`semantica/censo.yml`) va en el prompt y el SQL se genera directo para Postgres.**
- WrenAI queda fuera del camino crítico, porque no mejoró el acierto (87% contra 90% con el 35B; 70% contra 83% con el 9B).
- El generador `semantica/generar_wren.py` se mantiene por si en la Fase 4 conviene exponer su MCP.

**Consecuencias:**
- **Arranque en frío.** Cargar el modelo y procesar el contexto toma unos 55 s. El servicio debe precargar ambos al arrancar y mantenerlos con `keep_alive` largo; con la caché, el primer token sale en ~1,7 s.
- **Mejoras de acierto.** Se buscan en la capa semántica, no en un modelo más grande.
- **Validación pendiente.** Antes de comprometer cifras ante un cliente, hay que validar con un set de preguntas nuevo: el actual se usó para ajustar el contexto.

## 11. Enmascarado con reglas + GLiNER multilingüe, y un rol aparte para leer el RAG (11-dic-2026)

Decidido al cerrar la Fase 3 (`docs/EVAL_RAG.md`).

**Detector de datos personales: reglas + `urchade/gliner_multi_pii-v1`, con umbral 0,5.**
- Tapa 177/177 datos de los reclamos ficticios. GLiNER2-PII llega a 176/177 y queda como alternativa.
- `nvidia/gliner-PII` se descarta: está entrenado en inglés y en español pierde un cuarto de los nombres.

**Reparto entre reglas y modelo:**
- Las reglas se aplican primero y cubren lo que tiene formato: RUT con dígito verificador, teléfonos y correos. Son exactas y no dependen del modelo.
- El modelo cubre nombres y direcciones.
- Una lista de nombres de territorios y de palabras genéricas evita enmascarar "Región de O'Higgins" o "mujeres de 15 años".
- Un nombre de persona que coincide con una comuna se enmascara igual: ante la duda, privacidad.

**Permisos: dos roles de lectura distintos.**
- `lector_llm` ejecuta el SQL que escribe el LLM y no tiene acceso al esquema `rag`.
- `rag_lector` lee los fragmentos con seguridad por fila (RLS) según `app.grupos`, que fija la aplicación con los grupos del usuario autenticado.
- Si el LLM pudiera ejecutar SQL con el rol del RAG, podría fijarse `app.grupos` a sí mismo y saltarse los permisos.

**Modelos en CPU y sin red en tiempo de ejecución.**
- GLiNER y el reranker usan PyTorch solo CPU, para dejar la GPU al LLM.
- Los modelos de Hugging Face se descargan una vez a `HF_HOME`. Después corren con `HF_HUB_OFFLINE=1`.
- El cliente en la nube de GLiNER2 (`GLiNER2API`) no se usa.

## 12. Un servicio asistente propio detrás de Open WebUI, en vez de herramientas MCP (11-dic-2026)

Decidido en la Fase 4 (`docs/EVAL_CHAT.md`). Reemplaza el "WrenAI conectado por MCP; RAG como herramienta" del plan original.

**Open WebUI ve un solo modelo, «asistente-censo».**
- Lo sirve `asistente/`, una API compatible con OpenAI en la red interna de Docker.
- Open WebUI no habla con Ollama, así que el usuario no puede saltarse el asistente eligiendo el LLM "pelado".

**El enrutamiento lo decide el código, no el LLM con herramientas.**
- El enrutador de la Fase 3 (28/28) elige SQL o documentos. Después, el código llama al camino que corresponde con el rol de base de datos de ese camino.
- Con herramientas MCP, el LLM decidiría qué llamar y con qué argumentos. Los permisos (los grupos del RAG) quedarían a un argumento de distancia del modelo.
- WrenAI ya estaba fuera del camino crítico (§10), así que el MCP de Wren no aportaba nada.

**Identidad firmada, grupos desde Open WebUI.**
- Open WebUI firma un JWT (HS256, 5 min) con el id y el rol del usuario. Sin JWT válido el asistente no responde, y los usuarios `pending` tampoco.
- Los grupos se mandan en un encabezado propio (`{{USER_GROUPS}}`) porque el JWT no los trae.
- Ese encabezado no va firmado. Se confía en él porque el asistente solo es accesible desde la red interna y con `ASISTENTE_API_KEY`. Si algún día el asistente se expone fuera de Docker, los grupos tienen que ir firmados o resolverse en el asistente.
- Solo los grupos de `GRUPOS_RAG` llegan a `app.grupos`; cualquier otro grupo de Open WebUI se ignora.

**Open WebUI sin red y sin funciones que mezclen datos.**
- Se desactivan: `OFFLINE_MODE`, comunidad, búsqueda web, generación de imágenes, ejecución de código, memorias, notas y calendario.
- Se desactiva la subida de archivos: su RAG propio los indexaría sin pasar por el enmascarado de datos personales.
- Se desactiva la generación automática de títulos y sugerencias: cada una gastaría una llamada al LLM por mensaje.
- Imagen `slim`, que no trae modelos de embedding.
- Se mantiene la marca de Open WebUI. Su licencia solo permite quitarla con 50 usuarios o menos, con permiso escrito o con licencia empresarial; para una pyme de 1 a 5 personas sería posible, pero se decide cuando haya un cliente.

**Preguntas de seguimiento.** Si la conversación tiene historial, el LLM reescribe la última pregunta para que se entienda sola ("¿y en Valdivia?" → "¿Cuántas personas viven en la comuna de Valdivia?"). La respuesta muestra cómo la entendió.

## 13. Red cerrada, todo en PostgreSQL, plazos de 90/14 días y Tailscale (12-dic-2026)

Decidido en la Fase 5. Detalle operativo en `docs/OPERACION.md`.

**Los contenedores no tienen salida de red.**
- La base, el asistente, Open WebUI y la mantención viven en una red de Docker `internal`. La telemetría queda bloqueada aunque alguna librería la traiga encendida.
- Lo que tiene que entrar o salir pasa por "puertas" socat con un único destino fijo: el chat y la base en `127.0.0.1`, y Ollama vía `ollama.internal`.
- Se verificó desde cada contenedor: sin acceso a internet, a la red local, a otros puertos del equipo ni a DNS externo.
- Se descartó apagar la telemetría herramienta por herramienta: no se puede auditar cada versión nueva, y la red cerrada sí se verifica de una vez.

**Open WebUI guarda en PostgreSQL**, en su propia base `openwebui` con su propio rol.
- Así un solo respaldo cubre todo y los plazos se aplican con SQL.
- Se evita además un SQLite dentro de un volumen.
- Su rol no puede conectarse a la base del negocio.

**Plazos.**
- Conversaciones y registro de uso: 90 días.
- Respaldos: 14 días.
- Ley 21.719 pide guardar lo mínimo necesario. 90 días alcanza para revisar dudas y errores del trimestre, y lo vencido sobrevive como máximo 14 días más en respaldos.
- El registro de uso no guarda la pregunta ni la respuesta: guarda quién, por qué camino, el SQL y el tiempo.

**Límites de la base para los roles del LLM.** 30 s por consulta, 5 conexiones, 2 GB de temporales y sin `pg_sleep`. El texto-a-SQL equivocado o malicioso no puede dejar la base ocupada.

**Tailscale para el piloto, WireGuard como alternativa.**
- Tailscale no pide abrir puertos y funciona detrás de CGNAT, que es lo común en las pymes chilenas con fibra residencial.
- Va con `--no-logs-no-support`.
- `tailscale serve` publica el chat con HTTPS solo dentro de la VPN.
- El servidor de coordinación conoce qué equipos hay, pero no ve el tráfico.
- Si el cliente no acepta un tercero, se usa WireGuard propio. Requiere IP pública o abrir un puerto.

**Una pregunta a la vez.** Se mantiene la fila en el asistente en vez de `OLLAMA_NUM_PARALLEL`. Con 3 personas a la vez, la última espera ~17 s en cifras y ~26 s con documentos, aceptable para 1 a 5 usuarios. Paralelizar repartiría la misma GPU y además dividiría la caché de contexto.

## 14. Una carpeta por empresa, permisos por área en PostgreSQL y un instalador de un comando (12-dic-2026)

Decidido en la Fase 6, con la frutícola ficticia «Las Vertientes» como caso. Detalle en `docs/FRUTICOLA.md`.

**Cada empresa es una carpeta `dominios/<nombre>/`, no una copia del código.**
- Trae su `dominio.yml` (modelo, áreas, permisos, grupos de Open WebUI), su capa semántica, su esquema, el mapeo de planillas (`carga.yml`) y sus preguntas de evaluación.
- El asistente atiende las que diga `DOMINIOS` en `.env`. Cada una es un modelo en Open WebUI (`asistente-fruticola`), visible solo para sus grupos.
- El censo pasó a ser un dominio más y su prompt quedó idéntico, verificado.

**Permisos por área, aplicados en la base y no en el prompt.**
- Cada grupo de Open WebUI se traduce en áreas (las tablas que puede leer el SQL) y en grupos de documentos.
- PostgreSQL filtra con seguridad por fila (`app.areas`), y el rol del modelo no puede leer las columnas con RUT ni nombres de trabajadores.
- Al modelo solo se le muestran las tablas del área. Si su SQL nombra otra, se responde «tu área no tiene acceso» sin ejecutarlo.
- Se revocó `set_config` a PUBLIC para que el SQL del modelo no pueda cambiarse sus propias áreas.
- Se descartó filtrar solo en el prompt: un modelo equivocado o engañado podría consultar igual.

**Carga desde planillas del ERP (Excel/CSV), no conexión directa al ERP.**
- Es lo que una pyme puede entregar sin integración.
- `carga.yml` dice qué planilla va a qué tabla y con qué columnas. `ingest.planillas` valida tipos, llaves y totales antes de cargar.

**Un instalador de un comando (`instalar.sh`), probado en una VM limpia.**
- Revisa el equipo, elige el modelo según la RAM, instala Docker, Ollama y uv, y crea `.env` con claves aleatorias. Copia los modelos desde un disco (o los descarga), carga los datos y configura Open WebUI.
- Es idempotente: al repetirlo salta lo que ya está.
- La VM encontró tres fallas que en el equipo de desarrollo no aparecían, porque ahí el entorno estaba configurado a mano:
  - el contexto por omisión de Ollama, que rechaza el prompt de ~9.000 tokens;
  - carpetas privadas por un `umask` que se escapó;
  - un esquema `censo` que se daba por existente.

**Direcciones con una regla, además de GLiNER.** En un documento de la frutícola, una firma con solo RUT, teléfono y dirección dejó la dirección sin enmascarar: el modelo no la reconoció sin un nombre al lado. Se agregó una regla «Calle 1234, Comuna», y cuando el modelo y la regla ven la misma dirección, se tapa la unión de ambos tramos. Medido:
- frutícola: direcciones 18–20/21 → 21/21;
- reclamos del censo: siguen en 177/177, con la misma precisión.

## 15. Descarga en Excel de las respuestas con números (12-dic-2026)

**Qué.** Cuando una respuesta SQL trae más de una fila, el chat muestra «📥 Descargar todas las filas en Excel». El archivo trae una hoja con los datos (encabezado fijo y filtros) y otra con la pregunta, la fecha, el SQL y un aviso si se llegó al máximo de filas.

**El enlace guarda la consulta, no los datos.** Se generan al hacer clic: se vuelve a correr el SQL con `lector_llm` y las mismas áreas, hasta 100.000 filas (`EXPORT_MAX_FILAS`), y el Excel se arma en memoria.
- No quedan planillas con datos en el disco ni en los respaldos.
- La seguridad por fila y las columnas ocultas se aplican igual que en el chat.
- El enlace dura 24 horas (`EXPORT_HORAS`).
- Costo: los datos son los del momento del clic, no los del momento de la pregunta. En una base que se carga desde planillas, casi siempre es lo mismo.

**Solo descarga quien preguntó.** La puerta web pasó de socat a nginx para mandar `/descargas/` al asistente. El asistente le pregunta a Open WebUI (`GET /api/v1/auths/`, con la cookie de sesión) quién es el usuario y lo compara con el dueño del enlace.
- Se descartó firmar las cookies de Open WebUI desde el asistente: habría que darle `WEBUI_SECRET_KEY`, y no vería las sesiones cerradas.
- Se descartó dejar el archivo como adjunto de Open WebUI: el asistente no tiene una sesión del usuario para subirlo.
- Se descartó un enlace «secreto» sin sesión: cualquiera que lo viera podría bajar los datos.

**El modelo no participa.** No lee las filas del Excel, así que su tamaño no cambia la velocidad ni la memoria del LLM. Medido: 511 filas en 0,1 s, y 100.000 filas × 6 columnas en ~6 s (3 MB).

**Fórmulas.** Un texto de la base que empiece con «=» se guarda como texto, no como fórmula, para que una planilla del ERP no pueda meter una fórmula en el Excel de otra persona.

**Límites que quedan:**
- El Excel trae exactamente lo que dice el SQL mostrado. Si el modelo agregó un `LIMIT` o agrupó, el archivo también.
- Conceptos como «cliente frecuente» no están definidos en la capa semántica. El modelo elegiría un criterio por su cuenta, aunque se vea en el SQL.
- Las áreas quedan fijadas al momento de la pregunta. Si a alguien le quitan un área, su enlace sigue sirviendo hasta que vence (máximo 24 horas).

## 16. Qwen 4 35B-A3B en el equipo de desarrollo, con Ollama 0.40.26 y ROCm (27-dic-2026)

**Qué.** Se pasó de Qwen 3.6 a Qwen 4 35B-A3B (Q4_K_M, sin razonamiento) en el equipo de desarrollo. La calidad es equivalente y responde más rápido desde el chat. El instalador sigue usando Qwen 3.6 para clientes, porque la etiqueta oficial de Ollama (`qwen4:35b-a3b`, 37 GB) no se ha probado.

| Prueba | Qwen 3.6 (11 y 12-dic, Ollama 0.40.15) | Qwen 4 (27-dic, Ollama 0.40.26) |
|---|---|---|
| Censo, números | 27/30 | 28/30 |
| Censo, documentos (términos clave) | 18/20 | 19/20 |
| Chat, cifras del censo | 28/30, 12 s | 29/30, 7 s |
| Chat, documentos del censo (fuente correcta) | 20/20, 17 s | 20/20, 22 s |
| Frutícola, números | 47/48 | 45/48 (43/48 antes del arreglo de permisos, abajo) |
| Frutícola, documentos (términos clave) | 15/15, 9 s | 15/15, 15 s |
| Enrutamiento (censo + frutícola) | 48/48 | 48/48 |

- **Fallos en la frutícola.** Quedan tres (t01, t02 y q03) y son de forma: un decimal de más, la lista completa en vez de la especie ganadora y un desglose por variedad sin el total. En la primera corrida fallaron además dos preguntas sin acceso.
- **Preguntas sin acceso.** Qwen 4 a veces explica en prosa que le faltan tablas, en vez de escribir una consulta. No es una fuga, pero el usuario veía un error confuso. `asistente/sql.py` ahora responde que los datos de su área no alcanzan. Después del arreglo, las de permisos dan 4/4 en la evaluación completa.
- **u04** es inestable: a veces cuenta la «no respuesta» (−99) como si no tuviera agua de red. Conviene reforzarlo en la capa semántica.

**El modelo.** `qwen4:35b-local` se creó con el GGUF de Unsloth que ya estaba en el equipo. Viene en dos archivos que Ollama no puede usar en exFAT (necesita enlaces duros), así que se unieron con `llama-gguf-split --merge` antes de `ollama create`. Ollama 0.40.15 no lo carga (`unknown pre-tokenizer type: 'qwen4'`); la 0.40.21 es la primera que lo anuncia.

**Se mantiene ROCm, con un ajuste para la RX 7600.** Con Ollama 0.40.26 y flash attention, Qwen 3.6 y Qwen 4 devolvían «33333…». Es una falla del compilador de ROCm 7.2.1 solo para el chip gfx1102 ([llama.cpp 34186](https://github.com/ggml-org/llama.cpp/issues/34186)).
- Arreglo: `HSA_OVERRIDE_GFX_VERSION=11.0.0` en el servicio de Ollama, para usar el código del gfx1100. Los embeddings dan lo mismo, así que no hay que volver a indexar.
- Descartados: apagar flash attention (Qwen 4 bajó a 3–20 tok/s) y Vulkan (funciona, pero la primera pregunta tarda 82 s contra 38 s).
- No es una solución oficial de AMD. Hay que quitarlo cuando Ollama se compile con clang 23 o más nuevo.

**Tope a la caché de prompts del motor.** Por omisión crece hasta 8 GB de RAM y desplaza al modelo, que se lee con mmap: después vuelve a leerse del disco.
- Medido tras las evaluaciones: 7,7 GB de caché y 18 GB de RAM usada. Los documentos de la frutícola pasaron a 33 s.
- Con `LLAMA_ARG_CACHE_RAM=1024`: 11 GB de RAM usada y 14 s.
- Se eligió 2048 para guardar más áreas a la vez (cada prompt ocupa unos 300 MB). Medido en el servicio con la frutícola completa y la concurrencia: la caché se mantuvo dentro de los 2 GB, la RAM usada no pasó de 15 GB y los documentos tardan 15 s.

**Alternativa descartada: servir con llama.cpp sin Ollama.** Obligaba a cambiar `asistente/`, `rag/`, la red y el instalador, sin una ventaja que lo justificara.

## 17. Datos propios: una ficha en Excel en vez de archivos técnicos (28-dic-2026)

**Contexto.** Agregar una empresa exigía escribir a mano cuatro archivos (YAML y SQL). Una pyme sin alguien técnico no podía.

**Decisión.** `empresa.sh` lee las planillas, propone tablas, tipos, cruces y tratamiento de datos personales, y lo escribe en
un Excel (la ficha). La persona lo corrige y el programa genera los cuatro archivos.

- **Un solo repo, dos instalaciones.** La demo y los datos reales comparten el código. El instalador no deja poner una empresa
  propia sobre la demo: sus usuarios de prueba comparten nombres de área.
- **La propuesta sale de reglas, no del LLM.** Siempre da lo mismo, se puede probar sin modelo y no inventa columnas.
- **Los datos personales no entran a la base.** Se omiten o se cambian por un código. Es más seguro que cargarlos y ocultar la
  columna, que es lo que hace la frutícola.
- **Las medidas propuestas no se usan hasta que alguien las aprueba.** Una suma que incluye documentos anulados es peor que
  ninguna.
- **Cada carga vuelve a analizar las planillas.** Así entran solas la hoja del mes nuevo y el archivo del año nuevo, y se avisa
  si un título cambió o falta una columna.

**Límites.** La detección de datos personales se guía por títulos y formas: puede fallar y hay que revisarla. Las medidas de la
ficha usan una sola tabla; las que cruzan varias se escriben a mano.

## 18. Dos demos separadas: datos reales o ficticios (28-dic-2026)

**Contexto.** La demo traía solo la frutícola ficticia. Quien la prueba puede preferir datos reales, cuyas respuestas se
pueden comparar con una cifra publicada.

**Decisión.** Dos demos, y cada persona levanta la que quiera: `demo/censo.yml` (Censo 2024) y `demo/fruticola.yml`. El
instalador ofrece las mismas dos.

- **No se mezclan.** Cada una tiene su base, su chat y sus usuarios. Comparten el nombre del proyecto de Docker, así que levantar
  una reemplaza a la otra sin borrar sus datos, y los modelos se descargan una sola vez.
- **El censo de la demo trae solo material del INE.** Los 50 reclamos ficticios del piloto quedan para las evaluaciones: se
  sacan con una variante (`dominios/censo/dominio.solo_reales.yml`), sin tocar la configuración con que se midió.
- **Los datos se descargan del INE en cada equipo**, no van en el repo: pesan cerca de 480 MB y su licencia (CC BY-SA 4.0) es
  distinta de la del código. Sus términos prohíben intentar identificar personas, y la guía lo dice.

**Límite.** Si el INE cambia sus enlaces, la demo del censo no se puede preparar hasta actualizarlos en
`ingest/censo/descargar.py`. La carga siempre se compara con las cifras oficiales, así que un archivo distinto no pasa en silencio.

## 19. Datos propios en Windows y Mac, con Docker (28-dic-2026)

**Contexto.** Los datos propios solo se podían usar en Linux, por dos scripts: `instalar.sh` (apt, systemd, cortafuegos) y
`empresa.sh`. El resto ya corría en Docker, también en la demo.

**Decisión.** Los mismos comandos en los tres sistemas. En Windows y Mac, `empresa.cmd` y `empresa.sh` solo llaman a Docker: la lógica
está en Python (`empresa/`), dentro de un contenedor, y es la misma que en Linux.

- **Claves al azar por instalación,** en `.env`. Las de la demo son públicas.
- **Leer planillas y revisar la ficha corre sin ninguna red** (`network_mode: none`). Al cargar, la herramienta entra a la red interna,
  que no tiene salida; los modelos los descarga Ollama.
- **Solo planillas.** Los modelos para documentos no se descargan (3,5 GB menos). Cuando exista el cargador de PDF habrá que
  agregarlos.
- **Modelo chico salvo desde 48 GB de RAM.** En Linux el grande se usa desde 32 GB, en un equipo dedicado. Aquí la memoria se comparte
  con Docker y con lo que la persona tenga abierto. El corte de 48 GB es una estimación, no una medición.
- **No se instala en una carpeta que se copia a la nube.** Si la ruta es de OneDrive, iCloud, Dropbox o Google Drive, el primer comando se
  detiene. En Mac, iCloud puede copiar Documentos y Escritorio sin que la ruta lo muestre: por eso la guía pide otra carpeta.
- **Las claves de las cuentas se muestran una vez.** Las crea un contenedor que se borra al terminar, para que no queden en los
  registros de Docker.

**Descartado:** exigir WSL2 y usar `instalar.sh` ahí. Obliga a una pyme a manejar Linux dentro de Windows, y no sirve en Mac.

**Límite.** Se probó en Linux con el mismo camino de Docker. Falta un Windows y un Mac de verdad.

## Preguntas abiertas

- ¿Cuántos usuarios simultáneos tiene un cliente típico? (supuesto: 1 a 5)
- ¿Equipo en la oficina del cliente o servidores propios? (supuesto: oficina del cliente)
- ¿Con qué pyme real se valida después del piloto con el censo? (supuesto: una conocida, con datos anonimizados)

## Competencia vista (no exhaustivo)

- Equipos con IA local para documentos: QNAP (NAS con RAG local, oficinas < 50 personas), Lemony AI, Zylon in a Box (enfocado en grandes empresas reguladas).
- Preguntar a los datos en la nube: Copilot de Power BI, Genie de Databricks, Cortex Analyst de Snowflake, WrenAI Cloud.
- Chile: consultoras con productos sobre documentos (p. ej. Matisi Consulting, wAIse). No se encontró una oferta que combine local + SQL + RAG + gobierno de datos para pymes.
