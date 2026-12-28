# Usar Don Dato con los datos de tu empresa

Esta guía parte de tus planillas y termina con el chat respondiendo sobre ellas. No hay que programar: el trabajo es
revisar un Excel (la **ficha**) donde le explicas al asistente cómo son tus datos.

**Qué necesitas**

- Un equipo donde instalarlo: mira [qué necesitas según tu sistema](#0-prepara-el-equipo). La demo no sirve para datos reales:
  sus claves son públicas.
- Tus planillas en Excel (`.xlsx`) o CSV, tal como las exporta tu sistema.
- Alguien que conozca el negocio, con un par de horas para la ficha.
- Antes de cargar datos de personas, leer [`LEY_21719.md`](LEY_21719.md).

**Qué no hace todavía:** no lee PDF ni Word, y no se conecta directo a tu sistema de ventas o contabilidad. Solo
responde sobre las planillas.

## Cómo funciona

```
planillas Excel/CSV  →  ficha corregida  →  base de datos  ←  preguntas del chat
```

El chat **no consulta las planillas directamente**. El instalador crea una base de datos (PostgreSQL) en el mismo equipo, copia
ahí los datos y las preguntas se responden desde esa base. No tienes que diseñarla ni administrarla: sale de la ficha. Tus
planillas solo se leen, nunca se modifican.

Se hace así porque la base permite cruzar ventas con clientes y productos, controlar qué ve cada área y responder rápido con
muchas filas. Además, el modelo entra con permiso de solo lectura: no puede cambiar ni borrar datos.

En el día a día significa que:

- **No se actualiza sola.** Si alguien cambia un Excel, el chat no lo ve hasta que corras `./empresa.sh cargar`.
- **Cada carga reemplaza todo** con lo que haya en la carpeta. Si sacas las planillas de meses anteriores, esos meses
  desaparecen de las respuestas.
- **Las planillas siguen mandando.** Un error se corrige en el Excel, o en el sistema del que salió, y se vuelve a cargar.

## 0. Prepara el equipo

| | Linux | Windows y Mac |
|---|---|---|
| Para qué conviene | Equipo dedicado, varias personas todo el día | Empezar en un equipo que ya tienes, con pocas personas |
| Sistema | Debian 13 o Ubuntu 24.04 | Windows 10 u 11, o Mac con chip M |
| Programas | Ninguno: los instala `instalar.sh` | [Docker Desktop](https://www.docker.com/products/docker-desktop/), [Ollama](https://ollama.com/download) y [Git](https://git-scm.com/downloads), instalados y abiertos |
| RAM | 16 GB, o 32 GB para el modelo grande | 16 GB como mínimo, mejor 24 GB |
| Disco libre | 35 GB, o 50 GB con el modelo grande | 30 GB |
| Tarjeta de video | 8 GB (AMD o NVIDIA). Sin ella, minutos por respuesta | Lo mismo en Windows. Los Mac con chip M ya la traen |
| Estado | Probado en máquinas virtuales limpias | **Todavía sin probar en un Windows ni en un Mac de verdad**: solo se probó el mismo sistema en Linux |

**En Windows y Mac, además:**

- **Deja el proyecto en tu carpeta de usuario** (`C:\Users\tu-nombre`), no en Documentos ni en el Escritorio: OneDrive e iCloud
  suelen copiar esas carpetas a la nube, y ahí irían tus planillas.
- **Cifra el disco:** BitLocker en Windows, FileVault en Mac. Si te roban el equipo, los datos van adentro.
- **Apaga las funciones en la nube de Ollama.** Don Dato no las usa, pero así nadie elige por error un modelo que corre fuera del
  equipo. Se hace con `{"disable_ollama_cloud": true}` en el archivo `.ollama/server.json` de tu carpeta de usuario; después, reinicia
  Ollama.
- **El chat funciona solo mientras el equipo está encendido**, con Docker Desktop y Ollama abiertos. Configura los dos para que
  partan con el sistema y desactiva la suspensión automática.
- **Licencia:** Docker Desktop es gratis para empresas con menos de 250 trabajadores **y** menos de 10 millones de dólares de
  ventas al año. Si no cumples las dos, es de pago ([condiciones](https://docs.docker.com/subscription/desktop-license/)).

### Cómo se escriben los comandos

Esta guía usa los de Linux y Mac. En Windows, abre PowerShell y cambia `./empresa.sh` por `.\empresa`; el resto es igual:

| Linux y Mac | Windows |
|---|---|
| `./empresa.sh leer ferreteria_el_tornillo` | `.\empresa leer ferreteria_el_tornillo` |

En Windows y Mac todo corre dentro de Docker, así que no se instala Python ni nada más. El primer comando tarda varios minutos,
porque prepara el programa.

## 1. Crea la empresa y copia tus planillas

```bash
git clone https://github.com/Pipeno987/don-dato.git
cd don-dato
./empresa.sh crear "Ferretería El Tornillo"
```

El comando dice cuál es el nombre corto (`ferreteria_el_tornillo`) y en qué carpeta van las planillas. Cópialas ahí,
sin subcarpetas.

Las planillas no tienen que estar perfectas. El asistente entiende:

- títulos o logos arriba de la tabla, y filas de «Total» (las salta para no sumar dos veces);
- una hoja por mes o un archivo por año, si los títulos de las columnas son los mismos: los junta en una sola tabla;
- fechas y montos escritos de distintas formas (`$ 1.234.567`, `1,234.50`, `31/12/2026`);
- vacíos escritos como `-`, `s/i` o `n/a`.

Si un archivo viene en `.xls`, ábrelo y guárdalo como `.xlsx`.

## 2. Genera la ficha

```bash
./empresa.sh leer ferreteria_el_tornillo
```

Crea `data/ferreteria_el_tornillo/ficha.xlsx` con las tablas, las columnas y sus tipos, y avisa de lo que le llamó la
atención. Son reglas fijas, no el modelo de lenguaje: propone, y tú decides.

## 3. Corrige la ficha

Ábrela en Excel o LibreOffice. Lo amarillo es lo que conviene completar.

| Hoja | Qué haces |
|---|---|
| **Empresa** | Una o dos frases sobre a qué se dedica |
| **Tablas** | Qué contiene cada fila («una línea de una factura») y qué áreas la ven. Al principio solo gerencia |
| **Columnas** | Lee los avisos y explica las que no se entienden solas |
| **Áreas** y **Usuarios** | Quién entra y qué ve |
| **Definiciones** | Qué significan tus palabras: qué es una venta, si va con IVA, si las anuladas cuentan |
| **Medidas** | Los cálculos importantes, con sus filtros. Solo se usan los que marques con «sí» |
| **Preguntas** | Al menos 10 preguntas cuya respuesta ya conoces |

**Las definiciones son lo que más pesa.** En el piloto con el Censo, explicar las métricas y las trampas subió el acierto
de 33 % a 90 % con el mismo modelo. Si dos personas de tu empresa calcularían distinto «las ventas del mes», el
asistente también puede equivocarse mientras no se lo expliques.

### Datos personales

En la hoja «Columnas», cada columna dice qué hacer con ella:

| Valor | Qué pasa |
|---|---|
| **cargar** | Entra a la base tal cual |
| **código** | El dato se cambia por un código (`P0001`), el mismo en todas las tablas. Se puede contar y cruzar, pero no se ve quién es |
| **no cargar** | No entra a la base |

La propuesta es prudente: el RUT y el nombre de personas van como código, y el correo, el teléfono, la dirección y los
textos libres no se cargan. **La detección no es infalible:** se guía por los títulos de las columnas y por la forma de los
datos. Revisa todas las filas de esa hoja.

Los códigos se asignan de nuevo en cada carga, así que `P0001` puede ser otra persona el próximo mes.

## 4. Revisa

```bash
./empresa.sh revisar ferreteria_el_tornillo
```

Dice qué falta en la ficha y revisa cada fila de las planillas. Si hay un error, muestra el archivo, la fila, la columna y
el motivo. No toca la base, así que puedes repetirlo hasta que diga «Todo en orden».

## 5. Instala

En Linux:

```bash
./instalar.sh --dominio ferreteria_el_tornillo
```

En Mac:

```bash
./empresa.sh instalar ferreteria_el_tornillo
```

En Windows:

```powershell
.\empresa instalar ferreteria_el_tornillo
```

Instala todo, carga los datos y crea las cuentas de la hoja «Usuarios». **Las claves se muestran una sola vez**: anótalas y
pide a cada persona que la cambie al entrar.

Si antes instalaste una demo (la frutícola o el censo) en ese equipo, el instalador se detiene y te dice cómo borrarla: sus
usuarios de prueba no deben quedar junto a tus datos. En Windows y Mac la demo corre aparte, pero usa el mismo puerto: apágala
antes ([cómo](../demo/README.md#apagar-y-borrar)).

**Qué modelo queda.** En Linux, `qwen3.6:35b` con 32 GB de RAM o más, y `qwen3.5:9b` con menos. En Windows y Mac la memoria se
comparte con Docker y con lo que tengas abierto, así que el grande se usa solo desde 48 GB. Para cambiarlo en Windows o Mac, edita
`MODELO_BASE` en `.env` y repite el comando de instalar.

## 6. Comprueba las respuestas

```bash
./empresa.sh probar ferreteria_el_tornillo
```

Hace las preguntas de la ficha y compara con la respuesta que escribiste. Para revisar permisos, escribe `sin acceso` como
respuesta correcta de una pregunta que esa área no debería poder responder.

Cuando algo no coincide, casi siempre falta una definición, una medida o explicar una columna. Corrige la ficha, corre
`./empresa.sh cargar` y prueba de nuevo. No le des el chat a tu equipo hasta que coincidan.

**Una respuesta puede estar equivocada aunque suene segura.** Por eso el chat siempre muestra el cálculo que hizo. Para
una decisión importante, compara la cifra con tu sistema.

## Cómo entran las demás personas

El chat se abre en http://localhost:3000, pero solo desde el equipo donde se instaló. Para que cada persona entre desde el
suyo hay que configurar una VPN: los pasos están en [`OPERACION.md`](OPERACION.md#5-acceso-remoto-por-vpn). Después, cada una usa su
cuenta y ve solo lo de sus áreas.

## Cada mes

Copia las planillas nuevas en la misma carpeta (o reemplaza las anteriores) y corre:

```bash
./empresa.sh cargar ferreteria_el_tornillo
```

Revisa todo primero y, si hay un problema, la base queda como estaba. Siempre se cargan **todas** las planillas de la
carpeta: deja ahí también las de los meses anteriores. El mismo comando aplica los cambios de la ficha.

Si agregas una planilla distinta o una columna nueva, corre antes `./empresa.sh leer`: la suma a la ficha y conserva lo
que ya escribiste (la versión anterior queda en `ficha.anterior.xlsx`).

Si alguien deja la empresa, borra su cuenta en el panel de administración del chat. Quitarlo de la ficha no la borra.

## Qué respaldar

El archivo `.env`, que tiene las claves (sin él no se puede entrar a la base), y la carpeta `data/ferreteria_el_tornillo/`, que
tiene las planillas y la ficha. Los respaldos diarios guardan los usuarios y las
conversaciones, no las cifras, porque se vuelven a cargar desde las planillas. Esa carpeta contiene datos de tu empresa:
guárdala cifrada y no la subas a internet. Git la ignora, igual que la configuración de tu empresa en `dominios/`.

En Windows y Mac los respaldos diarios quedan en `data/respaldos/`, en el mismo disco. Cópialos cada cierto tiempo a otro, cifrado.

## En Windows y Mac: si algo falla

| Qué pasa | Qué hacer |
|---|---|
| «Docker no responde» | Abre Docker Desktop y espera a que diga que está corriendo |
| «No encontré Ollama» | Abre la aplicación Ollama y repite el comando |
| El puerto 3000 está ocupado | Elige otro antes de instalar. Windows: `$env:WEBUI_PORT=3001`. Mac: `export WEBUI_PORT=3001`. Queda guardado en `.env` |
| «No pude leer» o «escribir» la ficha | Ciérrala en Excel |
| El chat no abre después de reiniciar | Abre Docker Desktop y Ollama, y espera un par de minutos |
| Responde muy lento | `ollama ps` muestra si el modelo quedó en la tarjeta de video (GPU) o en el procesador (CPU) |
| Otra cosa | `docker compose -f escritorio/empresa.yml logs asistente` |

**Para actualizar el programa:** `git pull` y repite el comando de instalar. Conserva las claves, las cuentas y las conversaciones.

**Para apagarlo:** `docker compose -f escritorio/empresa.yml stop`. Con `start` en vez de `stop` vuelve a partir.

**Para borrarlo todo**, con sus cuentas y conversaciones: `docker compose -f escritorio/empresa.yml down -v`, y después borra la carpeta
del proyecto. Ahí están también tus planillas: guarda antes una copia.

## Para quien sabe SQL

`empresa.sh` convierte la ficha en `dominios/<empresa>/`: `esquema.sql`, `carga.yml`, `semantica.yml` y `dominio.yml`. Si
necesitas algo que la ficha no permite, como una medida que cruce varias tablas, edita el archivo y borra su primera
línea: desde entonces `empresa.sh` no lo reemplaza. `dominios/fruticola/` es un ejemplo completo hecho a mano, con
documentos incluidos (cargar documentos funciona solo en la instalación de Linux).
