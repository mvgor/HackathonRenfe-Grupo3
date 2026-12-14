# Renfe Contigo · CRM beta

Prototipo del Grupo 3 para el hackathon de Renfe (reto 3: accesibilidad e inclusión digital).
Un CRM web que acompaña el viaje de un pasajero con necesidades de asistencia: da de alta la
reserva, sigue el tren con datos ferroviarios y genera avisos para un agente de voz.

> **Prototipo con datos sintéticos.** No es un servicio oficial de Renfe, no hace llamadas
> reales y en modo demo no consulta ninguna fuente externa. Los recortes respecto a la
> especificación están en [docs/adr/0001-recortes-beta-rapida.md](docs/adr/0001-recortes-beta-rapida.md).

## Arranque

Requiere Python 3.12 o superior.

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"      # Windows
# .venv/bin/pip install -e ".[dev]"        # Linux / macOS
.venv/Scripts/uvicorn app.main:app
```

Abre http://127.0.0.1:8000. En el primer arranque se crean un usuario `demo` con contraseña
aleatoria y un token de servicio para el agente; ambos quedan en `var/demo_login.txt` (`var/live_login.txt` en modo live)
(carpeta ignorada por git).

## La demo en cinco minutos

1. Entra con el usuario `demo`.
2. En **Inicio**, panel **Demo**, pulsa *Avanzar 15 min* varias veces (o *Hasta el final*).
   El reloj virtual recorre el guion DEMO-01 de 08:00 a 11:50.
3. Abre el viaje en **Viajes**: reserva, situación dinámica con fuente y vigencia de cada
   dato, avisos de accesibilidad y línea temporal.
4. En **Comunicaciones** están los avisos simulados al agente y su resultado.
5. *Reiniciar demo* devuelve todo al estado inicial.

Qué ocurre en el guion: alta de la reserva (y reimportación sin duplicar), retraso de
+12 min, vía 4, cambio urgente a vía 6, un replay antiguo que se ignora, dos avisos de
accesibilidad (uno de ámbito incierto y otro confirmado), caída y recuperación del tablero
de Adif sin avisos duplicados, tren en ruta, llegada y cierre del acompañamiento.

## Estructura

| Carpeta | Contenido |
|---|---|
| `app/domain`, `app/db` | Enums, contratos entre módulos y modelo de datos |
| `app/ingestion`, `app/catalog`, `app/matching` | Alta `booking.v1`, catálogo GTFS y emparejamiento con el tren |
| `app/connectors` | Adaptadores de fuentes (Renfe GTFS-RT, tablero Adif) |
| `app/engine`, `app/integrations` | Hechos con caducidad, eventos, outbox y voz simulada |
| `app/demo` | Guion DEMO-01 y reloj virtual |
| `app/api`, `app/web` | API v1 y la interfaz web |
| `docs/SDD.md` | Especificación completa |

API: documentación interactiva en `/docs`. El agente se autentica con
`Authorization: Bearer <token de servicio>`.

## Modo live

Datos reales de Renfe (GTFS AV/LD, posiciones, horarios en tiempo real y avisos) con los
10 viajes ficticios de `data/seed/ave_2026-12-14.json`. Base de datos propia
(`var/live.db`), separada de la demo. Las comunicaciones siguen siendo simuladas.

```bash
cp live.env.example live.env
uvicorn app.main:app --env-file live.env
```

Al arrancar: descarga (o reutiliza, caché de 24 h en `var/cache/gtfs.zip`) el GTFS, crea
las estaciones, carga el seed por `ingest_booking` y lanza un sondeo cada
`TRIP_UPDATE_POLL_SECONDS` (mín. 30 s), una petición por feed y solo si hay viajes dentro
de su ventana (24 h antes de la salida a 30 min tras la llegada). Las vías llegarán por un
canal autorizado con Adif (fase 2): hasta entonces se muestran como «Pendiente de integración con Adif»
y nunca se inventan.
Cargar el seed a mano: `python -m app.seed [ruta.json]` (idempotente).

## Pruebas

```bash
.venv/Scripts/pytest
```

Hay una prueba de humo por módulo. El guion completo se ha comprobado a mano desde la web.

## Estado

| Parte | Estado |
|---|---|
| Demo DEMO-01 con datos sintéticos | Funciona |
| Fuentes reales de Renfe (GTFS, posiciones, horarios, avisos) | Modo live activo y probado contra la red |
| Vías y andenes (Adif) | Fase 2: pendiente de un canal autorizado con Adif. Probado con datos de ejemplo en la demo |
| Llamadas reales (TALKINGbits) | Fuera de la beta; el backend las rechaza |

## Marca

La interfaz usa el logotipo y el isotipo de la nueva identidad de Renfe, tomados de
Wikimedia Commons, y el morado corporativo `#5B064B`. Origen, licencia y fuentes de cada
archivo están en [app/web/static/brand/README.md](app/web/static/brand/README.md). El
logotipo y la marca son propiedad de Renfe; aquí se usan en un prototipo de hackathon.

Datos de Renfe bajo licencia CC BY 4.0 cuando se usen las fuentes reales.
