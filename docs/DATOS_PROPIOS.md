# Usar Don Dato con los datos de tu empresa

Esta guía parte de tus planillas y termina con el chat respondiendo sobre ellas. No hay que programar: el trabajo es
revisar un Excel (la **ficha**) donde le explicas al asistente cómo son tus datos.

**Qué necesitas**

- Un equipo dedicado con Debian 13 o Ubuntu 24.04 ([requisitos](../README.md#instalarlo-en-un-equipo-linux)). La demo con
  Docker no sirve para datos reales: sus claves son públicas.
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

```bash
./instalar.sh --dominio ferreteria_el_tornillo
```

Instala todo, carga los datos y crea las cuentas de la hoja «Usuarios». **Las claves se muestran una sola vez**: anótalas y
pide a cada persona que la cambie al entrar.

Si antes instalaste una demo (la frutícola o el censo) en ese equipo, el instalador se detiene y te dice cómo borrarla: sus
usuarios de prueba no deben quedar junto a tus datos.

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

La carpeta `data/ferreteria_el_tornillo/`, que tiene las planillas y la ficha. Los respaldos diarios guardan los usuarios y las
conversaciones, no las cifras, porque se vuelven a cargar desde las planillas. Esa carpeta contiene datos de tu empresa:
guárdala cifrada y no la subas a internet. Git la ignora, igual que la configuración de tu empresa en `dominios/`.

## Para quien sabe SQL

`empresa.sh` convierte la ficha en `dominios/<empresa>/`: `esquema.sql`, `carga.yml`, `semantica.yml` y `dominio.yml`. Si
necesitas algo que la ficha no permite, como una medida que cruce varias tablas, edita el archivo y borra su primera
línea: desde entonces `empresa.sh` no lo reemplaza. `dominios/fruticola/` es un ejemplo completo hecho a mano, con
documentos incluidos.
