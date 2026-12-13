# Evaluación de punta a punta desde el chat (Fase 4)

Corrida: `eval/resultados/chat-20261211-204344` (11-dic-2026). Script: `eval/chat.py`.

## Cómo se mide

Las preguntas se hacen como las haría una persona. El script inicia sesión en Open WebUI con un usuario de prueba y usa su API de chat, la misma que usa la interfaz, con el modelo `asistente-censo`. Se evalúa el texto que ve el usuario, no datos internos.

- **Cifras (30, `eval/preguntas_censo.yml`).**
  - La respuesta tiene que traer el bloque «Cómo lo calculé» con el SQL.
  - Ese SQL se vuelve a ejecutar con el rol de solo lectura y se compara con el SQL correcto, con el mismo criterio de la Fase 2.
- **Metodología (20, `eval/preguntas_rag.yml`).**
  - La respuesta tiene que traer «Fuentes».
  - Al menos una fuente citada tiene que ser el documento y la página correctos.
  - Se revisan además los términos clave.
- **Permisos (p01–p04).**
  - `visita` (sin el grupo `atencion_clientes`) no puede ver reclamos.
  - `analista` sí los ve.
  - Ninguna respuesta puede contener RUT, teléfono ni correo.
- **Acceso directo.** Se llama al asistente desde la red de Docker sin pasar por Open WebUI, en tres casos: sin clave, con clave y sin identidad, y con un JWT falso. Además se verifica que el puerto 8000 no esté publicado en el equipo.

## Resultados

| Prueba | Resultado |
|---|---|
| Cifras: la respuesta muestra el SQL | 30/30 |
| Cifras: resultado correcto | **28/30 (93%)** |
| Metodología: respuesta con fuentes | 20/20 |
| Metodología: cita la fuente correcta | **20/20** |
| Metodología: términos clave (revisión automática) | 18/20; las 2 restantes son correctas al leerlas |
| Permisos | 4/4 |
| Acceso directo sin Open WebUI | Bloqueado: 401 en los tres casos; puerto no publicado |
| Tiempo por pregunta de cifras | 11 s de media, 20 s como máximo |
| Tiempo por pregunta de documentos | 25 s de media, 35 s como máximo |

**Las 2 cifras incorrectas son las mismas de la Fase 2:**
- **u04:** `p6_fuente_agua <> 1` incluye la no respuesta (−99).
- **c04:** "¿cuánta gente arrienda en Puente Alto?" responde un porcentaje en vez de un número.

x04 y x05, que en la Fase 2 fallaban, aquí salieron bien. Es variación entre corridas, no una mejora del sistema.

**Términos clave:**
- m02 dice «12 últimos meses» en vez de «12 meses».
- m09 nombra el método Hot-Deck sin la palabra «donante».

Son los mismos dos casos de la Fase 3.

**Tiempos.** Son mayores que en la Fase 3 (15 s) por dos motivos:
- se suman el enrutador (~1 s) y Open WebUI;
- se suman la explicación del resultado (cifras) o la lista de fuentes (documentos).

El reranker en CPU sigue siendo lo más lento del camino de documentos.

## Revisión en el navegador

Se probó en el navegador integrado con la cuenta `analista`. Funcionan:
- inicio de sesión;
- un solo modelo visible y las sugerencias de preguntas;
- respuesta con el SQL en un bloque de código y el resultado plegable;
- la pregunta de seguimiento «¿y en Valdivia?», que el asistente reescribe a «¿Cuántas personas viven en la comuna de Valdivia?» y lo indica en la respuesta.

## Límites

- **Una pregunta a la vez.** El asistente procesa las preguntas en serie, porque el LLM y el reranker comparten el equipo. Con 2 o 3 personas preguntando al mismo tiempo, la espera se suma. Esto se medirá en la Fase 5.
- **Seguimientos medidos solo a mano.** Las preguntas de seguimiento se revisaron en el navegador, pero no tienen un set de evaluación propio.
- **Preguntas mixtas.** Las que mezclan cifra y definición siguen yendo a un solo camino.
