# Bitácora

Una entrada por fase (o por hallazgo importante): qué se hizo, qué se midió y qué cambió respecto de lo planeado.

---

## 2026-12-11 · Fase 0 · Entorno y esqueleto del repo

**Estado:** ✅ lista. `docker compose up -d` levanta la base y `uv run scripts/smoke_test.py` pasa los 5 pasos.

### Entorno verificado

| Componente | Versión / estado |
|---|---|
| Debian 13, kernel 6.12 | Ryzen 9 3900X · 32 GB · RX 7600 8 GB |
| Docker / Compose | 29.10.2 / v5.8.1 (usuario en el grupo `docker`) |
| Ollama | 0.40.15, servicio systemd, escucha en `127.0.0.1:11434`, contexto 32k, flash attention, caché KV q8_0 |
| Backend GPU | **ROCm 7.2** (`libggml-hip.so`, gfx1102), no Vulkan. Ollama trae ambos y eligió ROCm |
| Modelos | `qwen3.5:9b`, `qwen3.6:35b` (+ variantes propias `-texto` y `-64k`), `bge-m3` (descargado hoy, 1,2 GB) |
| PostgreSQL | 17.12 + pgvector 1.0.0 (`pgvector/pgvector:pg17`, fijada por digest) |
| Python | 3.12 gestionado por uv 0.13.14 (instalado en `~/.local/bin`, sin sudo) |

### Decisiones tomadas en esta fase

- **Repo y base en el disco de Debian (ext4), no en el disco externo.** El disco de 2 TB es exFAT (compartido con Windows): no maneja dueños, permisos ni enlaces simbólicos, así que Postgres, los volúmenes de Docker y los entornos de uv no funcionan ahí. Estimación de uso hasta la Fase 4: ~25–35 GB de los 104 GB libres en `/`. Si falta espacio, la salida es una partición ext4 en ese disco.
- **Datos crudos leídos desde el disco externo.** `DATA_RAW_DIR` apunta a la carpeta de datos del censo, que ya tiene `personas_censo2024.csv` y el diccionario de variables. Se monta en Postgres como `/datos` (solo lectura) para cargar con `COPY` en la Fase 1. Falta verificar que sean los archivos oficiales del INE.
- **Ollama queda en el host y en loopback.** Para que los contenedores lo alcancen se agregó `ollama-proxy` (socat en la red del host) que escucha en `172.17.0.1:11434` (puente `docker0`) y reenvía a `127.0.0.1:11434`. No se tocó el servicio de Ollama y no queda expuesto a la red local.
- **Rol `lector_llm` desde el día uno** (principio 2), con dos capas independientes: sin privilegios de escritura ni de crear objetos (tampoco tablas temporales) y `default_transaction_read_only = on` + `statement_timeout = 60s`. Cada esquema nuevo debe otorgarle `USAGE`/`SELECT` en su script.
- Postgres publicado solo en `127.0.0.1:5432`.

### Velocidad base (prompt de ~4.500 tokens, tipo esquema SQL)

`uv run scripts/bench_ollama.py qwen3.5:9b qwen3.6:35b` · generación de hasta 128 tokens, `think: false`.

| Modelo | Caso | 1er token | Prompt | Generación |
|---|---|---|---|---|
| Qwen 3.5 9B (100% GPU) | prefijo nuevo | **4,0 s** | 1.159 tok/s | 36 tok/s |
| | prefijo en caché | 0,6 s | — | 36 tok/s |
| Qwen3.6 35B-A3B (mayoría en GPU, parte en CPU) | prefijo nuevo | **12,4 s** | 370 tok/s | 42 tok/s |
| | prefijo en caché | 1,6 s | — | 41 tok/s |

Carga en frío del 35B: 16 s. Prueba corta con el 9B: 37–49 tok/s.

Lecturas:
- Con ROCm, la RX 7600 procesa el prompt mucho más rápido de lo que suponía `DECISIONES.md` §5 para tarjetas de 8 GB (~20 s al primer token con 4.000 tokens). El 9B queda en ~4 s.
- **La caché de prefijo es decisiva:** con el esquema siempre primero y en el mismo orden, el primer token baja a 0,6 s (9B) y 1,6 s (35B). Confirma la idea de la Fase 2.
- El 35B-A3B **genera más rápido que el 9B** (solo ~3B parámetros activos por token). Su costo está en procesar el prompt nuevo y en la RAM: no cabe en 8 GB de VRAM y usa la del sistema. En una tarjeta de 8 GB no hay espacio para tener ambos cargados.
- Pendiente para la Fase 2: medir con ROCm y con Vulkan para saber cuánto cambia (Ollama permite forzar el backend).

### Prueba rápida (`uv run scripts/smoke_test.py`)

| Paso | Resultado |
|---|---|
| 1. PostgreSQL + pgvector | OK |
| 2. `lector_llm` lee pero no escribe (ambas capas) | OK |
| 3. Un contenedor llega a Ollama del host | OK (después de la regla de ufw) |
| 4. Embedding bge-m3 (1024 dim) guardado y buscado en pgvector | OK |
| 5. Respuesta del LLM (qwen3.5:9b) | OK |

### Firewall

ufw está activo y bloqueaba las conexiones que llegan al host desde las redes de Docker (172.16.0.0/12). Para que `ollama-proxy` funcione, se agregó esta regla el 11-dic-2026. Es persistente: sobrevive a los reinicios hasta que se borre.

```bash
sudo ufw allow in from 172.16.0.0/12 to 172.17.0.1 port 11434 proto tcp comment 'Ollama para contenedores Docker'
```

Solo abre el puerto 11434 en la IP del puente de Docker y solo para las redes de Docker. Ollama sigue cerrado para la red local.

Para revisarla o quitarla: `sudo ufw status numbered` y luego `sudo ufw delete <número>`. En una instalación nueva (otro equipo con ufw) hay que repetirla. Queda anotada para el script de instalación de la Fase 6.

### Para la Fase 1

- Verificar que `personas_censo2024.csv` y `diccionario_variables_censo2024.xlsx` de `DATA_RAW_DIR` sean los oficiales del INE (fecha, tamaño, número de filas = 18.480.432). Faltan los archivos de hogares y viviendas, el manual de uso y los PDF para la Fase 3.
- Ajustar la configuración de Postgres para la carga (`shared_buffers`, `maintenance_work_mem`, `max_wal_size`) y crear el esquema `censo` con permisos para `lector_llm`.


---

## 2026-12-11 · Fase 1 · Carga del Censo 2024

**Estado:** ✅ lista. `uv run python -m ingest.censo.cargar` borra, carga y valida todo en ~3 min. **566/566 comprobaciones OK**, con 21 métricas en el diccionario semántico.

### Fuentes (descargadas el 11-dic-2026 a `DATA_RAW_DIR`)

| Archivo | Origen | Notas |
|---|---|---|
| `personas_censo2024.csv` | Ya estaba (descargado el 15-dic-2025) | MD5 del ZIP idéntico al publicado por el INE |
| `hogares_censo2024.zip`, `viviendas_censo2024.zip` | `https://storage.googleapis.com/bktdescargascenso2024/` | Repositorio de descargas del INE (el mismo del archivo de personas) |
| `diccionario_variables_censo2024.xlsx` | Ya estaba | Idéntico al de `~/Descargas` |
| `documentos/sintesis_resultados_censo2024.pdf` | `https://censo2024.ine.gob.cl/wp-content/uploads/2025/12/` | Fuente de las cifras oficiales |
| `documentos/Presentacion_microdatos_CPV2024.pdf`, `documentos/N6_Nota_tecnica_Tratamiento_no_respuesta_al_item.pdf` | `…/bktdescargascenso2024/Datos_agregados/` | Estructura de la base y tratamiento de la no respuesta |

El sitio del censo se rediseñó y ya no muestra los botones de descarga de los microdatos. Las URL se obtuvieron listando el repositorio público del INE. **No se encontró el "manual de uso de la base de microdatos"** que menciona el comunicado. Si aparece, agregarlo a `documentos/` y citarlo en el YAML.

### Qué quedó en la base (esquema `censo`, 4,7 GB)

- `viviendas` (7.664.466 filas), `hogares` (6.622.597) y `personas` (18.480.432), con los nombres de columna del INE, llaves primarias, llaves foráneas personas → hogares → viviendas, índices por región y comuna, y comentarios de tabla y columna sacados del diccionario.
- `regiones` (16), `provincias` (56), `comunas` (346) y `territorios_especificos` (378 códigos de países y comunas para nacimiento, residencia, nacionalidad y trabajo).
- `variables` (106) y `catalogo` (544 códigos → etiqueta, con el conteo oficial de cada uno).
- `lector_llm` puede hacer SELECT en todo el esquema y nada más (verificado).

### Decisiones y hallazgos

- **Códigos especiales:** en las 13 variables de cantidad (edad, escolaridad, hijos, personas por vivienda…) los `-99` y `-66` se cargaron como NULL: 554.871 filas de personas. En las categóricas se conservan como código con su etiqueta. Así un `AVG(edad)` no promedia -66.
- **"Hogares" no es contar filas.** `censo.hogares` trae un registro por vivienda colectiva y por persona en situación de calle. Los hogares oficiales (6.596.527) son `tipo_operativo = 2`. Lo mismo para viviendas: las oficiales (7.642.716) excluyen el operativo calle. Es exactamente el tipo de error de significado que la capa semántica debe evitar, y debería entrar en el set de evaluación de la Fase 2.
- **Edad:** viene truncada en 85 y anonimizada en 151.199 personas. La edad promedio da 38,0 contra el 38,1 oficial (calculado con la edad real), y la diferencia queda documentada en la métrica. Para tramos de edad conviene `edad_quinquenal`, que no tiene supresión.
- **Denominadores:** el INE calcula los porcentajes sobre "casos con información" (excluye -99). En internet el denominador son los hogares que respondieron *al menos una* de las tres preguntas: con "las tres" da 93,4 en vez de 93,2.
- El diccionario del INE trae caracteres invisibles (`​`, saltos de línea) en algunos códigos (`'​3'`, `'\nB'`). El lector los limpia.
- Postgres quedó con `shared_buffers=4GB`, `maintenance_work_mem=2GB` y `max_wal_size=8GB` (en `docker-compose.yml`). Una agregación sobre los 18,5 M de personas toma ~0,5–1 s.

### Validación (`uv run python -m ingest.censo.validar`)

| Comprobación | Resultado |
|---|---|
| Filas por tabla = diccionario | 3/3 |
| 18.480.432 personas y razón H-M 94,3 | OK |
| Conteo de cada código de cada variable = conteo oficial | 537/537 |
| Integridad región-provincia-comuna | 3/3 |
| Métricas del YAML contra la cifra publicada | 20/20 (+1 sin cifra oficial: jefatura femenina 49,9%) |

### Para la Fase 2

- Probar en el harness si el modelo acierta más con los códigos + `censo.catalogo` o con vistas ya etiquetadas (p. ej. `sexo = 'Mujer'`). Postgres elimina los LEFT JOIN no usados, así que una vista etiquetada no debería costar rendimiento.
- Convertir `semantica/censo.yml` a MDL de WrenAI. Las métricas están escritas como tabla + filtro + expresión para poder agruparlas por región, comuna, área o sexo.
- Incluir en las 30 preguntas las trampas encontradas: hogares con y sin `tipo_operativo`, edad anonimizada y denominadores "con información".

## Fase 2 · Text-to-SQL con capa semántica + evaluación (11-dic-2026)

**Estado:** cerrada. Criterio de listo cumplido: tabla comparativa en `docs/EVAL_TEXT2SQL.md` y decisión de modelo (DECISIONES §10).

### Qué se hizo

- **WrenAI** (`wrenai` 0.18.1, Apache-2.0) quedó instalado en el entorno del proyecto.
  - Ya no es la app con Docker ni trae LLM: es un motor de capa semántica más CLI y MCP (DECISIONES §9).
  - Auditoría del paquete: no tiene telemetría. Solo `wren cloud` y el despliegue de "genbi" llaman a servicios externos, y no se usan.
- **`semantica/generar_wren.py`** genera el proyecto MDL (`semantica/wren/`) desde la base y `semantica/censo.yml`:
  - 6 modelos y 9 relaciones;
  - columnas `*_etiqueta` con el texto de cada código;
  - nombres de región, provincia y comuna;
  - 2 vistas para las trampas de conteo;
  - reglas y 21 métricas en `knowledge/`.
- **`eval/preguntas_censo.yml`:** 30 preguntas con su SQL verificado. Las 8 que tienen cifra publicada cuadran con el INE.
- **`eval/contextos.py`** arma los contextos A (esquema), B (capa semántica) y C (WrenAI).
- **`eval/text2sql.py`** es el harness. Mide:
  - acierto por ejecución con el rol de solo lectura;
  - primer token en frío y con caché;
  - tiempo total y errores.

  También permite activar el razonamiento y el voto entre varias respuestas.

### Resultados (detalle en `docs/EVAL_TEXT2SQL.md`)

| | A esquema | B semántica | C WrenAI |
|---|---|---|---|
| 9B | 23% | 83% | 70% |
| 35B-A3B | 33% | 90% | 87% |

La fila A es de la ronda 1. B y C son de la ronda 2, con los códigos de región en el contexto.

- La capa semántica es lo que más pesa. WrenAI no supera a la capa en el prompt con SQL directo.
- El razonamiento y el voto no mejoran el acierto y multiplican el tiempo.
- Caché de prefijo: el primer token baja de 11 s a 0,7 s (9B) y de 37 s a 1,7 s (35B).

### Decisiones y hallazgos

- **Recomendación:**
  - contexto B, con WrenAI fuera del camino crítico;
  - Qwen 3.6 35B-A3B si el equipo tiene 32 GB de RAM;
  - 9B como alternativa para 16 GB.

  Se confirmó: queda registrada en DECISIONES §10. `LLM_MODEL` por defecto pasa a `qwen3.6:35b`.
- Los errores que quedan son de significado y apuntan a la capa semántica, no al modelo:
  - atributos territoriales en la tabla equivocada;
  - variables de la vivienda que el modelo busca en el hogar;
  - "cuánta gente" respondido como porcentaje.
- El contexto se ajustó con las mismas 30 preguntas. Hace falta un set nuevo antes de prometer cifras.

### Para la Fase 3 / 4

- Precargar el modelo y el contexto al arrancar el servicio. La primera pregunta en frío tarda 37 s con el 35B.
- La respuesta al usuario debe decir qué interpretación usó cuando la pregunta es ambigua ("Santiago": comuna o región).
- SQRL-9B sigue pospuesto.

## Fase 3 · RAG sobre documentos (11-dic-2026)

**Estado:** cerrada. Criterio de listo cumplido:
- 0 datos personales visibles en lo indexado;
- 20/20 respuestas con cita de la fuente correcta.

Detalle en `docs/EVAL_RAG.md`.

### Qué se hizo

- **Dependencias.** `gliner`, `gliner2`, `sentence-transformers`, `pypdfium2`, `faker` y `protobuf`. PyTorch se instaló **solo CPU** desde el índice oficial, sin bajar CUDA; el `.venv` pesa 1,7 GB.
  - Auditoría: no hay telemetría. `gliner2` trae un cliente de la nube de Fastino que solo se activa con una API key, y no se usa.
- **Modelos.** Están en `HF_HOME`, en el disco exFAT (6,1 GB). La caché de Hugging Face funciona en exFAT en su modo sin enlaces simbólicos.
  - `.env` fija `HF_HUB_OFFLINE=1`: en tiempo de ejecución nada sale a internet.
- **Documentos.** Se descargaron 5 PDF más del INE (N4, N5, Manual de cartografía y conmutación). Hay dos versiones del documento de conmutación y se indexa solo la nueva.
- **`rag/pii.py`.** Reglas (RUT con dígito verificador, teléfonos, correos, complemento de dirección) + GLiNER. Incluye la lista de territorios y de palabras genéricas para no enmascarar de más en los documentos públicos.
- **`eval/pii/`.** 50 reclamos ficticios: plantillas del LLM local rellenadas con Faker, con 177 datos etiquetados. Más la comparación de detectores.
- **`rag/esquema.py`.** Esquema `rag` con seguridad por fila y el rol `rag_lector`; `lector_llm` queda sin acceso.
- **`rag/ingesta.py`.** Extrae, fragmenta, enmascara, calcula embeddings y guarda en pgvector: 163 documentos, 837 fragmentos.
- **`rag/buscar.py`.** Búsqueda híbrida (vectores + texto completo en español, fusión RRF), reranker y respuesta del 35B con citas [n].
- **`rag/enrutar.py`.** Decide si una pregunta va a SQL o a documentos.
- **`eval/rag.py`.** Evalúa fugas, permisos, 20 preguntas de metodología y enrutamiento.

### Resultados

| Prueba | Resultado |
|---|---|
| Detector elegido: reglas + urchade (umbral 0,5) | 177/177 datos tapados (GLiNER2 176, NVIDIA ~160) |
| Fugas en lo indexado | 0/177; las reglas no encuentran ningún RUT, teléfono ni correo sin tapar |
| Permisos | 4/4: sin el grupo no aparece ningún reclamo; con el grupo las respuestas no revelan datos |
| Metodología | 20/20 recupera y cita la fuente correcta. Los términos clave salen 18/20 en la revisión automática y las 2 restantes son correctas al leerlas |
| Enrutamiento SQL/documentos | 28/28 |
| Tiempo por pregunta | ~15 s: reranker en CPU 7 s + LLM 8 s |

### Decisiones y hallazgos

- **DECISIONES §11:** detector reglas + urchade; un rol aparte para el RAG, porque si el LLM escribiera SQL con ese rol podría darse permisos; modelos en CPU y sin red.
- **El primer intento enmascaró 1.010 "datos" en PDF públicos:** años como teléfono, cifras como RUT, "Bernardo O'Higgins" como persona. Tras los ajustes quedan 373, sobre todo los nombres de autores, y el recall en los reclamos no bajó.
- **Al generar las plantillas, el LLM a veces escribió datos inventados en vez del marcador:** un RUT y tres direcciones. El generador ahora las descarta. Es un aviso para cualquier dato sintético: hay que verificar que no traiga datos sin etiquetar.
- **Riesgo aceptado:** las direcciones en minúsculas son el punto débil (se escapan 6 de 31).

### Para la Fase 4 / 5

- **Bajar el tiempo del reranker:** menos candidatos, ONNX int8 o GPU.
- **Probar con un set de reclamos escrito por personas, no por el LLM.**
- **Preguntas más difíciles:** que no tengan respuesta en el corpus, que pidan sintetizar entre documentos, o que mezclen cifra y definición. Estas últimas deberían ir a ambos caminos.
- **Open WebUI:** debe fijar `app.grupos` según el usuario autenticado y llamar al enrutador.

## Fase 4 · Interfaz única (11-dic-2026)

**Estado:** cerrada. Criterio de listo cumplido: las 50 preguntas de evaluación se hacen desde un solo chat de Open WebUI. Resultados:
- 28/30 cifras correctas, cada una con su SQL a la vista;
- 20/20 respuestas de documentos con la fuente correcta citada;
- permisos 4/4.

Detalle en `docs/EVAL_CHAT.md`.

### Qué se hizo

- **`asistente/`.** Servicio FastAPI con una API compatible con OpenAI (`/v1/models`, `/v1/chat/completions` con y sin streaming).
  - Verifica la clave del asistente y el JWT firmado por Open WebUI.
  - Si hay historial, reescribe la pregunta de seguimiento para que se entienda sola.
  - Enruta a uno de dos caminos:
    - **SQL:** contexto B, rol `lector_llm`, un reintento si Postgres da error, explicación breve, el SQL y la tabla de resultados.
    - **Documentos:** RAG con los grupos del usuario y la lista de fuentes.
  - Registra quién preguntó, el camino y el SQL, pero no la respuesta.
  - Al arrancar precarga el LLM, el contexto y el reranker.
- **Imagen `ia-local-pymes/asistente:fase4`** (2,1 GB): Python 3.12 slim + PyTorch CPU. Corre con un usuario sin privilegios y monta los modelos de Hugging Face en solo lectura, sin red.
  - Las dependencias de ingesta (GLiNER, Faker, WrenAI, pypdfium2) pasaron a un grupo `ingesta` de uv y no entran en la imagen.
- **Open WebUI v0.14.0-slim** (969 MB), fijado por digest y en `127.0.0.1:3000`.
  - Sin red ni telemetría.
  - Sin Ollama directo, subida de archivos, búsqueda web, ejecución de código, memorias ni tareas automáticas.
  - Registro cerrado.
- **`services/open-webui/configurar.py`** (idempotente). Agrega el encabezado de grupos a la conexión y crea los grupos `usuarios` y `atencion_clientes`, los usuarios de prueba `analista` y `visita` (claves aleatorias en `.env`) y el modelo con acceso para los dos grupos.
- **Reordenamiento:**
  - `eval/contextos.py` → `semantica/contexto.py`, que acepta la conexión de solo lectura;
  - los embeddings pasan a `rag/embeddings.py`, para que la búsqueda no importe GLiNER.
- **`eval/chat.py`.** Las 50 preguntas, los permisos y el acceso directo, hechos a través de Open WebUI.

### Decisiones y hallazgos

- **DECISIONES §12.** El servicio propio reemplaza a "WrenAI por MCP + RAG como herramienta". El código decide el camino y el rol de base de datos; el LLM no elige herramientas ni toca los permisos.
- **Open WebUI no trae los grupos en el JWT de identidad.** Se mandan en un encabezado aparte (`{{USER_GROUPS}}`), sin firma. Es aceptable porque el asistente solo es accesible desde la red interna con su clave. Si se expone, hay que firmarlos.
- **Sin registro en Open WebUI, un modelo de una conexión solo lo ve el administrador.** Por eso `configurar.py` lo registra con acceso por grupo.
- **La configuración de Open WebUI queda en su volumen después del primer arranque.** Cambiar el compose ya no basta; hay que usar `configurar.py` o el panel.
- **Open WebUI exige `<details>` y `<summary>` en líneas separadas** para mostrar el bloque plegable.
- **La telemetría se revisó en el código fuente de v0.14.** La imagen ya trae `SCARF_NO_ANALYTICS`, `DO_NOT_TRACK` y `ANONYMIZED_TELEMETRY=false`. `OFFLINE_MODE` corta la revisión de versiones y las descargas de modelos. FastAPI trae `opentelemetry-api` como dependencia, pero sin SDK ni exportador no envía nada.

### Para la Fase 5

- **Concurrencia.** El asistente atiende una pregunta a la vez. Falta medir la espera con 2 o 3 personas simultáneas.
- **Tiempos.** 11 s en cifras y 25 s en documentos. El reranker en CPU sigue siendo el primer candidato a optimizar.
- **Preguntas mixtas** (cifra + definición), para que vayan a los dos caminos.
- **Un set de preguntas de seguimiento**, para medirlas además de la revisión a mano.
- **Retención del registro del asistente** (Ley 21.719) y respaldo del volumen de Open WebUI.

## Fase 5 · Endurecimiento (11 y 12-dic-2026)

**Listo:** se cumplen los cuatro criterios del plan.
- El rol de solo lectura quedó revisado y con límites.
- Los registros tienen plazo y hay respaldo diario con una restauración probada.
- El chat se abre por VPN desde otro dispositivo (probado desde otro dispositivo).
- La telemetría está verificada en cada componente.

### Qué se hizo

- **`services/postgres/init/02-endurecer.sh`** (idempotente). Límites para `lector_llm` y `rag_lector`, sin `pg_sleep`, y rol y base `openwebui`.
  - Comprobado: escribir da "permission denied", `pg_sleep` está denegado y un producto cruzado se corta a los 30 s.
- **Red cerrada en `docker-compose.yml`.**
  - Red `interna` sin salida, con las puertas `puerta-web`, `puerta-db` y `ollama-gw`. Registros de Docker rotando a los 10 MB.
  - Probado desde cada contenedor: no se llega a internet (1.1.1.1, GitHub), al router ni al SSH del equipo, ni a DNS externo.
- **Open WebUI pasó a PostgreSQL**: 59 tablas. Se borró el `webui.db` antiguo con 4 chats de prueba, con aprobación del responsable. También se apagaron el acceso del administrador a chats ajenos y la exportación.
- **Registro de uso del asistente.** Un archivo por día en el volumen `registros`, en UTC, sin la pregunta ni la respuesta.
- **Servicio `mantencion`** (`services/mantencion/`). Todos los días a las 03:00 aplica los plazos (90 días) y después respalda: `openwebui`, el esquema `rag` y los roles, con un manifiesto de conteos. Guarda 14 días.
  - Prueba de plazos: un chat envejecido a 100 días se borró con sus mensajes y el otro quedó.
  - `probar_restauracion.sh` restauró en bases temporales y los conteos calzan.
- **Ollama sin nube** (`OLLAMA_NO_CLOUD=1`, archivo `sin-nube.conf` en la configuración del servicio).
- **Tailscale 1.106** sin envío de registros y `tailscale serve` hacia el puerto 3000.
  - Comprobado: escucha solo en la IP 100.x, no en la red local; el certificado es de Let's Encrypt; la conexión en vivo acepta el origen `ts.net` (101) y rechaza otros (403).
- **`eval/concurrencia.py`**: 1, 2 y 3 personas a la vez.
- **`docs/OPERACION.md`**: guía de red, roles, plazos, respaldos, VPN, telemetría y concurrencia.

### Resultados

**Evaluación completa sobre la versión endurecida** (`eval/resultados/chat-20261211-235400`):

| Prueba | Resultado |
|---|---|
| Cifras | 27/30 (90%) |
| Documentos | 20/20 con la fuente correcta |
| Permisos | 4/4 |
| Acceso directo al asistente | Bloqueado |

- **Fallas en cifras.** u04 y c04 fallan como en la Fase 2. t07 ("comunas con menos de 6.000 habitantes") falló esta vez por la variación propia del modelo: interpretó mal la bandera `comuna_bajo_umbral`.
- **Tiempos más altos** (22 s y 50 s en promedio), porque el equipo estaba sin memoria libre por otros programas.

**Concurrencia recién reiniciado el equipo** (26 GB libres, Postgres en 1 GB de `shared_buffers`, modelos cargados, sin recargas ni otros usos de Ollama):

| Personas a la vez | Cifras | Cifras + documentos |
|---|---|---|
| 1 | 3 s | 7 s |
| 2 | 8 y 14 s | 4 y 17 s |
| 3 | 3, 11 y 18 s | 5, 13 y 26 s |

- La corrida anterior al reinicio, con 18 GB libres, dio casi lo mismo. La única diferencia fue una ronda de 32 y 38 s, en la que se cargó bge-m3.
- Con la memoria tomada por otro programa que usaba Ollama, las esperas habían llegado a 132 y 174 s.

### Decisiones y hallazgos

- **DECISIONES §13.**
- **Ollama rechaza (403) nombres de host que no considera locales.** Por eso la pasarela se llama `ollama.internal`.
- **El orden de la mantención importa.** Primero se aplican los plazos y después se respalda; si no, el respaldo guarda lo que se acaba de vencer.
- **Ollama compartido con otro programa** (un alias `qwen3.6-35b-64k` con otro contexto) obliga a recargar el modelo en cada cambio. Eso explicó esperas de 132 y 174 s en la primera medición. En el equipo del cliente, Ollama debe atender solo al asistente.
- **Ollama descarga los modelos tras 30 minutos sin uso.** La primera pregunta siguiente suma ~20 s. Para un cliente conviene `OLLAMA_KEEP_ALIVE=-1`.
- **Open WebUI limita los inicios de sesión** (15 cada 3 min). La prueba de concurrencia reutiliza una sesión.

### Pendiente

- **Respaldos en el equipo de desarrollo.** Quedan en el disco exFAT, legibles por el grupo `ollama`, y `roles.sql` trae las claves cifradas. En un cliente deben ir a un disco externo o NAS cifrado.
- **El encabezado de grupos sigue sin firma** (DECISIONES §12). Mientras el asistente no tenga puerto publicado, es aceptable.
- **Queda un chat de prueba** ("prueba retención 1") en la base `openwebui`.

## Exploración · ¿Un VPS solo con CPU? (11-dic-2026)

Pregunta: ¿se puede ofrecer el sistema en un VPS sin GPU, para que el cliente pague una cuota mensual y no compre equipo? Medido con `uv run scripts/bench_ollama.py --cpu --hilos N` (nuevas opciones `--cpu` y `--hilos`), el mismo prompt de ~4.500 tokens.

**Qwen3.6 35B-A3B no cupo.** En CPU, llama.cpp reempaqueta los pesos en RAM (5,4 GB + 15,3 GB ≈ 21 GB, más la caché de contexto). Con Postgres, el asistente y el escritorio abiertos quedaban ~13 GB libres: el kernel mató a Ollama por falta de memoria y systemd lo reinició.

**Qwen 3.5 9B solo en CPU** (Ryzen 9 3900X, DDR4):

| Hilos | 1er token, prefijo nuevo | 1er token, prefijo en caché | Prompt | Generación |
|---|---|---|---|---|
| 4 | 199 s | 50 s | 23 tok/s | 5,7 tok/s |
| 8 | 101 s | 26 s | 45 tok/s | 6,4 tok/s |
| 12 | 74 s | 19 s | 61 tok/s | 6,2 tok/s |
| GPU (Fase 0) | 4,0 s | 0,6 s | 1.159 tok/s | 36 tok/s |

Lecturas:
- **La generación no mejora con más hilos** (~6 tok/s): la limita el ancho de banda de la memoria. En un VPS depende de cuánto ancho de banda le toque, no de los vCPU.
- **La caché de prefijo rinde menos en CPU:** igual se reprocesan ~1.100 tokens (Qwen 3.5/3.6 son híbridos con capas SSM y la caché se retoma desde un punto de control anterior). En GPU no se notaba; en CPU cuesta 20–50 s.
- **Estimación para el 35B-A3B en CPU (sin medir):** activa ~3B parámetros por token contra 9B del denso, así que debería procesar el prompt y generar unas 2–3 veces más rápido. Eso da unos 10–25 s por pregunta de cifras con caché y 8 hilos, y bastante más en el RAG, cuyo prompt cambia con cada pregunta (fragmentos) y nunca queda en caché.
- **RAM del VPS:** el 35B pide ~22 GB más el resto del sistema (~6–8 GB). 32 GB es el mínimo justo; 48 GB es lo razonable.

Conclusión: un VPS solo con CPU sirve como opción lenta y 100% privada para preguntas de cifras, pero no para el RAG. La GPU (propia o arrendada) sigue siendo la que hace usable el sistema.

## Fase 6 · Empaquetado para un cliente (12-dic-2026)

Caso: **Frutícola Las Vertientes**, una exportadora ficticia del Maule (cereza, arándano, manzana y kiwi; 3 temporadas; ~650 trabajadores por temporada). Todos los datos y documentos son inventados (`dominios/fruticola/generar_datos.py` y `generar_documentos.py`).

**Listo:** se cumplen los cuatro criterios del plan.
- El sistema se adaptó a una empresa nueva sin tocar el núcleo: es una carpeta `dominios/fruticola/`.
- El instalador lleva una VM limpia a funcionando.
- Están la guía de hardware por número de usuarios y el checklist de la Ley 21.719.

### Qué se hizo

- **Varias empresas en un mismo asistente** (`dominios/config.py`, DECISIONES §14). Cada empresa es un modelo en Open WebUI. El censo pasó a ser un dominio más, con su prompt idéntico (verificado).
- **Permisos por área.** Gerencia, comercial, campo, calidad y administración.
  - Cada grupo de Open WebUI ve solo sus tablas, por seguridad por fila en PostgreSQL. RUT y nombres de trabajadores quedan fuera del alcance del modelo.
  - Ve también solo sus documentos.
- **Capa semántica de la frutícola** (`dominios/fruticola/semantica.yml`): convenciones (temporada julio–junio, monedas, cajas por especie), conceptos y ~22 métricas aprobadas. El prompt se arma solo con las tablas del área y sus valores (`semantica/generico.py`).
- **Carga desde planillas** del ERP: `ingest/planillas.py` con `carga.yml`, que valida antes de cargar. 18 tablas, ~176.000 filas.
- **133 documentos ficticios** generados con el LLM local: 60 reclamos de importadores, 30 informes de calidad, 3 manuales, 20 contratos y 20 correos y actas. Llevan 435 datos personales marcados para auditar el enmascarado. El generador se retoma donde quedó y convierte en marcadores los datos que el modelo inventa.
- **Evaluación por empresa** (`eval/dominio.py`): números por área, permisos, documentos, fugas de datos personales y enrutamiento.
- **`instalar.sh`** y **`scripts/probar_instalador_vm.sh`** (Debian 13 en qemu, 16 GB, sin GPU).
- **`docs/LEY_21719.md`**: checklist para revisar con un abogado.
  - Roles de responsable y encargado.
  - Qué cubre el sistema y qué le toca a la empresa.
  - Contrato de encargo y preguntas abiertas.
  - Artículos citados desde la BCN.
- **`docs/HARDWARE.md`**: sección por número de usuarios.

### Resultados

**Números** (`eval/resultados/fruticola-20261212-154330`): **47/48 (98 %)**.
- En la primera corrida fueron 43/48 (90 %). Cuatro de las fallas eran de la referencia o de la capa semántica, no del modelo:
  - un ejemplo de métrica agrupaba por variedad;
  - el modelo contestaba con el código del predio o del cliente;
  - la etiqueta «Propia/Contratista».
- Fallas del modelo:
  - p02 falló en la primera corrida, porque filtró una temporada que no se pedía, y pasó en la segunda, ya con el prompt corregido.
  - c07 falló en la segunda: ante «precio promedio por caja», el modelo promedió los precios en vez de dividir el total por las cajas. Pasó por alto la métrica `precio_promedio_caja_usd`, que ya lo define.
- Permisos: 4/4. Una pregunta fuera del área se responde «tu área no tiene acceso», sin ejecutar SQL.
- Tiempo: la mitad de las preguntas tarda 6–8 s.

**Documentos** (`eval/resultados/fruticola-20261212-160347`):
- 0 de 435 datos personales en el índice;
- permisos 5/5;
- 15/15 preguntas recuperan y citan la fuente correcta, con 15/15 términos clave;
- 0 datos personales en las respuestas;
- enrutamiento 20/20;
- 8–10 s por respuesta.

**Instalador en una VM limpia** (Debian 13 genericcloud, 16 GB, 8 hilos, sin GPU, qwen3.5:9b):
- Revisión del equipo, Docker, Ollama, modelos copiados «desde un disco», `.env` con claves aleatorias, servicios, datos de demostración (176.000 filas y 133 documentos indexados) y usuarios de Open WebUI.
- Repetido 4 veces: cada vez salta lo que ya está.
- Por el chat de la VM:
  - campo pregunta los kilos de cereza 2025-26 y recibe 785.735,1, igual que en el equipo de desarrollo (6 min sin GPU);
  - campo pregunta el retorno FOB y recibe «tu área no tiene acceso»;
  - calidad pregunta por el hidroenfriado y recibe la respuesta del manual de packing, con la cita;
  - campo pregunta por reclamos y no los ve.

**Censo, regresión** (`eval.chat`, las 50 preguntas desde el chat, `eval/resultados/chat-20261212-164739`): no empeoró nada con el cambio a varias empresas.
- Cifras 28/30, antes 27/30.
- Documentos 20/20 con la fuente correcta.
- Permisos 4/4.
- Acceso directo al asistente bloqueado.
- Tiempos medios: 12 s en cifras y 17 s en documentos, con el equipo libre.

### Decisiones y hallazgos

- **La VM encontró tres fallas** que no aparecían en el equipo de desarrollo, porque ahí el entorno estaba configurado a mano:
  - Ollama 0.40.22 rechaza (400) un prompt más largo que su contexto, en vez de recortarlo. El instalador fija `OLLAMA_CONTEXT_LENGTH`: 16k con el 9B y 32k con el 35B.
  - El `umask 077` de `.env` dejaba privadas las carpetas de modelos, y el asistente (usuario 10001) no podía leerlas.
  - `rag/esquema.py` daba por hecho un esquema `censo`.
  - De paso: «compat**ati**ble» se leía como GPU ATI.
- **Direcciones sin enmascarar en una firma** sin nombre al lado. Se corrigió con una regla «Calle 1234, Comuna», unida al tramo de GLiNER (DECISIONES §14).
- **No hay que correr dos trabajos del LLM a la vez.** La generación de documentos y la evaluación juntas pasaron de ~40 s a varios minutos por pregunta: se pierde la caché de prefijo y se llena la swap.
- **El kernel «cloud» de Debian no trae 9p** (carpetas compartidas de qemu). La prueba copia el repo y los modelos por ssh (~11 GB en 1 min), como si vinieran en un disco USB.

### Pendiente

- **c07 y p02: el modelo a veces ignora una métrica aprobada o agrega filtros.** No se ajustó la capa semántica a la prueba. Si se repite con datos reales, una opción es validar el SQL contra las métricas antes de ejecutarlo.
- **La guía de hardware por usuarios es una estimación** (fila M/M/1). Con la frutícola solo se midió una persona a la vez.
- **Faltan pruebas en Ubuntu 24.04 y con GPU NVIDIA.** El instalador las contempla, pero solo se probó Debian 13 sin GPU en la VM y con AMD en el equipo de desarrollo.
- **Ley 21.719:** el checklist necesita la revisión de un abogado antes de usarlo con un cliente.

## Mejora · Descarga en Excel (12-dic-2026)

Pedido: poder sacar los datos de una respuesta (por ejemplo, «ventas de tal día de clientes de tal mercado») a un Excel para descargar. Antes el chat mostraba 20 filas y la consulta leía como máximo 200.

### Qué se hizo

- `asistente/exportar.py`: enlaces de descarga, validación de la sesión con Open WebUI y armado del Excel (hoja «Datos» y hoja «Consulta»).
- `puerta-web` pasó de socat a nginx sin privilegios (`services/puerta-web/nginx.conf`): todo va a Open WebUI salvo `/descargas/`.
- Nuevo volumen `exportaciones` (solo la consulta pendiente, 24 horas) y variables `EXPORT_HORAS` y `EXPORT_MAX_FILAS`.
- Cada descarga y cada intento con otra sesión quedan en el registro de uso.
- Decisión y alternativas descartadas en DECISIONES §15.

### Prueba

Con el usuario comercial de la frutícola, por la puerta web, como un navegador: «Lista las ventas de diciembre de 2024 con fecha, cliente, mercado, especie, kilos y monto en USD».
- Respuesta en 25 s, con el enlace. El Excel trajo las 511 filas, en 0,1 s.
- El usuario de campo con su propia sesión: 403 (y queda anotado). Sin sesión o con una cookie falsa: 401. Un enlace inexistente: 404.
- El chat sigue funcionando por nginx (página, WebSocket) y `/v1/` no llega al asistente.
- Planilla de prueba: textos que empiezan con «=» quedan como texto; fechas en formato día-mes-año; 100.000 filas en ~6 s.

### Pendiente

- **Falta probar el clic en la pantalla del chat** (que Open WebUI muestre el enlace relativo y el navegador baje el archivo). Se probó por la API y con la cookie, no haciendo clic.
- No se corrió `eval.chat` completo (~15 min) después del cambio de puerta.
- Definir «cliente frecuente» (y conceptos parecidos) en la capa semántica de cada empresa.

## Cambio de modelo · Qwen 4 35B-A3B y Ollama 0.40.26 (26 y 27-dic-2026)

Pregunta: Qwen 4 35B-A3B ya corría en el equipo con llama.cpp; ¿conviene usarlo en el sistema? Primero se recomendó esperar, porque Ollama 0.40.15 no lo cargaba. Se decidió cambiar igual y actualizar Ollama. Motivos y tabla en DECISIONES §16.

### Qué se hizo

- Evaluación previa con llama-server y un adaptador temporal (no quedó en el repo).
- Ollama 0.40.15 → 0.40.26 con el script oficial. No se actualiza con `apt`, porque no viene de un repositorio de Debian.
- **La actualización rompió el asistente:** con ROCm, los modelos devolvían «33333…». Se encontró la causa y se arregló con `HSA_OVERRIDE_GFX_VERSION=11.0.0`.
- Qwen 4 importado como `qwen4:35b-local`; `LLM_MODEL` cambiado en `.env` y asistente reconstruido.
- `asistente/sql.py`: mensaje claro cuando los datos del área no alcanzan.
- `instalar.sh`: tope de la caché de prompts, ajuste automático para la RX 7600 y contexto de 32k para cualquier modelo de 35B.

### Resultados

- Chat, de punta a punta: cifras 29/30 (7 s), documentos 20/20 con la fuente correcta (22 s), permisos 4/4 y acceso directo bloqueado. Corridas `chat-20261227-133253` y `chat-20261227-133702`.
- Censo: `20261227-125216-q4-rocm-gfx1100` y `rag-20261227-125516`.
- Frutícola: `fruticola-20261227-130252` y `fruticola-20261227-131107` (sin tope de caché); `fruticola-20261227-233542` (con el tope de 2 GB): números 45/48 (8 s), documentos 15/15 (15 s), permisos 4/4 y 5/5, 0 fugas, enrutamiento 20/20.
- Espera con el tope de 2 GB (una ronda por caso; entre paréntesis, Qwen 3.6 en la Fase 5):

| Personas a la vez | Cifras | Cifras + documentos |
|---|---|---|
| 1 | 3 s (3) | 5 s (7) |
| 2 | 7 y 12 s (8 y 14) | 20 y 24 s (4 y 17) |
| 3 | 5, 10 y 15 s (3, 11 y 18) | 7, 21 y 26 s (5, 13 y 26) |

### Hallazgos

- **Caché de prompts:** llegó a 7,7 GB de RAM. Es una causa probable de la inestabilidad que se notaba con Qwen 3.6, aunque no se midió con ese modelo.
- **Actualizar Ollama puede romper el sistema.** Después de cada actualización hay que correr al menos `eval.text2sql` y el enrutamiento: el prompt largo del censo funcionaba y el corto del enrutador no.
- `eval.rag` marca 64 posibles direcciones sin tapar en los documentos del censo. Son falsos positivos («Censo 1992, Censo», «En 2024, Hualpén»); convendría afinar la regla. Los 177 datos personales de los reclamos dan 0 fugas.

### Pendiente

- Probar `instalar.sh` en la VM con los cambios, y la etiqueta oficial `qwen4:35b-a3b` antes de ofrecerla a clientes.
- Reforzar en la capa semántica la «no respuesta» (−99) del agua (u04).

## Revisión · Clonar e instalar desde cero (28-dic-2026)

Pregunta: si alguien clona el repo público, ¿llega a usar el chat? Se probó con `scripts/probar_instalador_vm.sh clonar`: máquina limpia, `git clone`, `./instalar.sh --dominio fruticola --demo` y todo descargado de internet.

### Qué se corrigió

- **Ubuntu 24.04:** el instalador pedía `docker-compose`, que ahí es la versión 1, sin el comando `docker compose`. Ahora usa `docker-compose-v2` si existe.
- **Descarga:** bajaba 3,4 GB de pesos de mdeberta que GLiNER no usa. Ahora baja solo su configuración y tokenizador (4 MB).
- **Límites de `rag_lector`:** ese rol se crea al indexar, después del endurecimiento de la base, y quedaba sin el tope de conexiones. El instalador repite el endurecimiento al final.
- **Avisos antes de descargar:** puertos ocupados (`WEBUI_PORT`, `POSTGRES_PORT`), falta de systemd, uso como root y espacio en disco según el modelo (50 o 35 GB).
- **Chat:** el título y el modelo elegido al entrar corresponden a la empresa instalada (`WEBUI_NOMBRE`, `WEBUI_MODELO`); antes eran siempre los del censo.
- **`smoke_test.py`:** el paso 3 fallaba desde que se cerró la red (Fase 5), porque usaba `host.docker.internal`. Ahora usa `ollama.internal`.
- **`rag.ingesta`:** si falta un PDF del censo, avisa y sigue.
- Al terminar, el instalador muestra los usuarios de prueba y cómo ver sus claves.

### Resultados

Dos VM sin GPU, con 15 GB de RAM, 8 hilos y qwen3.5:9b (Ollama 0.40.26):

| | Ubuntu 24.04 | Debian 13 |
|---|---|---|
| Clonar e instalar, con descarga (~100 MB/s) | 10 min | 9 min |
| Disco usado al final, con el sistema | 23 GB | 20 GB |
| Campo: kilos de cereza 2025-26 | 785.735,1 (338 s) | 785.735,1 (349 s) |
| Campo: retorno FOB | sin acceso (50 s) | sin acceso (59 s) |
| Calidad: enfriado de la cereza | correcto, cita el manual (55 s) | correcto, cita el manual (55 s) |
| Prueba rápida | 5/5 | 5/5 |

En Ubuntu se corrió el instalador por segunda vez: terminó bien y saltó lo que ya estaba.

### Pendiente

- Probar el instalador con GPU (AMD y NVIDIA) y con el modelo grande. El ajuste para la RX 7600 está en el instalador, pero solo se ha usado en el equipo de desarrollo.
- WSL2 no se ha probado.
- No se encontró un enlace directo vigente al diccionario de variables del INE, que hace falta para cargar el censo.

## Demo con Docker para cualquier sistema (28-dic-2026)

Pedido: que alguien pueda probar el proyecto sin tener Debian o Ubuntu. Quedó en `demo/`: `docker compose -f demo/compose.yml up -d` levanta la frutícola ficticia con el modelo chico.

### Cómo se armó

- **Reutiliza `docker-compose.yml`** con los cambios de `demo/ajustes.yml`. Tiene otro nombre de proyecto (`don-dato-demo`), así que no toca los volúmenes de una instalación normal.
- **La preparación corre dentro de Docker** (`demo/preparar.py`): baja los modelos, crea y carga los datos, indexa y crea los usuarios. No hace falta Python ni uv en el equipo.
- **Ollama va en el equipo**, para usar su tarjeta de video. Con `--profile ollama` corre en Docker, sin GPU.
- **Claves públicas a propósito** (`demo/demo.env`): datos ficticios y chat solo en 127.0.0.1. No sirve para datos reales.
- **Modelo propio `don-dato`:** es `qwen3.5:9b` con contexto de 16.384 tokens. Un Ollama recién instalado usa 4.096 en equipos chicos y rechaza el prompt del asistente.
- **`.gitattributes`** fija los finales de línea de Linux: en Windows, Git los cambia y los scripts fallan dentro de los contenedores.

### Resultados (VM Ubuntu 24.04, 15 GB de RAM, sin GPU)

| | Ollama en el equipo | Ollama en Docker |
|---|---|---|
| Primera vez, con descarga (~100 MB/s) | unos 7 min, con las imágenes ya construidas | 6 min 38 s, con las imágenes ya construidas |
| Volver a levantarla | 8 s | — |
| Campo: kilos de cereza 2025-26 | 785.735,1 (310 s) | 785.735,1 (323 s) |
| Campo: retorno FOB | sin acceso (49 s) | sin acceso (49 s) |
| Calidad: enfriado de la cereza | correcto, cita el manual (55 s) | correcto, cita el manual (56 s) |

- **Memoria con Ollama en Docker:** 9,5 GB Ollama, 2,4 GB el asistente y 0,5 GB el resto.
- **Red:** el asistente no llega a internet ni al equipo, y solo se publica el puerto 3000 en 127.0.0.1.
- **ARM (Mac con chip M), emulado:** las dos imágenes propias se construyen y ejecutan; las demás existen para ARM. No se probó el sistema completo.

### Fallas que encontró la prueba

- Dos servicios construían la misma imagen a la vez y Docker se detenía. Ahora cada uno tiene su nombre.
- Si se partía sin Ollama y después se agregaba `--profile ollama`, como sugiere el propio aviso, la pasarela seguía buscando el del equipo. Ahora decide en cada conexión (`demo/pasarela.sh`).

### Pendiente

- **Probarla en un Windows y en un Mac reales**, antes de anunciarla como compatible.
- Publicar las imágenes ya construidas (por ejemplo, en GitHub) evitaría construirlas en cada equipo.

## Datos propios: `empresa.sh` (28-dic-2026)

**Qué se hizo.** Un camino para que una empresa use sus propias planillas sin escribir archivos técnicos. `empresa.sh` las
analiza, escribe una ficha en Excel para corregir y con ella genera la configuración. El porqué está en DECISIONES §17; la guía,
en [`DATOS_PROPIOS.md`](DATOS_PROPIOS.md).

**Partes del sistema que solo servían para la frutícola.** Con otra empresa habrían fallado:
- La indexación de documentos consultaba tablas de la frutícola para saber qué nombres no tapar. Ahora lo dice `dominio.yml`.
- Las instrucciones al modelo hablaban de «temporadas» y «especies» en cualquier empresa. También pasaron a `dominio.yml`.
- Sin documentos, el asistente igual los buscaba y el respaldo diario fallaba.
- «Hoy» se calculaba en hora UTC. Ahora usa la hora de Chile (`ZONA_HORARIA`).
- El instalador se cortaba al repetirlo si `WEBUI_ORIGENES` tenía dos direcciones, como pide la VPN.

**Pruebas.**

| Prueba | Resultado |
|---|---|
| `scripts/probar_empresa.py`: ferretería ficticia con planillas desordenadas | todo pasa |
| Lectura a ciegas de las planillas de la frutícola, contra su configuración hecha a mano | mismas 18 tablas; todos los cruces propuestos son correctos; 5 s |
| Planilla de 200.000 filas | 24 s |
| La frutícola y el censo reciben las mismas instrucciones que antes | idénticas: las evaluaciones siguen valiendo |
| Carga e indexación de la frutícola con el código nuevo | 133 documentos, 318 fragmentos |
| Instalación con datos propios en una VM Ubuntu 24.04 limpia (15 GB de RAM, sin GPU, Qwen 3.5 9B) | bien a la primera |
| Carga del mes siguiente (hoja nueva, persona nueva, cambio de área) | 17 s |
| Chat con las cuentas creadas: cifra, permiso denegado, otra área, cambio de clave | bien |
| 8 preguntas de la ficha con Qwen 4 35B (equipo de desarrollo) | 8/8 |
| Las mismas con Qwen 3.5 9B (VM) | 8/8 correctas |
| Respaldo sin documentos y prueba rápida (`smoke_test.py`) | bien |

En la VM, `probar` marcó 3 preguntas como «no coincide»: la carga del mes siguiente había sumado una venta de $1.000 y la
respuesta esperada era la antigua. Las respuestas estaban bien, y sirve de ejemplo de que la comparación es exacta.

**Lo que no se probó.** Planillas de una empresa real. Las de prueba salieron de la misma mano que el programa, así que
seguro hay casos que faltan. Son 8 preguntas simples: no reemplazan una evaluación.

**Pendiente.** Un cargador para PDF y Word de la empresa.

## Dos demos: Censo 2024 o frutícola (28-dic-2026)

**Pedido.** Que quien pruebe el proyecto elija entre datos reales y ficticios, por separado. El porqué del diseño está en
DECISIONES §18.

**Qué se hizo.**
- `demo/censo.yml` y `demo/fruticola.yml` reemplazan a `demo/compose.yml`. Las claves comunes están en `demo/comun.env`.
- `ingest/censo/descargar.py` baja del INE los microdatos, el diccionario y 10 documentos. El diccionario sí tiene enlace público
  (antes no lo habíamos encontrado) y es idéntico al que usamos.
- La carga lee los zip directamente: no hay que descomprimir 3,2 GB.
- `./instalar.sh --dominio censo` instala lo mismo en un equipo dedicado. Una instalación atiende un solo conjunto de datos: el
  instalador se niega a poner uno sobre otro.

**Pruebas de las demos** (equipo de desarrollo, Qwen 3.5 9B con la RX 7600):

| Prueba | Resultado |
|---|---|
| Carga del censo contra las cifras oficiales | 566/566 |
| Preguntas desde el chat del censo | 3 de cifras y 1 de documentos correctas, 5 a 23 s |
| Reclamos ficticios en la demo del censo | no aparecen |
| Preguntas desde el chat de la frutícola | cifra y documento correctos; permiso denegado donde corresponde |
| Cuenta de una demo en la otra | no entra |
| Preparar los datos | censo 8 min 20 s · frutícola 2 min 37 s |
| Volver a una demo ya preparada | 45 s, con sus datos intactos |
| Disco | base del censo 7,1 GB · modelos de apoyo 3,5 GB, compartidos |

**Prueba del instalador** (`./instalar.sh --dominio censo` en una VM Ubuntu 24.04 limpia, 15 GB de RAM, sin GPU, con los modelos
copiados desde un disco): 13 min 30 s, 566/566 comprobaciones, prueba rápida y respaldo bien. Temuco: 292.518 personas, en
337 s la primera pregunta. Hacinamiento: correcta y con sus fuentes, en 58 s. Se negó a instalar la frutícola encima.

**Fallas que encontró la prueba.**
- **La demo no encontraba Ollama aunque estuviera instalado.** El router de esta red responde «sin error» a nombres que no existen,
  y la pasarela entendía que había un Ollama en Docker. Ahora prueba la conexión (`demo/pasarela.sh`).
- **Una preparación cortada se daba por terminada** si alcanzó a indexar un documento. Ahora se anota en la base solo al final.

**Hallazgo para el cargador de PDF y Word.** GLiNER solo revisa las primeras 384 palabras de cada fragmento. Los reclamos y los
documentos de la frutícola no pasan de 249, así que sus resultados siguen valiendo, pero 16 fragmentos de los PDF del INE (tablas y
gráficos) sí. Con documentos de una empresa habría que cortar los fragmentos también por cantidad de palabras; si no, un nombre
al final de una tabla podría quedar visible. Las reglas (RUT, teléfono, correo) sí revisan todo.

**Límites.** Tres notas técnicas y otros dos PDF del piloto no tienen un enlace público que hayamos encontrado: la demo usa en su
lugar el manual de microdatos y los glosarios. No se repitieron las evaluaciones completas; el modelo y las instrucciones para
calcular cifras del censo son los mismos.

## Datos propios en Windows y Mac (28-dic-2026)

**Pedido.** Que una empresa pueda usar sus propios datos en Windows y Mac, no solo la demo. El porqué del diseño está en
DECISIONES §19.

**Qué se hizo.**
- `empresa.cmd` (Windows) y `empresa.sh` (Mac) corren los mismos comandos que en Linux, dentro de Docker. Se agregó `instalar`, que hace
  lo de `instalar.sh`: claves al azar, modelo, carga, permisos, chat y cuentas.
- `escritorio/` tiene la configuración de Docker y `empresa/escritorio.py`, los pasos. La parte de Ollama se comparte con la demo
  (`empresa/ollama.py`).
- Los mensajes muestran el comando y la ruta como se escriben en cada sistema.
- La mantención espera las 03:00 mirando el reloj cada 5 minutos. Antes, si el equipo se suspendía, el respaldo se atrasaba esas
  mismas horas.
- El README explica qué modelo usa cada instalación.

**Pruebas,** con la ferretería ficticia en el equipo de desarrollo (Linux, RX 7600, Qwen 3.5 9B), por el mismo camino de Docker:

| Prueba | Resultado |
|---|---|
| Planillas desordenadas, dentro del contenedor (`scripts/probar_empresa.py`) | todo pasa, sin red |
| Instalación completa, con el modelo y las imágenes base ya descargados | 59 s |
| Preguntas de la ficha | 8/8, entre 1 y 5 s cada una |
| Desde el chat, con cada cuenta | cifra correcta; sueldos rechazados para ventas |
| Descarga en Excel | la abre quien preguntó; otra cuenta 403, sin sesión 401 |
| Cargar un mes nuevo | 14 s; la cifra cambió en el monto agregado |
| Salida a internet desde el chat, el asistente y la herramienta | ninguna |
| Respaldo y restauración | bien |
| Repetir la instalación | conserva las claves |
| Rechazos: carpeta de OneDrive, otra empresa ya instalada, `.env` ajeno, poca RAM, ficha bloqueada, base creada con otra clave | mensaje claro en todos |
| `empresa.cmd` en Wine, con un Docker simulado | llama a los pasos en orden, conserva las tildes y se detiene si uno falla |
| `empresa.sh` con bash 3.2, el que trae Mac, y un Docker simulado | igual |

**Límites.** Falta lo principal: un Windows y un Mac de verdad. En Wine no se pudo probar la lectura de la RAM (PowerShell) ni el
cambio de página de códigos (`chcp`). Tampoco se midió cuánta memoria queda libre en un equipo de 16 GB, ni el corte de 48 GB para el
modelo grande.
