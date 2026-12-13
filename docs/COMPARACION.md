# Comparación con servicios similares

Búsqueda web hecha en dic-2026. La mayoría de las fuentes son de los propios proveedores o de sitios que agregan reseñas, así que lo que cada producto dice de sí mismo no está verificado. Si algo cambia, agregar una fecha y la novedad en vez de borrar lo anterior.

## Resumen

| Producto | Datos (text-to-SQL) | Documentos (RAG) | 100% local | Enmascarado de datos personales antes de indexar | Permisos por documento antes de buscar | Foco |
|---|---|---|---|---|---|---|
| **Este proyecto** | Sí, con capa semántica | Sí | Sí, GPU de 8 GB | Sí (RUT con dígito verificador + GLiNER) | Sí (seguridad por fila) | Pymes chilenas, Ley 21.719 |
| DB-GPT | Sí | Sí | Sí | No encontrado | No encontrado | Desarrolladores |
| MindsDB | Sí (agentes) | Sí (bases de conocimiento, pgvector) | Sí | No encontrado | No encontrado | Desarrolladores, acceso federado a datos |
| WrenAI | Sí, con capa semántica | No | Sí | — | — | BI generativa |
| Onyx | No | Sí | Sí, también sin internet | No encontrado | Según conectores (sin verificar) | Buscador interno de empresa |
| AnythingLLM | No | Sí | Sí | No | Por espacio de trabajo | Equipos chicos |
| Zylon (PrivateGPT) | No | Sí | Sí, también sin internet | No encontrado | No encontrado | Industrias reguladas |
| Fabric Data Agent + Copilot | Sí | Sí | No (Azure) | — | Hereda los de Fabric | Empresas en Microsoft |
| Snowflake Cortex Analyst | Sí, con YAML semántico | No evaluado | No | — | Por rol | Empresas en Snowflake |
| Defontana IA Agéntico | Sí, solo datos de su ERP | No | No (SaaS) | — | — | Pymes chilenas |

## 1. Análisis de datos en lenguaje natural (text-to-SQL)

**Código abierto, se puede instalar en el equipo propio**

- **WrenAI**: la alternativa más citada y con desarrollo activo. Agrega una capa semántica sobre la base. Lo evaluamos y quedó fuera del camino crítico (DECISIONES §9–10).
- **Vanna**: su repositorio quedó archivado en 2026, en febrero o marzo según la fuente. Todavía funciona con Ollama, pero ya nadie lo mantiene. Hay un fork llamado DataChat.
- **DB-GPT**: trae interfaz y gráficos propios. También hace RAG (ver §3).
- **Chat2DB**: cliente de bases de datos con IA, Apache 2.0, ~28 mil estrellas en GitHub. Su CLI soporta MCP.
- **Dataherald**: liberó todo su código en 2024, pero no encontramos actividad en 2026.
- **Defog SQLCoder**: modelos de pesos abiertos, sin aplicación alrededor.

**Comerciales, en la nube**

- **Snowflake Cortex Analyst**: usa un modelo semántico en YAML, muy parecido a `semantica/censo.yml`. El SQL corre con el rol del usuario.
- **Databricks AI/BI Genie**: hereda los permisos de Unity Catalog.
- **Microsoft Fabric Data Agent**: solo lectura, genera SQL, DAX o KQL y respeta los permisos de cada usuario. Por defecto limita la respuesta a 25 filas y 25 columnas.
- **BigQuery Conversational Analytics**: disponible para todos (GA), y se publica también en Gemini Enterprise.
- **Cube**: capa semántica independiente que expone sus métricas por SQL, REST, GraphQL y MCP.
- Herramientas de BI con IA: ThoughtSpot, Power BI Copilot, Domo, Basedash y BlazeSQL, entre otras.

Todas las fuentes coinciden en lo que ya decidimos (DECISIONES §2): anclar el modelo en una capa semántica mejora mucho el acierto frente a apuntarlo directo a las tablas.

## 2. RAG sobre documentos, en el equipo propio

- **Onyx**: la Community Edition es MIT y puede correr sin conexión a internet. Las funciones empresariales van con otra licencia.
- **AnythingLLM**: muy orientado a pymes, pero los permisos son por espacio de trabajo y bastante simples.
- **RAGFlow**: motor especializado en procesar y trocear documentos, Apache 2.0. Dify lo puede usar como fuente de conocimiento externa.
- **Dify**: más un constructor de aplicaciones con LLM que un RAG. Su licencia (Apache 2.0 con condiciones) tiene una cláusula sobre uso multi-tenant que conviene leer.
- **PrivateGPT / Zylon**: PrivateGPT es el proyecto abierto. Zylon es su versión comercial on-premise para industrias reguladas: dice correr sin internet y en una sola GPU, con precio fijo sin cobro por token. Levantó un pre-seed de US$3,2 millones.
- **Open WebUI**: la misma interfaz que usamos; también tiene RAG propio, que no usamos (el RAG pasa por `asistente/`).

No encontramos ningún producto que documente juntos el enmascarado de datos personales antes de indexar y los permisos por fragmento aplicados antes de la búsqueda vectorial. Las guías de seguridad de 2026 recomiendan justo eso, pero como buena práctica, no como función de un producto.

## 3. Los que combinan datos y documentos

- **DB-GPT** (v0.8.1, junio de 2026): lo más parecido a este proyecto en código abierto. Junta text-to-SQL, una base de conocimiento RAG, agentes (flujos en AWEL) y modelos locales. Está orientado a desarrolladores, no trae enmascarado de datos personales y no tiene foco en pymes.
- **MindsDB** (v26): junta tablas y documentos vectorizados en una misma consulta SQL, con agentes que usan text-to-SQL y bases de conocimiento. Desde esta versión usa pgvector por defecto, igual que nosotros.
- **Fabric + Copilot** y **BigQuery + Gemini Enterprise**: combinan ambas cosas, pero solo en la nube y dentro de su propio ecosistema.
- **Servidores de IA "llave en mano"** para pymes (VRLA Tech, Select Interactive, Iternal, entre otros): venden equipos con chat sobre documentos. Ninguno de los que encontramos incluye consultas en lenguaje natural sobre la base de datos (coincide con DECISIONES §2: no competir como "la caja").

## 4. Chile y Latinoamérica

- **Defontana IA Agéntico** (2026): incluye "Reportería IA", que responde en lenguaje natural sobre ventas, clientes, proveedores y contabilidad, y exporta a Excel y PDF. Es el competidor más directo en la parte numérica para pymes, pero corre en la nube y solo sirve para datos del propio ERP. Tiene más de 6.400 clientes en Latinoamérica.
- **Rex+ / Smart Rex**: responde preguntas sobre datos de remuneraciones. El cálculo lo hace un programa y no el LLM, y pide autorización antes de cada acción.
- **UPG "IA Privada"**: IA que corre en infraestructura propia en Chile, sin transferencia internacional de datos personales, y usa la Ley 21.719 como argumento de venta.
- **Growthbuddies** y otras consultoras: asistentes RAG con citas al documento fuente, sin evidencia de que corran 100% local.
- No encontramos nada de Nubox, Bsale ni Softland.

## Dónde quedamos

Lo que tiene este proyecto y casi nadie junta en un solo producto:

- Datos y documentos en un mismo asistente.
- 100% local en hardware barato (8 GB de VRAM).
- Enmascarado de RUT con validación del dígito verificador antes de indexar.
- Permisos por fila antes de la búsqueda.
- El SQL siempre visible en la respuesta.
- Foco en la Ley 21.719.

Los rivales más cercanos son **DB-GPT y MindsDB** en lo técnico, y **Defontana** en el mercado de pymes chilenas, aunque Defontana corre en la nube.

## Fuentes

**Text-to-SQL**
- [Querio: WrenAI vs Vanna](https://querio.ai/articles/wren-ai-vs-vanna-ai-open-source-text-to-sql-compared)
- [Towards AI: fork de Vanna](https://pub.towardsai.net/i-turned-an-archived-23k-star-text-to-sql-project-into-a-self-hosted-tool-that-actually-works-out-b08abcb6d0e3)
- [Bruin: mejores herramientas text-to-SQL 2026](https://getbruin.com/blog/best-text-to-sql-tools-2026/)
- [andrew.ooo: text-to-SQL 2026](https://andrew.ooo/answers/best-text-to-sql-tools-2026/)
- [WrenAI en GitHub](https://github.com/Canner/WrenAI)
- [Colrows: alternativas a Vanna](https://colrows.com/blogs/vanna-ai-alternatives/)
- [Holistics: herramientas de análisis con IA](https://www.holistics.io/blog/best-ai-data-analytics-tools)
- [Basedash: top 10 NL-to-SQL 2026](https://www.basedash.com/blog/top-10-natural-language-to-sql-tools-in-2026)
- [openalternative: Chat2DB](https://openalternative.co/chat2db)
- [Hacker News: Dataherald libera su código](https://news.ycombinator.com/item?id=40456236)

**Capa semántica y nube**
- [Cube: capas semánticas 2026](https://cube.dev/articles/best-semantic-layer-for-ai-and-bi-2026)
- [DEV: Cortex Analyst y Genie](https://dev.to/gowthampotureddi/dbt-copilot-snowflake-cortex-analyst-databricks-aibi-genie-llm-assistants-for-analytics-teams-l6l)
- [AtScale: evolución del BI conversacional](https://www.atscale.com/blog/evolution-of-conversational-bi-in-genai-era)
- [Atlan: Fabric data agents](https://atlan.com/know/microsoft-fabric/what-are-fabric-data-agents/)
- [Microsoft: FabCon 2026](https://azure.microsoft.com/blog/fabcon-and-sqlcon-2026-in-barcelona-building-the-data-foundation-for-microsoft-copilot-and-agents/)
- [Google: BigQuery para la era agéntica](https://cloud.google.com/blog/products/data-analytics/unveiling-new-bigquery-capabilities-for-the-agentic-era)

**RAG**
- [Onyx: RAG en el equipo propio](https://onyx.app/insights/self-hosted-rag)
- [Towards AI: RAG para datos sensibles](https://pub.towardsai.net/top-10-self-hosted-rag-solutions-for-enterprises-handling-sensitive-data-146003659ce5)
- [Particula: RAGFlow vs Dify](https://particula.tech/blog/ragflow-vs-dify)
- [Open WebUI y Onyx](https://docs.openwebui.com/alternatives/onyx.md)
- [Zylon](https://zylon.ai)
- [README de PrivateGPT](https://raw.githubusercontent.com/zylon-ai/private-gpt/main/README.md)
- [Kiteworks: seguridad en RAG 2026](https://www.kiteworks.com/cybersecurity-risk-management/rag-pipeline-security-best-practices/)
- [Privacidad en RAG: enmascarado y retención](https://www.kunalganglani.com/blog/data-privacy-rag-redaction-retention)

**Combinados**
- [README de DB-GPT](https://raw.githubusercontent.com/eosphoros-ai/DB-GPT/main/README.md)
- [everydev: DB-GPT](https://www.everydev.ai/tools/db-gpt)
- [MindsDB v26](https://mindsdb.com/blog/introducing-mindsdb-v26.0.0-with-improved-agents-and-knowledge-bases)
- [Iternal: servidores de IA para empresas](https://iternal.ai/best-private-ai-appliances)
- [VRLA Tech: IA on-premise para pymes](https://vrlatech.com/on-premise-ai-for-small-business-in-2026-is-it-time-to-own-your-infrastructure/)

**Chile**
- [Portal ERP: Defontana IA Agéntico](https://portalerp.com/mx/noticia/lanzan-defontana-ia-agentico-suite-de-soluciones-de-ia-integradas-al-erp)
- [Portal Innova: hoja de ruta de Defontana](https://portalinnova.cl/ia-proyecciones-automaticas-y-financiamiento-la-nueva-hoja-de-ruta-de-defontana-para-crecer-en-chile-y-latam/)
- [Publimetro: Smart Rex](https://www.publimetro.cl/tecnologia/2026/09/21/inteligencia-artificial-llega-a-las-remuneraciones-como-cambia-la-consulta-de-datos-de-nomina-en-chile/)
- [UPG: IA Privada](https://www.upg.cl/ia-privada/)
- [Growthbuddies: IA corporativa](https://growthbuddies.cl/servicios/ia-corporativa)
- [País Digital: Chile PotencIA 2026](https://paisdigital.org/2026/12/01/chile-potencia-2026-anuncia-sus-proyectos-seleccionados-la-ia-chilena-ya-opera-en-diversos-sectores-y-llega-a-20-paises/)
