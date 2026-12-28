# Demos de Don Dato con Docker

Para probarlo en Windows, Mac o Linux. Todo corre en tu equipo. Elige con qué datos:

| | **Censo 2024** | **Frutícola** |
|---|---|---|
| Datos | **Reales**: 18,5 millones de personas, públicos y anonimizados por el INE | **Ficticios**: una exportadora inventada, con 3 temporadas |
| Sirve para ver | Preguntas sobre Chile y sus comunas, con cifras que puedes comparar con las oficiales | Cómo sería en una empresa: ventas, cosecha, personal y **qué ve cada área** |
| Documentos | Metodología, glosarios y notas técnicas del INE | Reclamos, informes de calidad, contratos y manuales inventados |
| Usuarios | Uno | Uno por área |
| Preparar los datos, ya con los modelos descargados | Unos 8 minutos | Unos 3 minutos |

Son tiempos en un equipo de escritorio con SSD y tarjeta de video; sin ella tarda más.

Corre una a la vez, y cada una guarda sus datos por separado: puedes [cambiar de una a otra](#cambiar-de-demo).

> **Solo para probar.** Las claves son públicas (están en esta carpeta) y el chat se abre solo desde tu equipo. Para los datos
> de tu empresa sigue [`docs/DATOS_PROPIOS.md`](../docs/DATOS_PROPIOS.md), que también es para Windows y Mac: esa instalación genera
> claves propias.

## Qué necesitas

- **16 GB de RAM como mínimo**; sin tarjeta de video de 8 GB o más, mejor 24 GB. Es una estimación a partir de lo medido en
  Linux: el modelo y sus datos ocupan unos 9,5 GB y el resto del sistema, unos 3 GB.
- **30 GB libres** en el disco, o 40 GB para el censo. La primera vez se descargan unos 15 GB.
- **[Docker Desktop](https://www.docker.com/products/docker-desktop/)** (Windows y Mac) o Docker con Compose 2.20 o más
  nuevo (Linux). En Mac, dale al menos 6 GB de memoria a Docker en *Settings → Resources*.
- **[Ollama](https://ollama.com/download)** instalado y abierto. Usa la tarjeta de video de tu equipo, si tienes una
  compatible: es la diferencia entre segundos y minutos por respuesta.
- **[Git](https://git-scm.com/downloads)**, para bajar el proyecto.

## Partir

En una terminal (en Windows, PowerShell), baja el proyecto:

```bash
git clone https://github.com/Pipeno987/don-dato.git
cd don-dato
```

Y levanta **una** de las dos demos. Con datos reales, el Censo 2024:

```bash
docker compose -f demo/censo.yml up -d
```

Con datos ficticios, la frutícola:

```bash
docker compose -f demo/fruticola.yml up -d
```

La primera vez el comando se queda esperando mientras descarga y prepara todo. Para ver el avance, abre otra terminal en
la misma carpeta (cambia `censo` por `fruticola` si elegiste esa; lo mismo en el resto de esta guía):

```bash
docker compose -f demo/censo.yml logs -f datos
```

Cuando el primer comando termina, abre **http://localhost:3000**.

### Censo 2024

Entra con `visita@censo.test`, clave `demo-censo`, y prueba con:

- *¿Cuántas personas viven en la comuna de Temuco?*
- *¿Qué porcentaje de los hogares tiene jefatura femenina en la Región de Los Lagos?*
- *¿Cuáles son las 10 comunas con mayor promedio de edad?*
- *¿Cuándo se considera que una vivienda tiene hacinamiento?* (responde con los documentos del INE)

Los datos se descargan del INE la primera vez (unos 480 MB) y, al cargarlos, se comparan con las cifras oficiales. Son del
[INE, Censo de Población y Vivienda 2024](https://censo2024.ine.gob.cl), con licencia
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/deed.es). Vienen sin nombres ni RUT, y
[sus términos de uso](https://www.ine.gob.cl/terminos-de-uso-y-licencia-de-datos-abiertos) **prohíben intentar identificar a
las personas**. Las respuestas las calcula este sistema, no el INE.

### Frutícola

| Usuario | Clave | Ve |
|---|---|---|
| `gerencia@lasvertientes.test` | `demo-gerencia` | todo |
| `comercial@lasvertientes.test` | `demo-comercial` | clientes, embarques, ventas y liquidaciones |
| `campo@lasvertientes.test` | `demo-campo` | cuarteles, cosecha y costos |
| `calidad@lasvertientes.test` | `demo-calidad` | packing y control de calidad |
| `administracion@lasvertientes.test` | `demo-administracion` | personal, pagos a trato y costos |

Prueba con:

- *¿Cuántos kilos de cereza se cosecharon en la temporada 2025-26?*
- *¿Cuál fue el retorno FOB por caja de cereza en China en cada temporada?* (con gerencia, y después con campo, que no
  tiene acceso)
- *¿A qué temperatura y en cuánto tiempo hay que enfriar la cereza después de cosecharla?*

## Cambiar de demo

Levanta la otra: reemplaza a la que esté corriendo, sin borrar sus datos ni sus conversaciones. La primera vez prepara los
datos, pero no vuelve a descargar los modelos. Después, cambiar toma alrededor de un minuto.

## Sin instalar Ollama

Ollama también puede correr dentro de Docker, pero **sin tarjeta de video**: cada respuesta tarda entre 1 y 6
minutos. Docker necesita al menos 14 GB de memoria, así que conviene un equipo con 24 GB o más. En Windows, Docker usa por
omisión la mitad de la RAM; se cambia con `memory=14GB` en el archivo `.wslconfig` de tu carpeta de usuario.

```bash
docker compose -f demo/censo.yml --profile ollama up -d
```

## En Linux

Con Debian o Ubuntu conviene [`instalar.sh`](../README.md#instalarlo-en-un-equipo-linux), que configura Ollama por ti. Si
prefieres esta demo, Ollama tiene que aceptar conexiones desde Docker, y por omisión solo escucha en el propio equipo. Para
no abrirlo a la red, lo más simple es usar `--profile ollama`.

## Si algo falla

| Qué pasa | Qué hacer |
|---|---|
| `datos` termina con error | `docker compose -f demo/censo.yml logs datos` dice qué faltó. Corrígelo y repite el `up -d`: lo ya descargado se conserva |
| «No encontré Ollama» | Abre la aplicación Ollama y repite el `up -d` |
| El puerto 3000 está ocupado | Cambia `WEBUI_PORT` en `demo/comun.env` |
| Actualizaste el proyecto con `git pull` | Agrega `--build`: `docker compose -f demo/censo.yml up -d --build` |
| Responde muy lento | `ollama ps` muestra si el modelo quedó en la tarjeta de video (GPU) o en el procesador (CPU) |

## Apagar y borrar

```bash
docker compose -f demo/censo.yml --profile ollama stop
```

Con `up -d` vuelve a partir, sin descargar de nuevo. Para borrar una demo y sus datos:

```bash
docker compose -f demo/censo.yml --profile ollama down -v --rmi local
```

También borra los modelos de apoyo que comparten las dos. Si preparaste ambas, repítelo con `demo/fruticola.yml`.

Los modelos de Ollama instalados en tu equipo se borran aparte: `ollama rm don-dato qwen3.5:9b bge-m3`.

## Qué cambia respecto de la instalación completa

Es el mismo sistema (`docker-compose.yml`) con los cambios de [`ajustes.yml`](ajustes.yml): claves fijas, menos memoria
para la base, sin respaldos diarios y sin acceso a la base desde el equipo. Los permisos por área, el enmascarado de datos
personales y la red cerrada del chat y del asistente son los mismos.
