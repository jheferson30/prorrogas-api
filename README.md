# Prórrogas de contrato · API local (Python + PostgreSQL)

Misma app de antes, pero corriendo en tu computador:

- **Generar prórroga**: llenas los datos y descargas los 3 Word (cláusula adicional, preaviso y otro sí) en un .zip, o cada uno por separado.
- **Alertas**: contratos en seguimiento con la fecha de entregar el preaviso (35 días antes del vencimiento) y la de firmar la cláusula (día siguiente al vencimiento).
- **Zonas y centros médicos**: la lista que decide qué centro médico sale en el preaviso. Se edita en pantalla o se pega desde Excel/CSV.

Todo se guarda en PostgreSQL. La API solo escucha en `127.0.0.1` (únicamente tu equipo) y no tiene usuarios ni contraseña, así que no la expongas a la red.

## 1. Requisitos

- Python 3.10 o superior
- PostgreSQL 14 o superior (o Docker)

## 2. Base de datos

**Opción A, todo en Docker** (API + PostgreSQL, la más simple):

```bash
docker compose up -d --build
```

Abre **http://127.0.0.1:8000**. Para detener todo: `docker compose down`
(los datos quedan en el volumen `prorrogas_pg`; con `down -v` también se borran).

Otras tareas útiles:

```bash
docker compose logs -f api        # ver el arranque de la API
docker compose up -d db           # levantar solo la base de datos
docker compose run --rm api python -m app.alertas_cli --dias 60   # alertas por consola
```

**Opción B, solo la base de datos en Docker** y la API en tu equipo:

```bash
docker compose up -d db
```

El puerto publicado en tu equipo es el **15432** (el 5432 suele estar reservado en
Windows). Conecta la API local con
`DATABASE_URL=postgresql://postgres:postgres@localhost:15432/prorrogas`, o cambia
el puerto con `DB_PORT` en el `.env`.

**Opción C, PostgreSQL instalado en el equipo:**

```bash
createdb -U postgres prorrogas
```

Las tablas se crean solas al arrancar la API (`schema.sql`).

## 3. Instalar y arrancar (sin Docker)

```bash
python -m venv .venv
# Linux/macOS:  source .venv/bin/activate
# Windows:      .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env        # Windows: copy .env.example .env
# edita .env si tu usuario/clave de PostgreSQL no son postgres/postgres

python run.py
```

Abre **http://127.0.0.1:8000**

## 4. Qué trae

```
run.py                 arranca el servidor
schema.sql             tablas: zonas, seguimiento, prorrogas (historial)
app/main.py            rutas de la API
app/docs.py            fechas y llenado de los .docx
app/alertas.py         reglas de las alertas
app/repo.py            acceso a PostgreSQL
app/importar.py        lee la base de contratos desde Excel (.xlsx) o CSV
app/templates/*.docx   las 3 plantillas con marcadores {{NOMBRE}}, {{FECHA_VENC}}…
app/static/index.html  la pantalla
app/alertas_cli.py     alertas por consola (para programarlas)
tests/                 pruebas de la lógica
scripts/smoke_test.py  prueba de la API ya encendida
```

### Endpoints

| Método | Ruta | Para qué |
|---|---|---|
| GET | `/api/salud` | Revisa que la API y la base respondan |
| GET / PUT | `/api/zonas` | Lista de zonas; PUT reemplaza toda la lista |
| GET / POST | `/api/seguimiento` | Contratos en seguimiento; POST crea o actualiza por cédula |
| POST | `/api/seguimiento/importar?archivo=base.xlsx` | Carga masiva: el cuerpo es el archivo Excel (.xlsx) o CSV con la base de contratos |
| PATCH | `/api/seguimiento/{cedula}/preaviso` | `{"entregado": true}` |
| DELETE | `/api/seguimiento/{cedula}` | Quita un contrato del seguimiento |
| GET | `/api/alertas?dias=90` | Alertas ya calculadas (`&hoy=AAAA-MM-DD` para simular otra fecha) |
| POST | `/api/documentos/{renov\|preaviso\|trabajador\|zip}` | Genera el Word o el .zip; con `registrar: true` deja el contrato en Alertas |

Ejemplo:

```bash
curl -X POST http://127.0.0.1:8000/api/documentos/zip -H "Content-Type: application/json" \
  -d '{"nombre":"Juan Pérez","cedula":"1000000001","zona":"Girardot","meses":6,"vence_actual":"2026-10-28"}' \
  -o prorroga.zip
```

Si mandas solo `vence_actual` y `meses`, el servidor calcula inicio, nuevo vencimiento, fecha del preaviso y fecha de firma.

## 5. Cambiar los documentos

Las plantillas están en `app/templates/`. Ábrelas en Word, cambia el texto fijo y deja los marcadores `{{…}}` tal cual (si los reescribes, escríbelos de corrido, sin cambiar el formato a mitad). Marcadores disponibles: `NOMBRE, CEDULA, NUM_CONTRATO, CIUDAD, FECHA_PREAVISO, FECHA_VENC, CENTRO, DIRECCION, HORARIO, FECHA_PRORROGA, DURACION, FECHA_NUEVA_VENC, DIA_CONTRATO, MES_CONTRATO, ANIO_CONTRATO, DIA_FIRMA, MES_FIRMA, ANIO_FIRMA`.

## 6. Alertas por consola o programadas

```bash
python -m app.alertas_cli --dias 60
```

Imprime las alertas y termina con código 1 si hay algo urgente. Puedes programarlo con `cron` (Linux/macOS) o el Programador de tareas (Windows) para que corra cada mañana.

## 7. Cargar la base de contratos desde Excel

En la pantalla **Alertas** está la sección «Cargar base de contratos desde Excel o CSV».
Sube el archivo (o pega las filas copiadas de Excel) con todos los contratos y quedan
en el seguimiento. Cada fila es una persona, con estas columnas en este orden:

| # | Columna | Obligatoria | Formato |
|---|---|---|---|
| 1 | Cédula | sí | solo números; los puntos se quitan solos |
| 2 | Nombre completo | sí | texto |
| 3 | Zona | no | debe existir en «Zonas y centros médicos» para el preaviso |
| 4 | Fecha en que vence el contrato | sí | AAAA-MM-DD o DD/MM/AAAA |
| 5 | Preaviso entregado | no | SÍ/NO (vacío cuenta como NO) |

Si la primera fila del archivo trae encabezados (Cédula, Nombre, Zona, Vence…), el
orden de las columnas da igual. Si una cédula ya estaba en seguimiento, se actualiza con
los datos nuevos; las filas con errores se reportan una por una y no detienen el resto.
También hay botón para exportar el seguimiento actual como CSV con esas mismas columnas.

## 8. Pruebas

```bash
pip install pytest
python -m pytest -q                      # lógica de fechas, documentos y alertas
python scripts/smoke_test.py             # con la API encendida
```

Para probar la pantalla sin PostgreSQL: `PRORROGAS_BACKEND=memory python run.py` (modo demostración, los datos se pierden al apagar).

## Variables de entorno (`.env`)

| Variable | Valor por defecto |
|---|---|
| `DATABASE_URL` | `postgresql://postgres:postgres@localhost:5432/prorrogas` |
| `PREAVISO_DIAS` | `35` |
| `CIUDAD_DEFECTO` | `Girardot` |
| `HOST` / `PORT` | `127.0.0.1` / `8000` |
