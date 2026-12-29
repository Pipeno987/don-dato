# Operación y seguridad (Fase 5)

Cómo queda protegido el sistema, qué se guarda y por cuánto tiempo, cómo se respalda y cómo se entra desde fuera de la oficina.

> **En Windows y Mac** ([`DATOS_PROPIOS.md`](DATOS_PROPIOS.md)) el sistema es el mismo, con estas diferencias:
> - A los comandos `docker compose` de esta guía hay que agregarles el archivo: `docker compose -f escritorio/empresa.yml …`
> - La base no se abre desde el equipo (no hay puerto 5432) ni existe `ollama-proxy`: Docker Desktop llega directo a Ollama.
> - Los respaldos quedan en `data/respaldos/`, dentro de la carpeta del proyecto.
> - Los permisos de archivos de Linux no rigen en Windows: `.env` y los respaldos los protegen tu cuenta de usuario y el cifrado
>   del disco.

## 1. Red: nada puede salir a internet

```
              equipo (127.0.0.1)                       red «interna» de Docker (sin salida)
navegador ──► :3000 ── puerta-web ──────────────► open-webui ──► asistente ──► db
                            └── /descargas/ ────────────────────────► asistente
DBeaver   ──► :5432 ── puerta-db  ──────────────► db                │
Ollama (host) ◄── ollama-proxy ◄── ollama-gw ◄──────────────────────┘ (ollama.internal)
```

- **Red `interna` (`internal: true`).** La base, el asistente, Open WebUI y la mantención están solo en esta red. Docker no les da salida: no llegan a internet, ni a la red de la oficina, ni a otros puertos del equipo. Desde cada contenedor se intentó abrir conexiones a internet, al equipo y al router, y resolver nombres externos: todo falla.
- **Puertas (`puerta-db`, `ollama-gw`).** Son reenvíos TCP con socat, sin otra lógica, cada uno hacia un único destino fijo. Escuchan solo en `127.0.0.1`.
- **Puerta del chat (`puerta-web`).** Es nginx, sin privilegios y con el disco de solo lectura (`services/puerta-web/nginx.conf`). Todo va a Open WebUI, salvo `/descargas/`, que va al asistente para bajar los Excel de las respuestas. Las demás rutas del asistente (`/v1/…`) no pasan. No guarda registro de accesos.
- **Descargas en Excel.** El enlace solo sirve a quien hizo la pregunta. En cada descarga el asistente le pregunta a Open WebUI de quién es la sesión del navegador. La consulta se vuelve a correr con `lector_llm` y las mismas áreas, y el archivo se arma en memoria, sin quedar copia en el equipo. Si se abre con otra sesión, responde 403 y lo anota.
- **Nombre de la pasarela a Ollama.** Ollama rechaza (403) los nombres de host que no reconoce como locales, así que la pasarela se llama `ollama.internal`.

## 2. Base de datos

| Rol | Para qué | Límites |
|---|---|---|
| `lector_llm` | SQL que escribe el LLM | Solo `SELECT` sobre `censo`; sin acceso a `rag` ni a la base de Open WebUI. Transacciones de solo lectura, 30 s por consulta, 5 conexiones, 2 GB de archivos temporales, sin `pg_sleep` |
| `rag_lector` | Búsqueda en documentos | Igual, pero sobre `rag`, con seguridad por fila según `app.grupos` |
| `openwebui` | Usuarios, grupos y conversaciones de Open WebUI | Dueño solo de la base `openwebui`; no puede conectarse a `ia_local` |
| `admin` | Cargas, mantención y respaldos | Superusuario. Su clave no la tienen ni el asistente ni Open WebUI |

El script es `services/postgres/init/02-endurecer.sh`. Es idempotente; si se recrea el esquema `rag`, se vuelve a correr con:

```bash
docker compose exec db bash /docker-entrypoint-initdb.d/02-endurecer.sh
```

**Otros controles:**
- El asistente lee como máximo 200 filas por consulta y acepta una sola sentencia `SELECT`/`WITH`.
- Open WebUI limita los inicios de sesión a 15 cada 3 minutos.

## 3. Qué se guarda y por cuánto tiempo (Ley 21.719)

| Dato | Dónde | Plazo |
|---|---|---|
| Conversaciones del chat, valoraciones e historial de preguntas | Base `openwebui` | **90 días** (`RETENCION_DIAS`) |
| Registro de uso del asistente: usuario (id), grupos, camino, SQL y tiempo; **sin la pregunta ni la respuesta** | Volumen `registros`, un archivo por día | **90 días** |
| Descargas en Excel pendientes: SQL, pregunta, áreas e id del usuario (**no los datos**) | Volumen `exportaciones` | **24 horas** (`EXPORT_HORAS`); se borran al crear la siguiente |
| Cada descarga (usuario, SQL, filas) y cada intento con otra sesión | Registro de uso | **90 días** |
| Registros técnicos de Docker | Docker | Rotan a los 10 MB, con 3 archivos por servicio |
| Respaldos | `RESPALDO_DIR` | **14 días** (`RESPALDO_DIAS`) |

- **Quién borra.** La mantención diaria aplica los plazos *antes* de respaldar. Lo vencido queda en respaldos como máximo 14 días más.
- **El administrador no lee conversaciones ajenas** (`ENABLE_ADMIN_CHAT_ACCESS=false`) y tampoco puede exportarlas todas (`ENABLE_ADMIN_EXPORT=false`).

## 4. Respaldos

**El servicio `mantencion`** corre todos los días a las 03:00 (hora de Chile). Si el equipo estaba apagado a esa hora, corre al encender. Respalda en `RESPALDO_DIR/AAAAMMDD-HHMMSS/`:
- `openwebui.dump`: usuarios, grupos y conversaciones.
- `rag.dump`: documentos y fragmentos, con los datos personales ya tapados.
- `roles.sql`: roles de la base, con sus claves cifradas.
- `manifiesto.txt`: conteos, para verificar el respaldo.

**Qué no se respalda:**
- **El censo:** se recarga desde los archivos del INE con `uv run python -m ingest.censo.cargar` (~3 min).
- **Las tablas de la empresa** (por ejemplo, el esquema `fruticola`): se recargan desde sus planillas con `uv run python -m ingest.planillas <empresa>` (§8). Por eso **las planillas sí deben respaldarse**: la mantención no las copia.
- **`.env`:** guárdalo en un gestor de contraseñas. Sin él no hay claves.

**Comandos:**

Correr la mantención ahora:
```bash
docker compose exec mantencion bash /mantencion/mantencion.sh ahora
```

Probar que el último respaldo se puede restaurar (no toca las bases en uso):
```bash
docker compose exec mantencion bash /mantencion/probar_restauracion.sh
```

**Restaurar de verdad**, por ejemplo la base de Open WebUI:
```bash
docker compose stop open-webui
docker compose exec mantencion bash -c 'dropdb openwebui && createdb -O openwebui openwebui && pg_restore -d openwebui /respaldos/AAAAMMDD-HHMMSS/openwebui.dump'
docker compose start open-webui
```

**Cuidado:** en el equipo de desarrollo los respaldos quedaban en un disco exFAT (sin permisos por usuario). En un cliente deben ir a un disco externo o NAS cifrado, porque `roles.sql` y las conversaciones son datos sensibles.

## 5. Acceso remoto por VPN

### Tailscale (recomendado para el piloto)

- **Ventajas:** no hay que abrir puertos ni tocar el router, y funciona detrás de CGNAT.
- **Precio:** el plan gratuito alcanza para 6 usuarios, pero es [solo para uso no comercial](https://tailscale.com/pricing?plan=personal) (revisado el 28-dic-2026): una empresa necesita uno pagado.
- **Privacidad:** el tráfico va cifrado de punta a punta (WireGuard). El servidor de coordinación de Tailscale conoce los equipos conectados y sus direcciones, pero no ve los datos.

1. Instalarlo desde el repositorio oficial (Debian 13: `pkgs.tailscale.com/stable/debian trixie`).
2. Apagar el envío de registros a Tailscale: `FLAGS="--no-logs-no-support"` en `/etc/default/tailscaled`.
3. Conectar el equipo: `sudo tailscale up --operator=$USER --accept-dns=false`.
4. Publicar el chat **solo dentro de la VPN**, con HTTPS: `tailscale serve --bg 3000`. Requiere activar MagicDNS y certificados HTTPS en el panel de Tailscale. El nombre del equipo (`equipo.tailnet.ts.net`) queda en los registros públicos de certificados, pero no los datos.
5. Agregar el origen remoto en `.env` (entre comillas si son varios): `WEBUI_ORIGENES="http://localhost:3000;https://equipo.tailnet.ts.net"`. Luego aplicarlo con `docker compose up -d open-webui`.
6. En el notebook o el celular de cada persona: instalar Tailscale, iniciar sesión en la misma red y abrir `https://equipo.tailnet.ts.net`.

**En Windows y Mac** se usa la aplicación de Tailscale en vez de los pasos 1 a 3; los pasos 4 a 6 son iguales, con `docker compose -f
escritorio/empresa.yml up -d open-webui` en el 5. No se ha probado, y el ajuste para no enviar registros a Tailscale se hace de otra
forma en cada sistema: hay que revisarlo en su documentación.

Para cortar el acceso: `tailscale serve reset`, o quitar el equipo desde el panel de Tailscale.

**Verificado el 12-dic-2026** en el equipo de desarrollo:
- `tailscale serve` escucha solo en la IP de Tailscale (100.x), no en la red local ni en internet. Desde la red local, los puertos 443 y 3000 no responden.
- El certificado es de Let's Encrypt y se renueva solo. La primera visita tarda unos 30 s, mientras se emite.
- Open WebUI acepta la conexión en vivo del chat (websocket) desde el origen `ts.net` y rechaza otros orígenes (403).
- La configuración de `serve` sobrevive a los reinicios.

### WireGuard (sin intermediarios)

Sirve cuando el cliente tiene IP pública, o puede abrir un puerto UDP en su router, y no quiere depender de un tercero.

1. `sudo apt install wireguard`.
2. Generar las claves del servidor y de cada persona.
3. Configurar `/etc/wireguard/wg0.conf` con una red privada (por ejemplo, `10.8.0.0/24`).
4. Abrir el puerto UDP 51820 en ufw y en el router.

Open WebUI se publica con un reenvío en la IP de `wg0`, o con un proxy con HTTPS. No funciona detrás de CGNAT.

## 6. Telemetría: inventario verificado

| Componente | Estado |
|---|---|
| Open WebUI | `OFFLINE_MODE`, sin comunidad, búsqueda web ni revisión de versiones; telemetría apagada en la imagen. **Además, sin salida de red** |
| Asistente, PostgreSQL, mantención | Sin salida de red. Hugging Face con `HF_HUB_OFFLINE=1` |
| Ollama | `OLLAMA_NO_CLOUD=1`: sin modelos remotos ni búsqueda web. En Linux no se actualiza solo. En Windows y Mac lo tiene que apagar la persona ([cómo](DATOS_PROPIOS.md#0-prepara-el-equipo)) |
| Tailscale | `--no-logs-no-support`: no sube registros |
| DBeaver | Estadísticas de uso apagadas; actualizaciones desactivadas en la versión Flatpak |
| uv / PyPI | Solo descarga al instalar dependencias (`uv sync`), nunca en ejecución |

## 7. Varias personas a la vez

El asistente atiende las preguntas de a una, en fila, porque el LLM y el reranker comparten el equipo. Espera medida con `eval/concurrencia.py` el 12-dic-2026, recién reiniciado el equipo, con Postgres en 1 GB de `shared_buffers`, 26 GB libres, los dos modelos ya cargados y sin otros programas usando Ollama. En las dos corridas no hubo recargas del modelo.

| Personas a la vez | Cifras | Cifras + documentos |
|---|---|---|
| 1 | 3 s | 7 s |
| 2 | 8 y 14 s | 4 y 17 s |
| 3 | 3, 11 y 18 s | 5, 13 y 26 s |

Una corrida anterior, también recién reiniciado el equipo, dio lo mismo (3–17 s en cifras), salvo una espera de 37 s. Fue en la ronda en que Ollama cargó bge-m3 por primera vez (unos 13 s). Ese día, antes de reiniciar, los resultados ya eran parecidos (4–17 s y 8–38 s).

**Para una pyme:** con 1 a 3 personas preguntando a la vez, nadie espera más de unos 20 s en cifras ni más de unos 30 s si se mezclan documentos.

**Primera pregunta después de un rato sin uso.** Ollama descarga los modelos tras 30 minutos sin preguntas. La primera pregunta siguiente espera unos 20 s más, por recargar el 35B, y la primera de documentos unos 13 s más, por bge-m3. En el equipo de una pyme conviene dejarlos siempre cargados con `OLLAMA_KEEP_ALIVE=-1` en la configuración del servicio de Ollama.

**Ollama no debe compartirse con otros programas.** Si otro programa usa el mismo modelo con otra configuración (por ejemplo, un alias con 64k de contexto), Ollama lo recarga en cada cambio (~20 s). En una prueba del 11-dic eso llevó respuestas a 132 y 174 s. En el equipo de una pyme, Ollama debe atender solo al asistente.

## 8. Datos de la empresa: cómo se actualizan

Las cifras de la empresa (ventas, cosecha, dólar, etc.) viven en tablas de Postgres, en el esquema del dominio (por ejemplo `fruticola`). El asistente consulta esas tablas y nunca lee las planillas directamente. Las planillas (Excel o CSV exportados del ERP) son solo la forma de **llenar** las tablas, y son la fuente de verdad:

```
ERP ──exporta──► planillas (dominios/<empresa>/carga.yml dice dónde) ──ingest.planillas──► Postgres ◄── SQL del asistente
```

> Si la empresa se preparó con `empresa.sh`, todo lo de esta sección se hace con un comando: `./empresa.sh cargar <empresa>`
> ([`DATOS_PROPIOS.md`](DATOS_PROPIOS.md#cada-mes)). Lo que sigue explica qué pasa por dentro y cómo se hace a mano.

**Cuándo se cargan.** Solo en dos casos: al instalar (`instalar.sh` corre la carga una vez) y cuando alguien la corre a mano. **Nada revisa solo si hay planillas nuevas.** Al encender el equipo o reiniciar Docker, Postgres arranca con los datos que ya tenía. Si la empresa deja planillas nuevas en la carpeta, el asistente sigue respondiendo con las antiguas hasta que alguien corra la carga.

**Qué hace la carga.** Primero lee y revisa todas las planillas: formatos, rangos y RUT con dígito verificador. Si hay errores, informa el archivo, la fila, la columna y el motivo, y no toca la base. Si todo está bien, en una sola operación borra el esquema del dominio, lo vuelve a crear, carga **todas** las tablas desde cero y aplica los permisos por área. Si algo falla a mitad de camino, la base queda como estaba. No hay carga incremental: siempre se reemplaza todo. No toca nada más de la base: usuarios y conversaciones de Open WebUI, documentos del RAG y censo siguen igual. No hace falta reiniciar el asistente.

**Para agregar datos**, por ejemplo días nuevos del dólar observado:
1. Agregar las filas en la planilla, o reemplazarla por una exportación nueva del ERP, con el mismo formato (en la frutícola, `dolar.csv`: `Fecha;Dólar observado`, fecha `dd-mm-aaaa` y coma decimal).
2. Revisar sin tocar la base:
   ```bash
   uv run python -m ingest.planillas fruticola --solo-validar
   ```
3. Cargar:
   ```bash
   uv run python -m ingest.planillas fruticola
   ```

Si las planillas están en otra carpeta (por ejemplo, una carpeta compartida donde las deja la empresa), se indica con `--directorio RUTA`.

**No cambiar datos a mano en Postgres.** Un `INSERT` o `UPDATE` como `admin` funciona, pero se pierde en la siguiente carga. Si un dato está mal, se corrige en la planilla (o en el ERP) y se vuelve a cargar.

**Agregar filas no es lo mismo que agregar una tabla.** Una tabla nueva requiere cambiar `esquema.sql`, `carga.yml`, `semantica.yml` (para que el modelo sepa usarla) y las áreas de `dominio.yml`, y luego reconstruir el asistente (`docker compose up -d --build asistente`).

**Documentos.** Los documentos del dominio siguen la misma idea: se reindexan a mano con `uv run python -m rag.ingesta <empresa>`, que reemplaza solo los documentos de esa empresa.

**Pendiente: recarga automática.** Lo más simple sería que el servicio `mantencion` también cargue las planillas cada noche. Antes hay que resolver dos cosas:
- **Cómo llegan las planillas a la carpeta.** Si alguien tiene que exportarlas a mano desde el ERP, la recarga automática solo ahorra correr el comando.
- **Cómo se entera alguien si falla.** Si una planilla nueva trae errores, la base queda con los datos anteriores, pero alguien debe saber que la carga no se hizo.
