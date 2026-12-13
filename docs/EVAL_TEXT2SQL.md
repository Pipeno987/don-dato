# Evaluación text-to-SQL · Censo 2024 (Fase 2)

Fecha: 11-dic-2026 · Equipo: Ryzen 9 3900X, 32 GB RAM, RX 7600 8 GB (ROCm 7.2), Ollama 0.40.15.

## Qué se midió

- **30 preguntas** (`eval/preguntas_censo.yml`), cada una con su SQL correcto verificado contra la base. Las que tienen cifra publicada por el INE cuadran con ella (población, razón H-M, % inmigrantes, hogares, viviendas, % propietarios, personas de 65+ que viven solas, índice de envejecimiento).

  | Categoría | Preguntas | Qué incluye |
  |---|---|---|
  | simple | 6 | |
  | territorio | 7 | |
  | union | 6 | personas–hogares–viviendas |
  | trampa | 5 | hogares sin `tipo_operativo`, viviendas con el operativo calle, edad, denominadores |
  | calle | 6 | lenguaje coloquial; 3 son ambiguas y admiten más de una lectura |

- **Criterio de acierto:** las filas devueltas son las mismas que las del SQL correcto. Se aceptan columnas extra y los decimales se redondean a 1 cifra. El orden de las filas solo importa si la pregunta lo pide.
- **Ejecución:** el SQL generado corre siempre con el rol `lector_llm`, de solo lectura y con un límite de 60 s por consulta.
- **Tres contextos** (prompt de sistema; `semantica/contexto.py`, antes `eval/contextos.py`). Van siempre primero y en el mismo orden, para aprovechar la caché de prefijo.

  | Contexto | Contenido | Tokens |
  |---|---|---|
  | **A · esquema** | `CREATE TABLE` del esquema `censo` con los comentarios de columna del diccionario del INE | 4,8 k |
  | **B · semántica** | A + los códigos de cada variable categórica + convenciones, conceptos y métricas de `semantica/censo.yml` + códigos de región. El SQL va directo a Postgres | 12,4 k |
  | **C · WrenAI** | Modelos MDL generados por `semantica/generar_wren.py` + la misma capa semántica. El LLM escribe SQL sobre los modelos y Wren lo traduce a Postgres | 11,8 k |

  Los modelos MDL de C traen columnas `*_etiqueta` con el texto de cada código, `region_nombre` y `comuna_nombre` por relación, y las vistas `hogares_particulares` y `viviendas_censadas`.
- **Modelos:** `qwen3.5:9b` y `qwen3.6:35b` (35B-A3B, MoE), ambos Q4_K_M. Temperatura 0, sin razonamiento salvo que se indique.

## Resultados

### Ronda 1 · los tres contextos

| Modelo | A esquema | B semántica | C WrenAI |
|---|---|---|---|
| Qwen 3.5 9B | 7/30 (23%) | 20/30 (67%) | 18/30 (60%) |
| Qwen 3.6 35B-A3B | 10/30 (33%) | 25/30 (83%) | 25/30 (83%) |

### Ronda 2 · B y C con los códigos de región (más razonamiento y voto)

En la ronda 1, el error más común de B y C era adivinar el código de una región (La Araucanía = 13, Los Lagos = 12, Ñuble = 14). Se agregó al contexto la lista de las 16 regiones, que es información general del esquema y no la respuesta a una pregunta. Además, en c02 ahora también se acepta entregar los dos conteos en vez del índice.

| Modelo | Contexto | Razonamiento | Votos | Acierto | simple | territorio | unión | trampa | calle | Error SQL | 1er token frío | 1er token con caché | Tiempo medio |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 9B | B | no | 1 | **25/30 (83%)** | 6/6 | 6/7 | 5/6 | 3/5 | 5/6 | 0 | 11 s | 0,7 s | 2,9 s |
| 9B | C | no | 1 | 21/30 (70%) | 6/6 | 5/7 | 0/6 | 4/5 | 6/6 | 4 | 11 s | 0,7 s | 2,7 s |
| 35B-A3B | B | no | 1 | **27/30 (90%)** | 6/6 | 6/7 | 5/6 | 5/5 | 5/6 | 2 | 38 s | 1,7 s | 4,5 s |
| 35B-A3B | C | no | 1 | 26/30 (87%) | 6/6 | 6/7 | 3/6 | 5/5 | 6/6 | 2 | 32 s | 1,7 s | 4,8 s |
| 9B | B | no | 4 (voto) | 24/30 (80%) | 6/6 | 6/7 | 4/6 | 4/5 | 4/6 | 1 | 11 s | 0,6 s | 9,3 s |
| 9B | B | sí | 1 | 24/30 (80%) | 6/6 | 6/7 | 3/6 | 4/5 | 5/6 | 4 | — | 0,7 s | 75 s |
| 35B-A3B | B | sí | 1 | 27/30 (90%) | 5/6 | 7/7 | 5/6 | 4/5 | 6/6 | 1 | 37 s | 1,7 s | 45 s |

**Cómo leer las columnas:**
- **1er token frío** es la primera pregunta con el modelo ya cargado pero sin el contexto en caché: incluye procesar los ~12 k tokens de contexto. Cargar el 35B desde el disco suma ~16 s más.
- **Error SQL** cuenta las respuestas que no se pudieron ejecutar. Las demás que fallan devolvieron un resultado distinto.
- **Razonamiento:** con el razonamiento activado, el modelo agotó el presupuesto de 6.144 tokens sin escribir SQL en 5 respuestas (4 del 9B y 1 del 35B).

Resultados crudos en `eval/resultados/` (no versionados). Para reproducir:

```bash
uv run python -m semantica.generar_wren
uv run python -m eval.text2sql --modelos qwen3.5:9b qwen3.6:35b --contextos A B C
```

## Qué se aprendió

1. **La capa semántica es lo que más pesa.** Agregarla al prompt sube el acierto 50–60 puntos (de 23–33% a 83–90%). Sin ella, el modelo:
   - inventa códigos (`sexo = 20`, `p27_nacionalidad_rec = 0`);
   - cuenta todas las filas de `hogares` (6.622.597 en vez de 6.596.527);
   - usa `edad >= 65`, que deja fuera a las personas con edad anonimizada.
2. **WrenAI no mejoró el acierto** respecto de pasar la misma capa semántica en el prompt y escribir SQL directo: 9B 70% contra 83%, 35B 87% contra 90%. Con el 9B empeoró las uniones (0/6):
   - une hogares y personas solo por `id_vivienda`, lo que duplica filas, o solo por `id_hogar`, lo que agota los 60 s;
   - busca columnas en el modelo equivocado (`comunas.region_nombre`, `hogares.p4c_mat_piso_etiqueta`).

   Las columnas `*_etiqueta` sí ayudaron con el lenguaje de calle (6/6), pero no compensan. Además, la vista `hogares_particulares` tentó al 35B a filtrar de más en u03.
3. **El razonamiento y el voto no ayudan aquí.**
   - Con razonamiento, el 9B es 25 veces más lento y acierta menos.
   - Con razonamiento, el 35B mantiene el 90% pero tarda 10 veces más.
   - Votar entre 4 respuestas con el 9B no mejora nada.

   Los errores que quedan son de significado, no de sintaxis, y pensar más no los arregla.
4. **Los errores que quedan en el 35B (B)** son 3. Varios también le ocurren al 9B:
   - **t07 ("comunas con menos de 6.000 habitantes"):** busca `comuna_bajo_umbral` en `censo.comunas`, pero esa columna está en las tablas de personas, hogares y viviendas. Lección para el diseño: los atributos de un territorio van en la tabla del territorio.
   - **u04 (niños sin agua de red pública):** busca `p6_fuente_agua` en hogares, pero está en viviendas. El 9B, en cambio, la encuentra y usa `<> 1`, que incluye la "no respuesta" (−99).
   - **c04 ("¿cuánta gente arrienda en Puente Alto?"):** responde un porcentaje (18,8%) en vez de un número.
5. **Errores que comete el 9B y el 35B no:**
   - **x04:** cuenta todas las viviendas, incluido el operativo calle.
   - **x05:** calcula el tamaño del hogar con `count(persona)/count(hogar)` sobre el join, lo que da 1,0, en vez de usar la métrica `promedio_personas_por_hogar` que estaba en el contexto.

   Son justamente errores que entregan un número equivocado con total seguridad.
6. **Caché de prefijo.**
   - Con el contexto fijo al inicio, el primer token baja de 11 s a 0,7 s (9B) y de 37 s a 1,7 s (35B).
   - El costo es solo la primera pregunta después de cargar el modelo. En producción hay que precargar el modelo y el contexto al arrancar, y usar `keep_alive` largo.
   - Un contexto de 12 k tokens cabe con holgura en los 32 k configurados.

### Cómo conviene formular las preguntas

- **Lenguaje de calle.** Funciona bien cuando la capa semántica trae sinónimos: "cuánta gente vive", "viejos/cabros chicos", "estudia más años" pasan de 2/6 con A a 5–6/6 con B y C.
- **"Santiago"** es ambiguo (comuna o región). El modelo elige una lectura razonable, pero la respuesta debe decir cuál usó, de acuerdo con el principio de mostrar el trabajo.
- **"Cuánta gente arrienda"** produce porcentajes. Si interesa un número, conviene preguntar "cuántas personas" o "cuántos hogares".
- **Nombres de comuna y región.** Se pueden usar tal cual, siempre que el contexto traiga los códigos de región o los nombres por relación.

## Advertencias

- **30 preguntas es poco.** Entre 25/30 y 27/30 hay dos preguntas de diferencia, lo que no es una diferencia estadísticamente sólida. Entre A y B, en cambio, la diferencia sí es clara.
- **El contexto se ajustó con estas mismas preguntas** (los códigos de región). Antes de comprometer cifras ante un cliente, hay que medir con un set nuevo que no se haya usado para ajustar (pendiente).
- **El "frío" del 9B en la ronda 1 no es frío.** Su contexto ya estaba en caché por una corrida de prueba, y por eso marca 0,8 s. En la ronda 2 marca 11 s.
- **SQRL-9B quedó fuera** (pospuesto). No tiene GGUF: son 19 GB en BF16 para vLLM.

## Recomendación

1. **Contexto:** usar la capa semántica en el prompt con SQL directo a Postgres (B), con `semantica/censo.yml` como fuente de verdad. Dejar WrenAI fuera del camino crítico. El generador `semantica/generar_wren.py` queda disponible por si en la Fase 4 conviene exponer el MCP de Wren a Open WebUI, pero hoy no aporta acierto.
2. **Modelo para la oferta base:** **Qwen 3.6 35B-A3B**, siempre que el equipo tenga 32 GB de RAM.
   - Ocupa 21 GB en Q4_K_M: unos 6 GB en la GPU de 8 GB y el resto en RAM.
   - Es mejor justamente en las trampas de significado (5/5 contra 3/5).
   - Genera tan rápido como el 9B (42 contra 36 tok/s).
   - Su costo es una carga inicial de ~55 s (disco + contexto), que se resuelve precargándolo al arrancar el servicio.

   El **Qwen 3.5 9B** (83%) queda como alternativa para equipos de 16 GB de RAM: cabe entero en la GPU. En ese caso hay que reforzar la capa semántica con las trampas que falla (x04, x05).
3. **Sin razonamiento ni voto por defecto.** Multiplican el tiempo y no aumentan el acierto.
4. **Para mejorar el acierto, invertir en la capa semántica, no en el modelo:**
   - territorio en sus propias tablas;
   - "servicios básicos" (agua, piso, hacinamiento) documentados como atributos de la vivienda;
   - métricas expresadas como plantillas que el modelo reutiliza.
