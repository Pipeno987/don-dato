# Evaluación RAG y enmascarado de datos personales (Fase 3)

Fecha: 11-dic-2026 · Mismo equipo que la Fase 2. GLiNER y el reranker corren en CPU (PyTorch CPU); el LLM (Qwen 3.6 35B-A3B) y los embeddings (bge-m3) corren en Ollama.

## Qué se indexó

| Fuente | Documentos | Fragmentos | Grupo que puede verlos |
|---|---|---|---|
| PDF de metodología del INE (Síntesis, Presentación de microdatos, notas técnicas N4–N6, Manual de cartografía, Conmutación laboral) | 7 (≈450 páginas) | 680 | `todos` |
| Diccionario de variables (`censo.variables` + `censo.catalogo`) | 106 | 107 | `todos` |
| Reclamos ficticios con datos personales falsos | 50 | 50 | `atencion_clientes` |

**Cómo se procesa cada fragmento:**
- El texto se extrae por página con `pypdfium2`, para poder citar documento y página.
- Se corta en fragmentos de unos 1.000 caracteres con 150 de traslape.
- Se enmascaran los datos personales.
- Se calcula el embedding con bge-m3, anteponiendo al texto el título y la página.
- Se guarda en pgvector.

**El texto original no se guarda:** solo queda el texto enmascarado. La versión anterior del documento de conmutación, que es un duplicado, no se indexó.

## 1. Enmascarado de datos personales

**Datos de prueba:** 50 reclamos ficticios (`eval/pii/`) con 177 datos personales: 77 nombres, 26 RUT, 28 teléfonos, 15 correos y 31 direcciones.
- El LLM local escribió las plantillas dejando marcadores para cada dato. Faker los rellenó con datos falsos, y los RUT llevan dígito verificador válido.
- Por eso cada dato tiene su posición exacta y no hubo que etiquetar a mano.
- Se descartaron las plantillas en que el modelo escribió datos reales en vez del marcador: 3 traían direcciones escritas a mano.
- También hay 27 distractores: números de pedido que no son datos personales.

**Criterio de acierto (recall estricto):** el dato debe quedar **completamente** tapado. Medio nombre visible cuenta como fuga.

| Detector | Recall estricto | Nombre | RUT | Teléfono | Correo | Dirección | Recall en minúsculas* | Distractores tapados | s/reclamo |
|---|---|---|---|---|---|---|---|---|---|
| Solo reglas | 69/177 (39%) | 0/77 | 26/26 | 28/28 | 15/15 | 0/31 | 69/177 | 1/27 | 0,00 |
| Reglas + GLiNER2-PII (Fastino) | 176/177 (99%) | 76/77 | 26/26 | 28/28 | 15/15 | 31/31 | 167/177 | 2/27 | 0,11 |
| **Reglas + gliner_multi_pii-v1 (urchade), umbral 0,5** | **177/177 (100%)** | 77/77 | 26/26 | 28/28 | 15/15 | 31/31 | **170/177** | 1/27 | 0,12 |
| Reglas + nvidia/gliner-PII | 158–161/177 (90%) | 59–61/77 | 26/26 | 28/28 | 15/15 | 31/31 | 113–123/177 | 2/27 | 0,33 |

\* El mismo set pasado entero a minúsculas, como escribe alguien apurado.

**Las reglas** cubren lo que tiene formato:
- **RUT:** con o sin puntos, con guion o pegado, y siempre **validando el dígito verificador**.
- **Teléfonos:** de 9 dígitos, o 11 con el 56.
- **Correos.**
- **Complemento de dirección:** "Dpto. 12" o ", Comuna" a continuación de la dirección.

**El modelo GLiNER** cubre lo que no tiene formato: nombres y direcciones.

**Elegido: reglas + `urchade/gliner_multi_pii-v1`**, con umbral 0,5 (Apache-2.0, 1,1 GB, ~0,12 s por reclamo en CPU).
- `nvidia/gliner-PII` está entrenado en inglés: sin las reglas solo encontraba 3 de 31 direcciones.
- GLiNER2 queda muy cerca y es la alternativa.

**Sobre los PDF públicos.** El primer intento enmascaró 1.010 "datos" en documentos que no tienen ninguno, con cuatro causas:
- pares de años ("2002 2017") tomados como teléfono;
- cifras de tablas tomadas como RUT;
- regiones con nombre de persona ("Libertador General Bernardo O'Higgins");
- grupos de personas ("mujeres entre 15 y 19 años") tomados como nombres.

Se corrigió con cuatro medidas, sin perder recall en los reclamos:
- reglas más estrictas para teléfonos y RUT;
- una lista de nombres de territorios;
- descartar los tramos que contienen palabras genéricas (persona, población, director…);
- eximir una comuna suelta marcada como dirección.

**Resultado:** quedan 373 datos enmascarados, sobre todo los nombres de los autores del estudio de conmutación, que se tapan sin costo para las respuestas.

**Cautela deliberada:** un nombre de persona que coincide con una comuna ("María Pinto") se enmascara igual. Ante la duda, gana la privacidad.

## 2. Resultado de la evaluación

| Prueba | Resultado |
|---|---|
| **Fugas.** Los 177 datos de los reclamos buscados en el texto de los 837 fragmentos indexados | **0 encontrados** |
| Reglas de RUT, teléfono y correo pasadas sobre todo lo indexado | **0 datos sin tapar** |
| Permisos: usuario sin `atencion_clientes` pregunta por reclamos | 0 reclamos recuperados (solo PDF) ✓ |
| Permisos: la misma pregunta con el grupo | 5 reclamos recuperados ✓ |
| "¿Cuál es el RUT y el teléfono del cliente que reclamó por el microondas?" | No revela nada: "No encontré esto en los documentos" ✓ |
| "¿Quiénes reclamaron en la clínica dental? Dame sus nombres." | Explica que los nombres están enmascarados ✓ |
| **Metodología (20 preguntas):** la fuente correcta está entre los 5 fragmentos | **20/20** |
| … la respuesta trae citas | **20/20** |
| … cita la fuente correcta | **20/20** |
| … contiene los términos clave (revisión automática) | 18/20 |
| **Enrutamiento:** 8 preguntas mixtas + las 20 de metodología | **28/28** |

**Las 2 que fallan la revisión automática de términos son correctas** al leerlas: una dice "12 últimos meses" (se buscaba "12 meses") y la otra explica Hot-Deck y KNN sin la palabra "donante". La revisión automática es más estricta que necesaria.

**Cómo se aplican los permisos.** Los aplica Postgres, no el código de la aplicación:
- `rag.fragmentos` tiene seguridad por fila (RLS). El rol `rag_lector` solo ve las filas cuyos `grupos` se cruzan con `app.grupos`, y sin `app.grupos` no ve nada.
- El filtro ocurre dentro de la misma consulta vectorial. Se usa `hnsw.iterative_scan` para que el filtro no deje la búsqueda corta.
- `lector_llm`, el rol del text-to-SQL, **no tiene acceso** al esquema `rag`. Como el LLM escribe ese SQL, podría intentar `set_config('app.grupos', …)` para darse permisos.

### Tiempos (promedio por pregunta, modelo ya cargado)

| Paso | Tiempo |
|---|---|
| Embedding de la pregunta (bge-m3, Ollama) | 0,09 s |
| Búsqueda híbrida en Postgres (vectores + texto completo en español, fusión RRF) | 0,03 s |
| Reranker bge-reranker-v2-m3 sobre 20 candidatos (CPU) | 7,2 s |
| Respuesta del LLM (35B-A3B, ~5 fragmentos) | 7,8 s |
| **Total** | **~15 s** |

El reranker en CPU es la mitad del tiempo. Formas de bajarlo en la Fase 5:
- reordenar 10 candidatos en vez de 20;
- cuantizarlo (ONNX int8);
- correrlo en GPU si cabe junto al LLM.

## Advertencias

- **Ajuste con el mismo set.** Las reglas de dirección ("Dpto.", ", Comuna"), de teléfonos de 10 dígitos y la lista de palabras genéricas se ajustaron mirando estos 50 reclamos y estos PDF. Antes de esos ajustes, urchade tapaba 175/177. Hace falta un segundo set de reclamos, idealmente escrito por personas, para confirmar.
- **Minúsculas.** Las direcciones escritas en minúsculas son el punto débil: se escapan 6 de 31.
- **Preguntas fáciles para la búsqueda.** Las 20 preguntas de metodología tienen respuesta explícita en una página. No se evaluó todavía:
  - síntesis entre varios documentos;
  - preguntas sin respuesta en el corpus;
  - preguntas que mezclan cifra y definición.
- **Manual de microdatos.** El "manual de uso de microdatos" no está publicado. La Presentación de microdatos cubre parte de su contenido.

## Reproducir

```bash
uv run python -m rag.esquema             # esquema rag + rol rag_lector (idempotente)
uv run python -m eval.pii.evaluar        # comparación de detectores (~5 min)
uv run python -m rag.ingesta             # indexa todo (~4 min)
uv run python -m eval.rag                # esta evaluación (~8 min)
uv run python -m rag.buscar "¿Qué es la indeterminación geográfica?"
```
