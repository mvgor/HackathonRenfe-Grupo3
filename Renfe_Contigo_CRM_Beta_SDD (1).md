# RENFE CONTIGO | CRM Beta
## SDD: Spec-Driven Development / Software Design Document

**Versión:** 1.0 · **Fecha:** 14/12/2026 · **Estado:** especificación inicial para implementación, no software construido.  
**Destinatario:** agente desarrollador con acceso a GitHub.  
**Producto:** Renfe Contigo, reto 3: accesibilidad e inclusión digital.  
**Objetivo:** beta demostrable del CRM y su motor de información, preparada para integrar Hermes y BTS/TALKINGbits.

> Este documento es la fuente de verdad inicial. Los requisitos MUST son obligatorios; SHOULD son recomendados; MAY son opcionales. Toda desviación debe documentarse en una ADR y no puede rebajar una condición de seguridad. Las decisiones técnicas aquí propuestas no equivalen a decisiones aprobadas por Renfe o Adif.

## 0. Orden de ejecución para el agente

1. Inspecciona los repositorios GitHub a los que tienes acceso. Si existe un repositorio dedicado al CRM autorizado, reutilízalo sin sobrescribir trabajo. Si no existe y tienes permiso de creación, crea `renfe-contigo-crm` **privado**. No inventes organización, URL, credenciales ni permisos. Si no hay escritura autorizada, documenta el bloqueo y entrega un parche/plan; no uses un repositorio público.
2. Guarda esta especificación como `docs/SDD.md`, crea `AGENTS.md` con las reglas de ejecución de esta sección, y abre un issue por checkpoint. Registra el alcance, el SHA de partida y las decisiones técnicas en `docs/adr/`.
3. Trabaja por ramas `feat/crm-XX-...` y PR pequeños; cada PR debe contener requisitos, implementación, pruebas y evidencia reproducible. Usa commits descriptivos. Conserva en GitHub código, documentación, migraciones y fixtures sintéticos. Se permite un checkout efímero en el entorno de ejecución, pero no depender de archivos persistentes en el equipo de Enrique.
4. Ejecuta los checkpoints en orden de dependencias. Se puede avanzar con adaptadores simulados cuando una fuente esté bloqueada, pero **nunca** marcar un conector real como verificado sin evidencia. No cerrar checkpoints por mera existencia de código. Registrar PASS, FAIL, BLOCKED o NOT RUN con comando, fecha y resultado.
5. No accedas a correo real, tokens de telefonía, datos de pasajeros ni generes llamadas reales en esta beta sin autorización independiente. No extraigas datos de Adif a escala sin validar condiciones de acceso. No uses técnicas para eludir controles de acceso.
6. Entrega al propietario enlaces reales a repositorio, PR, tag y CI, y si hay entorno de ejecución autorizado, URL de demo. Si no tienes plataforma de despliegue, entrega instrucciones reproducibles; no afirmes que la demo está alojada.

**Principio operativo:** GitHub es el sistema de registro y colaboración, no una base de datos de viajeros ni un servidor de polling. GitHub Actions ejecuta CI y pruebas acotadas; no se usa para consultar feeds cada 15 segundos. El runtime y la persistencia se desplegarán fuera de GitHub cuando se confirme alojamiento.

## 1. Visión, alcance y límites

El CRM crea un gemelo operativo del viaje de un pasajero a partir de información privada de reserva y datos ferroviarios públicos. Tiene exactamente tres entidades de negocio visibles: **Viajero**, **Viaje** y **Comunicación**. Los catálogos y registros técnicos son auxiliares, no nuevos módulos de negocio. Un viajero puede tener múltiples viajes y cada viaje múltiples comunicaciones. La beta permite alta de datos sintéticos, seguimiento ferroviario, visualización de fuentes y eventos, e intercambio de contexto con un agente simulado o Hermes autorizado.

### 1.1 En alcance
- Alta manual y mediante importación de email estructurado sintético o payload JSON; revisión humana de datos ambiguos.
- Viajes directos nacionales Renfe de alta velocidad, inicialmente AVE. Diseño compatible con LD/MD y futuras extensiones; sin dar por validada su cobertura completa.
- Catálogo de estaciones y horarios GTFS; feeds de posiciones y actualizaciones; consulta selectiva de información de estaciones y vías Adif; alertas de accesibilidad con cobertura explícita.
- CRM web en castellano, operaciones de lectura/edición controladas, búsqueda, filtros, línea temporal, estados de fuentes, modo demo reproducible y modo live controlado.
- Motor de correlación, polling compartido, versionado de hechos, detección de eventos y comunicaciones agente-CRM.
- API interna versionada, adaptador de voz simulado y contrato de integración para Hermes/TALKINGbits.
- Pruebas automáticas, CI, despliegue reproducible y documentación.

### 1.2 Fuera de alcance de la beta
- Reservar/modificar billetes, solicitar o confirmar asistencia en nombre del viajero, acceder a sistemas privados Renfe/Adif, localizar físicamente al pasajero, navegación autónoma por andenes, compra de servicios.
- Llamadas automáticas reales, grabación de conversaciones reales, branded calls, telefonía entrante, sincronización de buzones reales, autenticación de webhooks de BTS no documentada.
- Transbordos/multitramos operativos, múltiples operadores, alta disponibilidad de producción, SLA contractual, cumplimiento RGPD o certificación de accesibilidad declarados como logrados.

### 1.3 Requisitos de seguridad de producto
- Ausencia de dato ≠ ausencia de incidencia. Una posición del tren no demuestra ubicación del pasajero. Llegada del tren ≠ desembarque del pasajero. Disponibilidad de asistencia ≠ reserva confirmada. Vía ≠ andén físico.
- No inventar vías, nombres de asistentes, rutas alternativas, tiempos o estado de accesibilidad. No recomendar a una persona invidente caminar por una ruta cuya seguridad no está confirmada.
- Los datos de reserva, los hechos observados, las inferencias y las declaraciones del viajero se distinguen en API y UI. Mostrar fuente, vigencia y cobertura. Los avisos deben basarse en hechos trazables y vigentes.
- Ante conflictos o caducidad: suspender afirmaciones automáticas sensibles, mantener histórico, exponer incertidumbre y proponer confirmar con personal oficial. El operador puede revisar y resolver con evidencia.

## 2. Arquitectura de referencia

```mermaid
flowchart TD
  E[Email sintético / alta manual] --> I[Ingestión y validación]
  R[Renfe GTFS / GTFS-RT] --> C[Conectores]
  A[Adif estaciones / vías / asistencia] --> C
  C --> N[Normalización y resolución de identidad ferroviaria]
  I --> D[(PostgreSQL)]
  N --> D
  D --> V[Proyección del viaje]
  V --> O[Motor de eventos / outbox]
  O --> D
  D <--> API[FastAPI v1]
  API <--> UI[CRM web]
  API <--> H[Hermes o simulador]
  H <--> T[Adaptador TALKINGbits: mock por defecto]
```

**Stack propuesto para beta:** Python 3.12, FastAPI + Pydantic v2, SQLAlchemy 2 + Alembic, PostgreSQL 16 o versión soportada equivalente, HTTPX, BeautifulSoup/lxml, Playwright opcional únicamente si se necesita y está permitido. Scheduler en proceso worker independiente (APScheduler o bucle asíncrono equivalente con lease en PostgreSQL). UI con Jinja2 + HTMX + CSS y JS mínimo para reducir complejidad; no se exige SPA. Pytest, Ruff, mypy en módulos críticos, Playwright para E2E UI si está disponible. Docker Compose para reproducción en cualquier runner, no obligación de alojar en el ordenador del usuario. Fijar dependencias en lockfile y registrar versiones finales en ADR. No usar LLM para polling, comparación o matching; clasificación de texto libre opcional, con salida estructurada y evidencia, desactivada por defecto.

**Procesos:** `web` (UI/API), `worker` (ingesta y eventos), `db` (persistencia). Un solo scheduler activo por entorno mediante lease/advisory lock; no arrancar scheduler dentro de cada worker HTTP. Las transacciones de proyección y outbox son atómicas. La UI nunca invoca directamente feeds ni ve secretos. API y worker comparten capa de dominio. El runtime live requiere salida HTTPS, almacenamiento persistente, autenticación y secretos gestionados. El adaptador de voz no forma parte del túnel de datos ferroviarios: la conectividad BTS existente se conserva como frontera independiente, sin copiar credenciales al CRM.

## 3. Requisitos funcionales trazables

| ID | Requisito MUST | Aceptación resumida |
|---|---|---|
| FR-01 | Alta y edición de viajero | UUID, validación, auditoría, sin duplicado por import repetido |
| FR-02 | Alta de viaje manual y por email estructurado | Reserva original inmutable, validación fecha/estaciones/teléfono |
| FR-03 | Import GTFS estático versionado | Calendario, excepciones, paradas, horas >24h y rollback de import inválido |
| FR-04 | Ingesta Renfe posiciones | Parseo real + fixture, identidad y caducidad correctas |
| FR-05 | Ingesta Renfe actualizaciones | ETD/ETA por parada, delay firmado y estado explícito |
| FR-06 | Ingesta alertas | Evidencia original y ámbito; cobertura desconocida visible |
| FR-07 | Adif estaciones, vías, asistencia | Adaptador fixture + prueba real acotada si permitida; fallo visible |
| FR-08 | Correlación conservadora | Match único; ambiguos a revisión; nunca concatenación ciega de tripId |
| FR-09 | Estado dinámico y procedencia | Snapshot versionado, campos nulos explícitos, histórico |
| FR-10 | Polling compartido | Peticiones por feed/estación, no por pasajero; backoff y lease |
| FR-11 | Motor de eventos | Idempotencia, deduplicación, prioridades, outbox durable |
| FR-12 | Comunicación agente-CRM | Consulta contexto, registro de interacción, actualización con validación |
| FR-13 | CRM gráfico | Tres entidades, navegación, filtros, línea temporal, estado fuentes |
| FR-14 | Modos demo y live aislados | Demo sin red externa, reloj virtual, datos sintéticos y distintivo visible |
| FR-15 | Seguridad y privacidad | Auth/RBAC, secreto fuera de Git, logs redactados, borrado controlado |
| FR-16 | Entrega GitHub | CI verde, PRs, docs, tag, instrucciones reproducibles |

## 4. Inventario de fuentes y contratos de extracción

Las fichas oficiales se revisaron el 14/12/2026. Las frecuencias publicadas son descriptivas, no SLA ni autorización de polling. URLs configurables en el servidor mediante allowlist. No usar endpoints inventados; resolver recursos desde el catálogo si cambian y revisar cambios de dominio.

| ID | Fuente oficial | Formato / cadencia publicada | Uso / estado |
|---|---|---|---|
| R01 | https://data.renfe.com/dataset/horarios-de-alta-velocidad-larga-distancia-y-media-distancia | GTFS ZIP; refresh propuesto 24h | Catálogo de servicios, paradas y calendarios; enlace localizado, descarga no verificada en esta sesión |
| R02 | https://data.renfe.com/dataset/posicion-vehiculos-av-ld-md | JSON / PB, 15s | Posición GPS y estado; JSON accesible durante investigación |
| R03 | https://data.renfe.com/dataset/horarios-viaje-alta-velocidad-larga-media-distancia | JSON / PB, 30s según descripción | Horarios dinámicos; ficha verificada, revalidar payload |
| R04 | https://data.renfe.com/dataset/incidencias-avisos | JSON / PB, 20s | Alertas **Cercanías**, no cobertura AVE garantizada; JSON accesible |
| R05 | https://data.renfe.com/dataset/estaciones-listado-completo | CSV/XLSX; semanal propuesto | Catálogo general; ficha verificada |
| R06 | https://data.renfe.com/dataset/listado-estaciones-de-alta-velocidad-larga-distancia-y-media-distancia | CSV/XLSX; semanal propuesto | Catálogo específico AV/LD/MD; ficha verificada |
| A01 | https://www.adif.es/viajeros/estaciones | Web; cadencia adaptativa propuesta | Llegadas, salidas, vías por estación; interfaz pública, automatización por validar |
| A02 | https://www.adif.es/w/74200-huesca | Web, ejemplo estación | Servicios, instalaciones, horarios y tablas; plantilla variable |
| A03 | https://www.adif.es/viajeros/accesibilidad-estaciones | Web; semanal propuesto | Modalidad de asistencia Acerca; no reserva individual |

Recursos iniciales:
```text
RENFE_STATIC_URL=https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip
RENFE_POSITIONS_URL=https://gtfsrt.renfe.com/vehicle_positions_LD.json
RENFE_UPDATES_URL=https://gtfsrt.renfe.com/trip_updates_LD.json
RENFE_ALERTS_URL=https://gtfsrt.renfe.com/alerts.json
```

R03 tiene discrepancia en metadatos de catálogo (20 s en un campo frente a 30 s en descripción). Adoptar 30 s como objetivo inicial de máxima frecuencia; medir timestamp real y ajustar conservadoramente. Licencia CC BY 4.0 en fichas Renfe anteriores: mantener atribución, enlace a licencia, indicación de transformaciones y fecha. No asumir licencia equivalente para Adif. Consultar condiciones, robots y permisos aplicables antes de automatizar A01-A03; si no es viable, registrar BLOCKED, usar fixture sintético y dejar interfaz de adaptador para canal autorizado.

### 4.1 R01/R05/R06: GTFS estático y catálogo

Descargar ZIP con límites de tamaño y timeout; rechazar zip slip, symlinks, expansión anómala y contenido no esperado. Leer `agency.txt`, `stops.txt`, `routes.txt`, `trips.txt`, `stop_times.txt`, `calendar.txt` y/o `calendar_dates.txt`, `feed_info.txt` si existe. CSV UTF-8/BOM y dialecto verificado. Mantener identificadores como texto (ceros iniciales). Validar claves, referencias y secuencias; no asumir que route_id o trip_short_name contienen número de tren hasta inspeccionar el recurso. Versionar por SHA256 y fecha; importar en staging y promover atómicamente solo si es válido. Conservar última versión válida si falla.

Campos canónicos: `station_id`, `name`, `aliases`, `lat`, `lon`, `gtfs_stop_ids`, `adif_station_code`, `adif_url`, `mapping_status`, `source_version`; servicio: `service_date`, `operator`, `commercial_train_number`, `gtfs_trip_id`, `route_id`, `service_id`, lista ordenada de `stop_sequence`, `stop_id`, `arrival_local`, `departure_local`. Resolver servicio con calendario y excepciones. Interpretar GTFS >24:00:00 como continuación del día de servicio con la semántica GTFS y zona del operador; almacenar UTC y fecha local. Tests de medianoche y cambios de hora.

### 4.2 R02: posición

Leer `header.timestamp`, `entity[].id`, `vehicle.trip.tripId/startDate/startTime` si disponibles, `vehicle.vehicle.id/label`, `vehicle.position.latitude/longitude`, `vehicle.currentStatus`, `vehicle.stopId/currentStopSequence`, `vehicle.timestamp`. Aceptar variantes JSON verificadas en adapter (camelCase / snake_case solo si detectadas), opcionales nulos, enteros de timestamp como string, campos desconocidos ignorados con métrica. No convertir ausencia en 0. Validar rango lat/lon. `IN_TRANSIT_TO`, `INCOMING_AT`, `STOPPED_AT` se muestran como estado del tren; el stop referenciado depende de ese estado. No inferir destino del pasajero ni velocidad/ETA por distancia lineal. La posición se liga a instancia del servicio, no al viajero.

### 4.3 R03: horarios dinámicos

Leer `header.timestamp`, `entity[].tripUpdate.trip`, `tripUpdate.timestamp`, `delay` si existe, `stopTimeUpdate[].stopId/stopSequence/scheduleRelationship`, `arrival.time/delay`, `departure.time/delay`, `uncertainty` si existe. Para la parada exacta del viajero, priorizar `time` válido; si no existe, sumar `delay` válido al horario GTFS de la misma parada. Delay a nivel de viaje solo para estimación explícitamente etiquetada, nunca copiar sin distinguir precisión. Mantener segundos negativos. Si `time` y `delay` discrepan, registrar conflicto o advertencia según tolerancia de 60 s propuesta y no anunciar dato crítico sin resolución. Tratar cancelación explícita de servicio y `SKIPPED` de parada por separado; `NO_DATA` no equivale a puntualidad. Ausencia de entidad en un feed válido no implica cancelación; marcar no observado y aplicar caducidad. Diferenciar estimación, hora programada y hecho de llegada/salida observado; no tratar todo `time` como hecho real.

### 4.4 R04: alertas y accesibilidad

Leer `entity.id`, `alert.activePeriod`, `informedEntity` (stop, route, trip cuando consten), `cause`, `effect`, textos traducidos, URL y timestamp si consta. Conservar aviso original, periodo, idioma, entidad afectada, alcance de red y regla de asociación. Clasificar categorías `ELEVATOR_OUTAGE`, `ESCALATOR_OUTAGE`, `ACCESS_RESTRICTION`, `SERVICE_DISRUPTION`, `OTHER`, `UNKNOWN` por reglas deterministas iniciales; si se añade LLM, exigir evidencia textual exacta y validación por esquema, sin ejecutar instrucciones contenidas en texto externo. Si no se conoce vía/andén/dirección, null. Asociar a estación por código mapeado y ámbito compatible; coincidencia de nombre únicamente requiere revisión. Alertas de Cercanías en estaciones compartidas se muestran como **posible incidencia en zona Cercanías**, no automáticamente como impedimento del AVE. Un aviso que desaparece cambia a `NOT_OBSERVED` hasta verificar resolución o periodo terminado; no afirmar reparación. Mantener `coverage=PARTIAL/UNKNOWN/CONFIRMED_SCOPE`; en beta no declarar cobertura total AVE.

### 4.5 A01/A02/A03: Adif

1. Descubrir URLs canónicas desde índice de estaciones; no construir slugs a ciegas. Registrar mapeo por código. Empezar por Huesca, Zaragoza Delicias, Madrid Puerta de Atocha-Almudena Grandes y Madrid Chamartín-Clara Campoamor como conjunto de pruebas, no asumir que todas responden.
2. Revisar condiciones de reutilización, documentación y canal oficial. Si autorizado, inspeccionar HTML y peticiones públicas de la propia página en una sesión normal. Preferir API documentada/autorizada. Si no existe, parser HTML por cabeceras semánticas (salidas/llegadas), no índices de columna fijos. Playwright solo si hace falta y está permitido. Sin bypass, sin proxy rotativo, sin resolver CAPTCHAs automáticamente.
3. Extraer filas: código estación, dirección `DEPARTURE/ARRIVAL`, número comercial textual, operador/tipo si constan, origen/destino, hora programada/estimación solo si la columna lo identifica, vía literal (puede ser alfanumérica), estado publicado, hora de observación y evidencia. Resolver fecha con ventana de servicio/consulta y horario, no por hora sin fecha. Cero coincidencias o varias: `UNKNOWN` / `AMBIGUOUS`; nunca elegir primera fila. Distinguir vacío, guion, no publicado, tabla vacía válida, error de plantilla y respuesta bloqueada.
4. A02: extraer servicios de estación, dirección, horario, instalaciones adaptadas y texto original cuando exista. No inferir funcionamiento en tiempo real de una instalación listada.
5. A03: importar modalidad `IMMEDIATE`, `ADVANCE_BOOKING`, `UNKNOWN`, condiciones y punto de encuentro oficial solo si publicado. No confundir reglas genéricas con confirmación individual. Cualquier excepción (p. ej. Chamartín) se conserva como condición de la fuente, no se hardcodea sin revisar.
6. Para cada estación, guardar fixtures sintéticos de tabla normal, vía no publicada, cambio de vía, tren duplicado, HTML roto y ausencia de tabla. Un parser fallido no sobrescribe la última observación válida; esta caduca.

### 4.6 Contrato genérico de adaptadores

```python
class SourceAdapter(Protocol):
    async def fetch(self, scope: SourceScope) -> FetchResult: ...
    def normalize(self, result: FetchResult) -> NormalizedBatch: ...
```

`FetchResult`: source_id, scope, request_id, http_status, fetched_at UTC, source_timestamp nullable, payload_sha256, status `OK/NOT_MODIFIED/EMPTY_VALID/ERROR/BLOCKED`, error_code, retry_after. `NormalizedBatch`: observaciones válidas, registros rechazados, schema_version, completeness `FULL/DIFFERENTIAL/UNKNOWN`, warnings. No sustituir snapshot completo por feed diferencial sin implementar su semántica; si no se soporta, bloquear actualización y registrar. Limitar tamaños, redirecciones a allowlist, timeouts, reintentos y memoria. Mantener evidencia mínima y sanitizada; no almacenar credenciales ni cuerpos de correo real en logs.

## 5. Modelo de datos y persistencia

Nombres internos en inglés, interfaz y documentación de usuario en castellano. UUID para entidades, UTC `timestamptz` para instantes, `date` para día de servicio, `text` para identificadores comerciales, enums validados, `jsonb` únicamente para extensiones o snapshots versionados. `created_at`, `updated_at`, `version` entero para control optimista en entidades editables. Entidades y relaciones con FKs. Todos los ejemplos siguientes son sintéticos.

### 5.1 Viajero (`travelers`)

| Campo | Tipo | Obligación / significado |
|---|---|---|
| id | UUID PK | Generado CRM |
| external_ref | text nullable | Identificador autorizado de pasajero; único por emisor cuando exista |
| first_name, last_name | text | Nombre obligatorio; apellidos según datos recibidos |
| phone_e164 | text nullable | Obligatorio para comunicación telefónica futura; validar E.164 |
| email | text nullable | No obligatorio si hay teléfono |
| preferred_language | text | BCP 47, defecto es-ES |
| accessibility_preferences | jsonb | Preferencias funcionales mínimas, no diagnóstico médico; default vacío |
| speech_preferences | jsonb | pace, repeat_critical_details, spell_seat, preferred_voice opcional |
| notification_preferences | jsonb | canales, antelación, horarios, umbral de retraso |
| service_status | enum | ACTIVE, PAUSED, ARCHIVED |
| contact_permission | enum | UNKNOWN, ALLOWED, WITHDRAWN |
| permission_evidence_ref | text nullable | Evidencia y fecha por separado; no asumir permiso por importar reserva |
| contact_permission_at | timestamptz nullable | Instante de evidencia |
| processing_basis_ref | text nullable | Referencia a decisión jurídica; no imponer consentimiento como única base |
| created_at, updated_at, version | comunes | Auditoría |

Preferencias estructuradas permitidas: `visual_assistance_requested`, `needs_station_guidance`, `repeat_critical_details`, `speech_pace=slow/normal`, `spell_seat=true/false`, `reminder_minutes` configurable. No identificar automáticamente discapacidad a partir de voz, nombre o comportamiento. No unir viajeros solo por teléfono/email o nombre: pueden compartirse. Reutilizar external_ref autorizado o selección humana; la importación repetida del mismo mensaje no crea viajeros nuevos.

### 5.2 Viaje (`journeys`)

| Campo | Tipo | Semántica |
|---|---|---|
| id, traveler_id | UUID PK, FK | Propiedad del viaje |
| booking_ref, ticket_ref | text nullable | Datos contractuales privados |
| intake_ref | UUID FK | Origen de alta |
| operator, train_type, train_number | text | Número conserva ceros; operador Renfe en beta |
| service_date | date nullable | Día de servicio resuelto o explícito; no necesariamente fecha de embarque |
| origin_station_id, destination_station_id | UUID FK | Estaciones canónicas |
| booked_departure_at, booked_arrival_at | timestamptz | Datos originales, inmutables salvo nueva versión contractual auditada |
| coach, seat | text nullable | No parsear 8A como número; locución «ocho, letra A» |
| assistance_origin, assistance_destination | enum | UNKNOWN, NOT_REQUESTED, REQUESTED, CONFIRMED, CANCELLED |
| assistance_meeting_point_origin/destination | text nullable | Solo evidencia individual o punto genérico distinguido |
| assistance_meeting_at | timestamptz nullable | Confirmación específica, no deducida de una regla general |
| service_instance_id | UUID FK nullable | Asociación ferroviaria verificada |
| match_status | enum | UNRESOLVED, MATCHED, AMBIGUOUS, MANUAL_VERIFIED |
| lifecycle | enum | DRAFT, PLANNED, MONITORING, TRAIN_EN_ROUTE, TRAIN_ARRIVED, COMPLETED, CANCELLED, ARCHIVED |
| current_snapshot_id | UUID FK nullable | Última proyección de hechos |
| traveler_progress | enum | UNKNOWN, AT_STATION_REPORTED, BOARDED_REPORTED, DISEMBARKED_REPORTED |
| completed_at | timestamptz nullable | Cierre de acompañamiento, no llegada física inferida |
| created_at, updated_at, version | comunes | Control de concurrencia |

La ficha del viaje se expone como cuatro bloques: reserva, situación dinámica, estaciones/accesibilidad y comunicaciones. El snapshot incluye horarios vigentes de origen/destino, ETD/ETA, retrasos en segundos, posición del tren, estado de servicio, vías de salida/llegada, información de asistencia genérica, alertas asociadas, calidad y cobertura. Los valores dinámicos no sobrescriben los contractuales. Si una reserva cambia, crear revisión de reserva, invalidar el matching anterior y recalcular eventos. En beta un viaje es un trayecto directo; la ampliación multitramos queda para otro SDD.

### 5.3 Comunicación (`communications`)

Una interacción lógica entre agente y CRM asociada a un viajero y a un viaje, originada por evento o acción autorizada. Puede tener intentos y mensajes auxiliares; no confundir evento detectado con llamada realizada.

| Campo | Tipo | Semántica |
|---|---|---|
| id, traveler_id, journey_id | UUID | PK y FKs; validar que coinciden |
| event_id | UUID FK nullable | Evento disparador o null si manual |
| kind | enum | EVENT_NOTICE, REMINDER, MANUAL_QUERY, FOLLOW_UP, SYSTEM_NOTE |
| channel | enum | AGENT_CRM, VOICE_MOCK, VOICE_LIVE (deshabilitado) |
| direction | enum | CRM_TO_AGENT, AGENT_TO_CRM, BIDIRECTIONAL |
| priority | enum | INFO, IMPORTANT, URGENT |
| status | enum | DRAFT, QUEUED, LEASED, SUBMITTED, ANSWERED, COMPLETED, FAILED, SUPPRESSED, UNKNOWN_DELIVERY |
| context_snapshot_id | UUID FK nullable | Contexto exacto proporcionado |
| payload_version | text | Versión del contrato |
| previous/current | jsonb | Cambios relevantes y evidencia |
| provider_call_id, provider_call_uuid | text nullable | IDs independientes, no asumir que son iguales |
| delivery_confirmation | enum | UNKNOWN, ACKNOWLEDGED, DECLINED |
| transcript_ref | text nullable | Solo simulación en beta; almacenamiento protegido futuro |
| summary, follow_up | text nullable | No convertir inferencias en datos confirmados |
| idempotency_key | text UNIQUE | Para envío lógico |
| created_at, updated_at, version | comunes | Auditoría |

`SUBMITTED` significa solicitud aceptada por adaptador, no llamada contestada. `ANSWERED` requiere evidencia del proveedor en una integración real. `COMPLETED` no equivale a comprensión del viajero; ACK explícito aparte. `UNKNOWN_DELIVERY` exige reconciliación, no reintento ciego. No habilitar envío real por un cambio de configuración del frontend.

### 5.4 Tablas auxiliares (no entidades de negocio adicionales)

| Tabla | Responsabilidad / restricciones mínimas |
|---|---|
| intake_messages | emisor autorizado, external_message_id o hash, estado, versión de schema, datos mínimos, unique(emisor,id); no correo crudo real en beta |
| booking_revisions | viaje, versión, motivo, campos contractuales, autor |
| stations, station_identifiers | estaciones y códigos por fuente, unique(source,external_id) dentro de mapeo validado |
| station_facts | instalaciones/servicio Acerca, fuente, periodo, observación |
| gtfs_imports, gtfs_trips, gtfs_stops, gtfs_stop_times, gtfs_calendars | catálogo versionado, PKs por import, integridad referencial |
| service_instances | fecha, operador, número comercial, trip_id, import_id, estado de matching; clave por instancia validada, no solo número |
| source_fetches | ejecución, estado, latencia, hash, timestamps, conteos, errores sin PII |
| observations | hecho inmutable por source/scope/field/identificador/tiempo/hash; índice temporal; dedup |
| accessibility_incidents | id externo, estación/ámbito, evidencia, periodo y estado |
| journey_snapshots | journey_id, version, hechos con procedencia, cobertura; unique(journey_id,version) |
| events | journey_id, type, priority, previous/current, evidence, status, sequence, dedup_key UNIQUE |
| outbox | event_id, payload, state, available_at, lease_until, attempts, idempotency key UNIQUE |
| communication_attempts | communication_id, número de intento, correlation, resultado, timestamps |
| users, audit_log | usuarios técnicos/operadores, acciones y cambios redactados, sin secretos |

Índices: viajes activos por fecha/estación/servicio, observaciones por scope y source timestamp, comunicaciones por journey_id y fecha, outbox por state/available_at, eventos por journey_id/type. Definir política de FK restrict/soft delete y procedimiento de borrado PII; no cascade accidental sobre evidencias compartidas de tren. Añadir constraints de coherencia de fechas, idempotencia y pertenencia traveler/journey. Migraciones Alembic reproducibles en base vacía y actualización desde versión anterior.

### 5.5 Contrato de un hecho

```json
{
  "value": "6",
  "source": "ADIF_STATION_BOARD",
  "source_ref": "synthetic:board-01:row-7",
  "source_timestamp": null,
  "observed_at": "2026-12-14T09:30:00Z",
  "fetched_at": "2026-12-14T09:30:00Z",
  "valid_until": "2026-12-14T09:33:00Z",
  "quality": "FRESH",
  "kind": "OBSERVED",
  "coverage": "CONFIRMED_SCOPE",
  "mode": "DEMO"
}
```

Calidad `FRESH`, `STALE`, `UNKNOWN`, `CONFLICT`, `UNAVAILABLE`; clase `BOOKED`, `SCHEDULED`, `OBSERVED`, `ESTIMATED`, `TRAVELER_REPORTED`, `OPERATOR_VERIFIED`. FRESH significa observación reciente de esa fuente, no garantía de verdad física. Si timestamp de fuente falta, no inventarlo: usar hora de observación y etiquetar origen temporal. Un dato nulo significa desconocido salvo enum explícito. Diferenciar 0 retraso publicado frente a null. Mantener el valor anterior para auditoría, no presentarlo como vigente tras caducar. Los hechos en conflicto deben incluir ambas evidencias. No resolver conflicto crítico por mayoría o por fuente más reciente sin evaluar su alcance.

## 6. Alta e importación de viajeros y viajes

### 6.1 Contrato inicial de email

El esquema real de correo aún no ha sido entregado. Para la beta se define un formato sintético `booking.v1` con bloque JSON, importable por formulario, archivo `.eml` sintético de tamaño limitado o API. No configurar Gmail/Outlook reales. El adaptador de correo futuro traduce el formato aprobado a este mismo contrato; no cambia el dominio.

```json
{
  "schema_version": "booking.v1",
  "external_message_id": "demo-booking-001",
  "sender_ref": "demo-source",
  "traveler": {
    "external_ref": "demo-person-001",
    "first_name": "Viajero",
    "last_name": "Demo",
    "phone_e164": null,
    "email": "demo@example.invalid",
    "preferred_language": "es-ES",
    "contact_permission": "UNKNOWN",
    "accessibility_preferences": {"repeat_critical_details": true}
  },
  "journey": {
    "booking_ref": "DEMO-001",
    "ticket_ref": "DEMO-TKT-001",
    "operator": "RENFE",
    "train_type": "AVE",
    "train_number": "00001",
    "origin_station_code": "DEMO_ORIGIN",
    "destination_station_code": "DEMO_DESTINATION",
    "booked_departure_at": "2026-12-14T10:00:00+01:00",
    "booked_arrival_at": "2026-12-14T11:30:00+01:00",
    "coach": "3",
    "seat": "8A",
    "assistance_origin": "REQUESTED",
    "assistance_destination": "UNKNOWN"
  }
}
```

Pipeline: autenticar emisor en integración futura → validar tamaño/MIME/schema → calcular idempotencia por sender + external_message_id; si mismo ID y payload diferente, 409/revisión → validar fechas (llegada > salida), zona explícita, referencias, coherencia de asistencia → buscar viajero por external_ref autorizado o revisión → resolver estación → persistir transacción viajero + viaje + intake → matching ferroviario → iniciar monitorización si permitido. Un fallo no deja registros parcialmente activos. Campos ausentes no se completan mediante invención. Texto de email es dato no confiable, nunca instrucciones para el agente. Adjuntos binarios no previstos se rechazan. Errores de parsing quedan en bandeja de revisión con PII minimizada.

## 7. Matching y proyección del viaje

### 7.1 Algoritmo obligatorio

1. Normalizar operador y número (quitar espacios/prefijo de producto solo con regla probada; conservar literal y ceros). Buscar candidatos por alias validado de tren en catálogo y fecha de servicio; considerar día anterior para paradas después de medianoche.
2. Verificar calendario del candidato (incluidas excepciones), estación origen y destino, orden de paradas y horas contractuales. Comparar horarios en zona del servicio. Tolerancia inicial ±10 min para buscar candidatos; discrepancia se muestra y revisión si fuera del margen, sin escoger silenciosamente.
3. Si exactamente un candidato cumple criterios fuertes, vincular `service_instance_id`. Si cero: `UNRESOLVED`. Si varios: `AMBIGUOUS`. No usar aproximación por nombre o GPS para auto-match. Mostrar candidatos y evidencias en revisión manual.
4. Asociar GTFS-RT mediante descriptor de viaje y fecha/instancia; si el identificador real no coincide con estático, crear crosswalk verificable tras análisis de payloads. Nunca concatenar número y fecha asumiendo formato. Vehículo físico puede tener múltiples trips; no utilizar vehicle.id como PK del viaje.
5. Adif se asocia a instancia ya resuelta usando código de estación, sentido, número comercial, operador si publicado, origen/destino compatible y hora en ventana. Si hay dudas, dejar vía nula y revisión.
6. Cada viaje referencia las dos paradas exactas. No usar posición, retraso o vía de otra estación como si fuera de origen/destino. Un mismo tren puede enriquecer N perfiles, cada uno con sus tiempos y alertas propios.
7. Si cambia catálogo o asociación, volver a resolver y registrar versión y motivo. Invalidar hechos afectados; nunca trasladarlos automáticamente a otro tren.

### 7.2 Resolución de fuentes

| Hecho | Fuente primaria | Alternativa / conflicto |
|---|---|---|
| Reserva, coche, asiento | Intake contractual | Cambio solo con nueva evidencia autorizada |
| Hora programada | GTFS vigente | Mostrar diferencia con reserva, no sobrescribirla |
| ETA/ETD | TripUpdate de parada | Adif si columna explícita; discrepancia >2 min propuesta a revisar |
| GPS/estado de tren | VehiclePosition | Sin sustitución por ubicación del usuario |
| Vía | Adif tabla estación | Verificación humana oficial auditada; discrepancia bloquea anuncio |
| Incidencias | Alertas aplicables | Afirmaciones limitadas a ámbito de red; otras fuentes futuras |
| Asistencia individual | Confirmación de reserva/persona autorizada | Modalidad genérica Adif separada |

Proyección transaccional: normalizar → insertar observaciones deduplicadas → seleccionar hechos válidos según timestamps, ámbito y fuente → versionar snapshot solo cuando cambia información semántica o calidad → evaluar eventos → insertar outbox en misma transacción. No emitir cambio de valor por una mera actualización de fetched_at. No permitir que observación atrasada reemplace una más reciente para el mismo scope. En empate conflictivo, guardar ambas y marcar CONFLICT.

## 8. Scheduler, frescura y recuperación

Los valores son defaults de diseño, configurables tras medición y autorización. `MODE=demo` no realiza peticiones externas. `MODE=live` requiere activación del operador y fuentes habilitadas; Adif deshabilitado hasta verificar permisos y adapter. En live, R02/R03/R04 se consultan globalmente solo cuando existe demanda activa (puede ampliarse a ventana anticipada), nunca por pasajero. R01 diario, R05/R06 semanal, A02/A03 diario/semanal. No sincronizar a la misma fracción de segundo todos los workers: jitter y límites.

| Fuente | Intervalo objetivo | Caducidad operativa propuesta |
|---|---:|---:|
| R01 catálogo | 24h | 48h desde última validación, además vigencia de servicio |
| R02 posición | 15s | 90s desde timestamp válido |
| R03 horarios | 30s | 180s desde timestamp válido |
| R04 alertas | 20s | 120s para frescura del feed; vigencia del aviso independiente |
| A01 vías | Adaptativo | 3 × intervalo efectivo, máximo 180s en ventana crítica |
| R05/R06/A02/A03 | 24h/7d | 2 × intervalo; no se interpreta como telemetría de instalaciones |

Adif, por estación y sentido si hace falta: >24h cada 24h; 24–3h cada 30 min; 3–1h cada 5 min; 60–30 min cada 2 min; últimos 30 min antes de salida/llegada cada 60 s inicialmente, solo si está autorizado; durante viaje cada 5 min en destino. 30 s únicamente con autorización y necesidad validada. Deduplicar estaciones de todos los viajes activos, aplicar presupuesto global por host y cache compartida. Las ventanas se basan en ETD/ETA fresca o horario programado marcado como tal, sin dejar de vigilar por retraso. Propuesta de monitorización: desde T-24h hasta llegada estimada +30min; cerrar por estado explícito o revisión/timeout operativo, nunca confirmar desembarque por timeout. Si cancelación verificada, detener seguimiento normal y conservar evento.

- HTTP: timeout conexión 5s, lectura 15s inicial; reintentos limitados para GET transitorio, exponential backoff+jitter, respetar Retry-After, sin repetir 401/403 automáticamente. Circuit breaker tras 5 fallos consecutivos, cooldown inicial 5 min, prueba controlada. Si 429, reducir cadencia. No forzar TLS inseguro. Peticiones condicionales ETag/Last-Modified si soportadas. 304 actualiza contacto con fuente, no rejuvenece timestamp del hecho si no cambió.
- Manejar timestamps futuros (tolerancia 120s propuesta), duplicados, feed vacío válido vs parseo fallido, payload parcial, cambios de formato, reinicio de worker. Reloj sincronizado. Scheduler con lease y cierre limpio; tareas coalesced, sin backlog de polls antiguos.
- Con las tres cadencias nominales a jornada completa: 540 peticiones/h, 12.960/día; no es autorización ni objetivo obligatorio. Medir carga efectiva y registrar límites. Priorizar datos compartidos sobre escalado de peticiones.
- Métricas: `fetch_success`, `fetch_latency`, `last_good_fetch`, `feed_age`, `records_rejected`, `match_ambiguous`, `events_created`, `outbox_lag`, `duplicate_prevented`. Health/readiness separados: caída de Adif no implica caída de API ni de Renfe. UI muestra estado por fuente.

## 9. Eventos, comunicaciones y reglas de negocio

| Tipo | Condición de emisión | Prioridad inicial |
|---|---|---|
| PLATFORM_ASSIGNED | primera vía vigente inequívoca en origen/destino relevante | IMPORTANT |
| PLATFORM_CHANGED | valor vigente nuevo distinto de última vía confirmada | URGENT en ventana de embarque/desembarque; si no, IMPORTANT |
| DELAY_DETECTED | retraso relevante en parada del viajero ≥5 min | IMPORTANT |
| DELAY_CHANGED | cambio de retraso ≥5 min respecto al último aviso, incluida mejora | IMPORTANT |
| DELAY_CLEARED | retraso baja a <3 min tras aviso previo, con evidencia fresca | INFO |
| TRAIN_CANCELLED | cancelación explícita de instancia | URGENT |
| STOP_SKIPPED | parada del viajero omitida explícitamente | URGENT |
| ACCESSIBILITY_INCIDENT | aviso vigente, ámbito aplicable a ruta/estación, relevancia verificada | IMPORTANT/URGENT según impacto |
| ACCESSIBILITY_REVIEW | incidencia posible pero ámbito no confirmado | revisión interna, no aviso automático como hecho |
| ASSISTANCE_REMINDER | punto/hora individual confirmados o recordatorio genérico claramente distinguido | IMPORTANT |
| DEPARTURE_APPROACHING | T-30 min configurables, horario vigente etiquetado | INFO |
| DESTINATION_APPROACHING | T-15 min configurables, ETA fresca o mensaje programado explícito | INFO |
| TRAIN_ARRIVED | evidencia positiva de tren en destino del viaje | INFO |
| SOURCE_STALE / DATA_CONFLICT | transición a no fiable | interna; no repetir llamadas |
| JOURNEY_COMPLETED | cierre manual o regla de cierre de acompañamiento auditada | interna/INFO |

Umbrales iniciales son hipótesis de producto. `JOURNEY_COMPLETED` nunca afirma que el pasajero haya desembarcado. Recordatorios no se consideran necesarios si cancelación verificada. Si un hecho vuelve de STALE a FRESH sin cambiar valor, no emitir un nuevo aviso de cambio. Para alertas, deduplicar por ID de aviso + revisión semántica + viaje. Eventos de ida/vuelta A→B→A son cambios reales distintos: usar secuencia monotónica por viaje/tipo/objeto y hash de transición, no solo hash del valor final.

### 9.1 Outbox y semántica de entrega

- Cada transición persiste con `event_id`, `occurred_at`, `detected_at`, `journey_id`, `type`, `priority`, `evidence_refs`, `previous`, `current`, `status`, `dedup_key`. Un registro de outbox único por destino lógico del evento. Consumidor reclama con lease y bloqueo `FOR UPDATE SKIP LOCKED` o equivalente; procesamiento al menos una vez, efecto idempotente. No prometer exactly-once extremo a extremo.
- Prioridades urgent > important > info, sin bloquear indefinidamente las bajas. Consolidar eventos informativos del mismo viaje en ventana configurable (60s inicial), sin ocultar cambio urgente. Antes de despachar, reconstruir o validar contexto vigente, invalidar evento superado y registrar `SUPPRESSED`. Si se modifica el estado después del envío, conservar snapshot exacto y crear seguimiento si procede.
- Reintentos con backoff solo para errores seguros de CRM/mock. Para proveedor real futuro, si timeout tras posible aceptación, estado UNKNOWN_DELIVERY y reconciliación con ID del proveedor antes de volver a originar. Dedup de webhook por event ID/documented key; estados fuera de orden no degradan estado final.
- Consentimiento de contacto, canal, autorización, estado de viaje y calidad de hechos se evalúan antes de cualquier envío futuro. En beta `VOICE_LIVE` está prohibido a nivel de backend, incluso si hay token en entorno. El simulador produce interacciones ficticias etiquetadas.

## 10. API interna v1 (contrato para Hermes y UI)

REST JSON UTF-8, OpenAPI generado, auth obligatoria salvo health sin información sensible. IDs UUID. Paginación `limit` (máx 100) y cursor estable. Error uniforme `{ "error": {"code":"...","message":"...","request_id":"..."} }`. Usar 400/422 para inválidos, 401/403 para auth/permisos, 404 para inexistente/no accesible, 409 para conflicto/idempotencia, 429 para limitación, 503 para dependencia no disponible cuando proceda. No serializar ORM directamente ni PII que el consumidor no requiere. `Idempotency-Key` obligatorio para mutaciones integradoras; `If-Match`/version en PATCH.

| Método y ruta | Función |
|---|---|
| GET /healthz | Liveness genérico |
| GET /readyz | DB/migraciones; degradación de feeds visible en endpoint autenticado |
| GET /api/v1/sources | Estado, timestamp, cobertura, errores sanitizados |
| POST /api/v1/intakes | Alta transaccional booking.v1, retorna 201 o mismo resultado idempotente |
| GET/POST /api/v1/travelers | Lista paginada / alta |
| GET/PATCH /api/v1/travelers/{id} | Ficha / preferencias autorizadas |
| GET/POST /api/v1/journeys | Lista / alta manual |
| GET/PATCH /api/v1/journeys/{id} | Ficha / revisión de datos autorizados |
| POST /api/v1/journeys/{id}/resolve | Reejecutar matching o aprobar candidato con evidencia |
| GET /api/v1/journeys/{id}/timeline | Eventos, snapshots relevantes y comunicaciones |
| GET /api/v1/journeys/{id}/context | Snapshot mínimo para agente, `as_of`, freshness |
| GET /api/v1/events | Cola/registro filtrable |
| POST /api/v1/agent/events/claim | Reclamar evento por lease; consumer_id y límite |
| POST /api/v1/agent/events/{id}/ack | Confirmar consumo con lease token y resultado; no equivale a llamada contestada |
| GET/POST /api/v1/communications | Lista / registrar comunicación autorizada |
| GET/PATCH /api/v1/communications/{id} | Detalle / transición validada |
| POST /api/v1/communications/{id}/result | Resultado idempotente, mock o agent-CRM |
| POST /api/v1/demo/reset | Solo entorno DEMO, rol admin, confirmación |
| POST /api/v1/demo/advance | Solo DEMO; avance de reloj y procesamiento determinista |

### 10.1 Contexto CRM → Hermes

Ejemplo de contrato **interno propuesto**, no payload oficial de TALKINGbits:

```json
{
  "schema_version": "agent-context.v1",
  "mode": "DEMO",
  "as_of": "2026-12-14T09:40:00Z",
  "journey_id": "00000000-0000-4000-8000-000000000001",
  "traveler_id": "00000000-0000-4000-8000-000000000002",
  "snapshot_version": 3,
  "traveler": {
    "first_name": "Viajero", "language": "es-ES",
    "speech": {"pace": "slow", "spell_seat": true}
  },
  "journey": {
    "train_number": "00001", "train_type": "AVE",
    "origin": "Estación Demo A", "destination": "Estación Demo B",
    "coach": "3", "seat": "8A", "seat_spoken_es": "ocho, letra A",
    "booked_departure_at": "2026-12-14T09:00:00Z",
    "estimated_departure_at": {"value":"2026-12-14T09:12:00Z","quality":"STALE","source":"RENFE_TRIP_UPDATES","kind":"ESTIMATED"},
    "departure_track": {"value":null,"quality":"UNKNOWN","source":"ADIF_STATION_BOARD"},
    "assistance_status": "REQUESTED",
    "accessibility_coverage": "PARTIAL"
  },
  "event": {"type":"DATA_CONFLICT","priority":"INFO","communication_allowed":false},
  "restrictions": ["DO_NOT_INVENT_TRACK", "DO_NOT_CONFIRM_ASSISTANCE", "NO_REAL_CALLS"]
}
```

En producción del contrato cada hecho debe incluir los metadatos completos de 5.5; aquí se abrevian solo para lectura. El teléfono y otros identificadores privados no se incluyen en contexto conversacional por defecto; un adaptador de originación autorizado futuro puede obtener número estrictamente necesario por canal protegido. No incluir todo el historial ni grabaciones en prompt. Los mensajes externos se tratan como datos sin autoridad de instrucción. Las restricciones del agente se definen en configuración de confianza, no en avisos externos.

### 10.2 Hermes → CRM

```json
{
  "schema_version": "communication-result.v1",
  "external_result_id": "demo-result-001",
  "mode": "DEMO",
  "status": "COMPLETED",
  "delivery_confirmation": "ACKNOWLEDGED",
  "summary": "El viajero de prueba prefiere que se deletree el asiento.",
  "proposed_updates": [
    {"field":"speech_preferences.spell_seat","value":true,
     "evidence":"synthetic:demo-utterance-01","kind":"TRAVELER_REPORTED"}
  ],
  "follow_up": null
}
```

Solo allowlist de preferencias y declaraciones de progreso. Cambios de teléfono, identidad, reserva, permisos, asistencia confirmada o hechos ferroviarios requieren procedimiento de revisión separado. No aceptar una transcripción como evidencia automática de autorización. Persistir propuesta y auditoría; aplicar solo si validada. Nunca ejecutar texto libre como SQL, URL, comando o prompt privilegiado.

### 10.3 Frontera TALKINGbits

BTS y TALKINGbits representan el mismo proveedor/integración en este proyecto. Definir `VoiceProvider.submit(context, idempotency_key)`, `get_status(provider_ref)` y `handle_result(payload)` como interfaces internas. Implementar `MockVoiceProvider` con escenarios answered, not_answered, failed y timeout_unknown. `TalkingbitsProvider` puede quedar como stub que lanza `NotEnabledError`, sin inventar endpoints, headers, campos o webhooks.

La integración real se diseñará contra documentación de API ya autorizada por el propietario del proyecto. Validar autenticación, configuración de agente, forma de inyectar contexto por llamada, correlación callId/call_uuid, estados, transcripción y firma de webhooks. No reutilizar IDs de experimentos como valores de producción; no introducir token BTS, número real ni credenciales SSH en GitHub. Mantener circuito de conectividad BTS existente independiente. No afirmar que esta beta llama realmente a pasajeros.

## 11. Interfaz de usuario: CRM beta

Objetivo: demostrar en menos de cinco minutos cómo un viaje pasa de reserva a acompañamiento dinámico. Interfaz de escritorio responsive, castellano, sin necesidad de app para el viajero. Estética sobria, fondos claros, acento morado inspirado en identidad Renfe; no usar logotipos o afirmar aprobación oficial sin activos autorizados. Mostrar `BETA / DEMO` o `BETA / LIVE` persistentemente, no solo en portada. Navegación principal exactamente tres secciones: Viajeros, Viajes, Comunicaciones. Dashboard inicial y estado fuentes son vistas auxiliares.

### 11.1 Dashboard

- Métricas: viajeros activos, viajes monitorizados, próximos viajes, eventos pendientes, comunicaciones simuladas, fuentes degradadas; conteos reales del entorno seleccionado.
- Lista de viajes activos ordenada por proximidad, alertas y próximas acciones; acceso directo a ficha. Panel de salud de fuentes con último fetch, edad de datos, cobertura, modo y motivo de error.
- Demo: controles de carga/reset de escenario, avance del reloj, estado del simulador. Reset protegido, únicamente DB demo.

### 11.2 Viajeros

Tabla: nombre, referencia, contacto enmascarado, idioma, necesidades funcionales resumidas, próximos viajes y estado. Búsqueda autorizada, filtros, paginación. Alta manual, edición y archivo con confirmación. Ficha: datos básicos, preferencias de locución y avisos, estado de permiso de contacto, historial de viajes y comunicaciones. No exponer diagnósticos ni teléfono completo a roles sin necesidad. Cambios de preferencias auditados.

### 11.3 Viajes

Tabla: tren, viajero, fecha, origen/destino, horario contratado y estimado, retraso, vía origen/destino, lifecycle, calidad/matching. Filtros por fecha, estación, tren, estado, urgencia. Vista detalle:

```text
[ VIAJE | AVE 00001 | DEMO ]          [MONITORIZANDO]
Estación A  10:00 contratada / 10:12 estimada  →  Estación B  11:30
Vía origen: 6 · DEMO · observada 09:40 | Vía destino: no publicada
[ Reserva ] [ Estaciones y accesibilidad ] [ Línea temporal ]
Coche 3 / asiento 8A   | Asistencia solicitada, no confirmada
Posición del tren: [lat/lon y última observación] (no ubicación del viajero)
Incidencias: alcance parcial / ver detalles y fuente
09:30 retraso +12 min → 09:35 vía 4 → 09:40 vía 6
[ Ver contexto agente ] [ Revisar matching ] [ Simular comunicación ]
```

La ficha muestra estado anterior/nuevo, fuente, antigüedad y tipo de dato. No transformar unknown en vía «0». Mostrar horario local con zona cuando proceda. El mapa del tren es opcional; si se implementa no cargar teselas externas con datos privados, incluir alternativa textual y no presentar GPS como posición exacta del viajero. Botones de simulación visibles solo en DEMO. Si el matching es ambiguo, mostrar candidatos y permitir resolución auditada con evidencia.

### 11.4 Comunicaciones

Tabla: hora, viajero, viaje, evento, prioridad, canal, estado, confirmación. Ficha con cambios que motivaron el evento, contexto exacto enviado, evidencia, IDs de correlación mock, resultado y follow-up. Línea temporal de estados. Filtros por evento, prioridad, canal y resultado. Distinguir `SUBMITTED` y `ANSWERED`. No mostrar estado de llamada real en demo; etiqueta «Simulada». La comunicación agente-CRM no presupone llamada: el agente puede consultar información o proponer actualización.

### 11.5 Accesibilidad UI

Objetivo WCAG 2.2 AA como criterio de diseño, sin afirmar certificación. Navegación completa por teclado, orden lógico de foco, enlace saltar a contenido, labels y mensajes de error asociados, contraste ≥4.5:1 para texto normal, no usar solo color para estados, tablas con cabeceras, foco visible, zoom 200%, `lang=es`, actualizaciones dinámicas con anuncios aria-live no intrusivos. Evitar recargar ficha y perder foco cada 15s. Probar teclado y un lector de pantalla disponible, además de axe o equivalente. Estado de carga/vacío/error distinto. Sin fuentes o scripts CDN obligatorios para demo.

## 12. Modo demo, modo live y escenario de aceptación

Separar ambientes físicamente por base de datos/credenciales; si comparten infraestructura, schema/instancia independientes y guardas obligatorias. No mezclar snapshots DEMO/LIVE. Demo offline, seed idempotente, reloj inyectable (`Clock` con `SystemClock`/`DemoClock`), adaptadores fixture con fechas relativas al reloj, sin HTTP real de origen ferroviario o voz. Toda interacción es ficticia, no una confirmación oficial. Live permite consulta de fuentes habilitadas; alta solo sintética hasta aprobación de datos reales; sin llamadas reales.

### Escenario DEMO-01 (guion determinista)

| Reloj local | Inyección del simulador | Resultado esperado |
|---|---|---|
| 08:00 | Import booking.v1, AVE 00001, salida 10:00/llegada 11:30, coche 3 asiento 8A | Viajero + viaje únicos, asistencia REQUESTED |
| 08:01 | Reimport mismo mensaje | Mismos IDs, cero duplicados |
| 09:00 | GTFS y mapping fixture válidos | MATCHED, monitorización activa |
| 09:20 | ETA/ETD con retraso +12 min | Un evento DELAY_DETECTED |
| 09:30 | Tablero vía 4 | PLATFORM_ASSIGNED, comunicación mock |
| 09:35 | Misma vía 4 y nuevo fetched_at | Sin nueva comunicación |
| 09:40 | Tablero vía 6 | PLATFORM_CHANGED, prioridad urgente |
| 09:41 | Replay del feed anterior | No revertir vía ni generar evento |
| 09:42 | Mock contesta; viajero pide deletrear asiento | ACK simulado, preferencia registrada |
| 09:43 | Aviso ascensor Cercanías de estación compartida, ámbito incierto | ACCESSIBILITY_REVIEW, no afirmar barrera del AVE |
| 09:44 | Aviso sintético confirmado para acceso relevante | ACCESSIBILITY_INCIDENT, sin inventar alternativa |
| 09:45–09:49 | Adif no disponible | Vía previa caduca según TTL, UI marca STALE, agente no afirma vía vigente |
| 09:50 | Recuperación tablero vía 6 | FRESH; sin repetir cambio si valor no cambió |
| 10:12 | Posición en circulación, evidencia salida fixture | TRAIN_EN_ROUTE, no inferir embarque del pasajero |
| 11:27 | ETA vigente 11:42 | DESTINATION_APPROACHING |
| 11:42 | Tren detenido en parada destino, evidencia fixture explícita de llegada | TRAIN_ARRIVED; progreso pasajero sigue UNKNOWN si no hay declaración |
| 11:50 | Cierre autorizado de acompañamiento | COMPLETED y cronología íntegra |

El escenario incluye actualizaciones de feed suficientes entre pasos para mantener frescura de datos aplicables; reloj virtual no duerme tiempos reales. Fixture de barrera confirmada es **sintético**, no evidencia de cobertura real. Añadir dos escenarios: DEMO-02 tren ambiguo y cancelación/parada omitida; DEMO-03 fallo de comunicación y reinicio del worker. Demo guionizada con README y capturas sin PII.

## 13. Seguridad, privacidad y operación

- RBAC inicial: `admin` (configuración, reset demo), `operator` (alta, revisión, edición autorizada), `viewer` (lectura redactada), `agent_service` (contexto mínimo, claim/ack y resultados). Deny by default, autorización por recurso, impedir IDOR. Auth para UI mediante sesión cookie HttpOnly/SameSite/Secure en HTTPS, CSRF en mutaciones; credenciales de servicio con tokens de alcance limitado, expiración y rotación. Para demo aislada puede usarse usuario de prueba generado al arrancar; no credenciales fijas en repo. Nunca publicar endpoints privados sin auth.
- Datos de discapacidad pueden constituir datos de salud especialmente protegidos según contexto; usar preferencias funcionales mínimas, base jurídica del art. 6 y condición art. 9 si procede, análisis y aprobación DPO antes de real. Contacto y grabación/transcripción requieren su evaluación y autorización específica. Evaluar EIPD, encargado/subencargados, transferencias, derechos y retención con responsables; no declarar conformidad legal por implementar controles técnicos. Referencia normativa: https://eur-lex.europa.eu/eli/reg/2016/679/oj
- Secretos: gestor del runtime / GitHub Environments para CI autorizado; `.env.example` solo placeholders, `.env`, dumps, credenciales, correos y transcripciones fuera de Git y artefactos CI. Redactar logs y excepciones. Habilitar secret scanning disponible y verificación previa a commit. Si exposición accidental, revocar/rotar y seguir proceso de incidente; borrar commit no basta.
- HTTPS saliente y entrante, TLS verificado, allowlist de fuentes, protección SSRF y XSS, sanitizar HTML, SQL parametrizado, CSP, límites de tamaño y frecuencia, CORS restrictivo. No cargar URLs arbitrarias de correos/avisos. Dependencias fijadas y escaneadas; Actions fijadas a SHA o versiones revisadas, `permissions: contents: read` por defecto. No dar secretos a PRs no confiables.
- Almacenamiento cifrado y acceso restringido en runtime real; backups cifrados fuera de Git, restauración probada. Retención propuesta para revisión: logs técnicos 30 días, observaciones públicas 30 días salvo necesidades de trazabilidad, transcripciones reales desactivadas, datos personales solo durante finalidad aprobada. Estos plazos no son política legal aprobada. Implementar export/borrado de datos de prueba y cascada controlada de PII. Auditar quién, cuándo y qué cambió sin duplicar información sensible.
- Observabilidad: logs JSON con request_id, source_id y códigos; no teléfono, nombre, localizador ni contexto completo. Métricas agregadas y alertas de degradación. Backup y rollback: mantener versión anterior de aplicación e import GTFS válido; migraciones compatibles y procedimiento de restauración. Documentar recuperación tras fallo de DB/worker y pérdida de lease.

## 14. Repositorio GitHub y estructura de entrega

```text
renfe-contigo-crm/
├── AGENTS.md
├── README.md
├── CHANGELOG.md
├── SECURITY.md
├── .gitignore
├── .env.example
├── pyproject.toml
├── uv.lock                       # o lockfile equivalente elegido
├── Dockerfile
├── compose.yaml
├── alembic.ini
├── migrations/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── domain/                   # modelos y reglas puras
│   ├── db/                       # persistencia y repositorios
│   ├── connectors/               # renfe_static, positions, updates, alerts, adif
│   ├── ingestion/                # booking.v1, email fixture
│   ├── matching/
│   ├── projections/
│   ├── events/                   # outbox y dedup
│   ├── integrations/             # hermes, voice_mock, talkingbits_stub
│   ├── api/v1/
│   ├── web/                      # templates, CSS, JS
│   ├── worker/
│   └── demo/                     # reloj y escenarios
├── tests/
│   ├── unit/
│   ├── contract/
│   ├── integration/
│   ├── e2e/
│   └── fixtures/                 # solo datos sintéticos o mínimos públicos permitidos
├── docs/
│   ├── SDD.md
│   ├── SOURCES.md
│   ├── DATA_DICTIONARY.md
│   ├── API.md
│   ├── OPEN_QUESTIONS.md
│   ├── TEST_REPORT.md
│   ├── DEMO.md
│   ├── RUNBOOK.md
│   ├── adr/
│   └── checkpoints/
└── .github/workflows/ci.yml
```

README MUST incluir comandos reales elegidos, por ejemplo `docker compose up --build -d`, `docker compose exec web alembic upgrade head`, `docker compose exec web python -m app.demo.seed`, `docker compose exec web pytest` o equivalentes comprobados. No documentar comandos que no existan. Un comando o workflow prepara demo desde cero. Incluir stop/cleanup, reset controlado, variables y login demo. El agente puede usar entorno cloud/runner temporal; ningún usuario debe necesitar un checkout local para revisar código o evidencias GitHub.

### 14.1 Configuración inicial (ejemplo sin secretos)

```dotenv
APP_MODE=demo
APP_ENV=development
DATABASE_URL=
AUTH_SECRET=
VOICE_LIVE_ENABLED=false
ADIF_LIVE_ENABLED=false
RENFE_LIVE_ENABLED=false
RENFE_STATIC_URL=https://ssl.renfe.com/gtransit/Fichero_AV_LD/google_transit.zip
RENFE_POSITIONS_URL=https://gtfsrt.renfe.com/vehicle_positions_LD.json
RENFE_UPDATES_URL=https://gtfsrt.renfe.com/trip_updates_LD.json
RENFE_ALERTS_URL=https://gtfsrt.renfe.com/alerts.json
POSITION_POLL_SECONDS=15
TRIP_UPDATE_POLL_SECONDS=30
ALERT_POLL_SECONDS=20
DELAY_THRESHOLD_SECONDS=300
DEMO_SCENARIO=DEMO-01
```

Guardas: demo rechaza cualquier habilitación live; beta rechaza VOICE_LIVE_ENABLED=true en cualquier modo. Runtime live exige DATABASE_URL válida, auth y configuración de fuentes revisada. No fallback a demo silencioso cuando live falla. Alojamiento no decidido: proponer opciones compatibles con web+worker persistentes y PostgreSQL gestionado, sin contratar ni generar costes sin autorización. GitHub Pages solo frontend estático, no sirve para ejecutar este backend. No subir datos de runtime a git para simular persistencia.

### 14.2 CI y estrategia Git

- PR: lint, type checks, tests unit/contract, Postgres service container para integración, migración fresh/upgrade, E2E demo offline, build imagen, escaneo de secretos y dependencias. Subir reporte JUnit/coverage y capturas sintéticas con retención limitada. CI sin dependencias de feeds live ni credenciales.
- Workflow manual separado `source-smoke` si hay permisos: bajo volumen, sin PII, prueba directa de R01–R04 y Adif solo cuando permitido. Reportar fecha, HTTP status, schema, cantidad, timestamp/edad, hash y extracto público permitido. Fallo live se registra sin maquillar CI offline.
- Protege main y requiere checks si permisos lo permiten; si no, registra restricción. Cada PR incluye requisitos FR/NFR, cambios, riesgos, tests, capturas si UI, ADR y rollback. No autoaprobar PR con fallos. El agente no inventa aprobación humana: si no puede mergear, deja PR listo y registra bloqueo.
- Tags sugeridos `v0.1.0-beta.1`, `v0.1.0-beta.2` según iteración. Release notes: capacidades comprobadas, limitaciones, instrucciones y SHA. No etiquetar estable/producción.

## 15. Plan SDD: checkpoints y puertas de aceptación

Cada checkpoint crea `docs/checkpoints/CRM-XX.md` con alcance, dependencias, requisitos, implementación, archivos, evidencia, tests ejecutados, resultados, riesgos, ADRs, SHA y enlaces PR. Puede usarse estado PARTIAL como resumen, pero cada criterio individual debe ser PASS/FAIL/BLOCKED/NOT RUN. Ningún checkpoint se declara cerrado si falla criterio obligatorio; la beta demo puede entregarse con gates live pendientes identificados.

| CP | Dependencia | Entregable obligatorio | Gate de cierre |
|---|---|---|---|
| CRM-00 | ninguna | Repo privado, SDD, AGENTS, issues, CI básico, ADR stack | Permisos reales, CI inicial y SHA registrados |
| CRM-01 | 00 | SOURCES.md, inventario fuentes/licencias, cobertura y límites | URLs oficiales, permisos/alcance distinguidos, sin suposiciones |
| CRM-02 | 01 | Conectores Renfe R01–R06, fixtures, informe smoke | Parser offline PASS; ZIP/payload real validado para cierre live |
| CRM-03 | 01 | Adaptador Adif A01–A03 y fallback | Fixtures PASS; permiso y prueba real por estación para cierre live |
| CRM-04 | 00 | Modelo SQL, migraciones, diccionario datos | DB vacía migra; FK, enums e idempotencia probados |
| CRM-05 | 02,04; 03 para live | Resolver matching y snapshots | casos único/ambiguo/medianoche/fuera de orden PASS |
| CRM-06 | 04 | Import booking.v1 y alta manual | import transaccional, repetido y conflicto PASS |
| CRM-07 | 02,03,05,06 | Scheduler, caché, freshness, health | dedup por fuente/estación, fallo/recovery y lease PASS |
| CRM-08 | 05,07 | Eventos, outbox, comunicación persistida | secuencia A→B→A, replay y recuperación tras crash PASS |
| CRM-09 | 04,06,08 | API v1 y auth/RBAC, contrato Hermes | OpenAPI, contract tests y permisos PASS |
| CRM-10 | 09 | UI 3 entidades, dashboard, revisiones y demo | E2E flujos, teclado, errores y estados visibles PASS |
| CRM-11 | 09,10 | Mock voz y stub BTS, contratos de resultado | estados, idempotencia y cero llamadas reales PASS |
| CRM-12 | 00–11 | Suite E2E, runbook, release beta | demo offline completa, CI verde y limitaciones live publicadas |

**Orden práctico:** bootstrap + investigación; modelo e ingestión en paralelo con conectores; matching/proyección; worker/eventos; API/UI; mock; E2E. No esperar indefinidamente a Adif: usar contrato fixture para demo y marcar gate live BLOCKED. No bloquear diseño de CRM por falta de token BTS. No convertir una fase futura en requisito de cierre demo.

## 16. Test plan y requisitos no funcionales

### 16.1 Matriz mínima de pruebas

| Test | Caso | Resultado requerido |
|---|---|---|
| T01 | Import repetido mismo ID/hash | Mismo viajero/viaje; 0 duplicados |
| T02 | Mismo ID, payload distinto | 409/revisión; original intacto |
| T03 | Datos inválidos, fechas invertidas, estación ambigua | Rechazo o revisión sin activar monitorización |
| T04 | GTFS ZIP corrupto o referencias inválidas | Rollback a último import válido |
| T05 | Ceros iniciales, calendar_dates, >24h y DST | Identidad/instantes correctos |
| T06 | Dos trenes número igual distinto día o parada | No asociación cruzada |
| T07 | Dos candidatos plausibles | AMBIGUOUS, no vía ni aviso automático |
| T08 | Posición GPS inválida / falta timestamp | Rechazo de campo o UNKNOWN; no cero inventado |
| T09 | Delay negativo, cero, nulo y varias paradas | Valores distintos, ETA de parada correcta |
| T10 | Cancelación explícita / ausencia de feed / SKIPPED | Estados diferentes; no cancelar por ausencia |
| T11 | Adif columnas cambiadas, guion, HTML roto | Parser correcto o ERROR; nunca vía inventada |
| T12 | Adif llegada/salida y cambio de fecha | Match correcto por estación/sentido/servicio |
| T13 | Alerta Cercanías de estación AVE compartida | Cobertura parcial y revisión, no falsa certeza |
| T14 | Aviso desaparecido | NOT_OBSERVED, no afirmar reparación |
| T15 | Cambio 4→6→4 y replay de 4 antiguo | Dos cambios reales; replay ignorado |
| T16 | Fetch exitoso de payload sin cambio | No nueva comunicación ni snapshot por fetched_at solo |
| T17 | Caducidad de dato / caída fuente / recuperación | STALE y recuperación sin aviso duplicado |
| T18 | 429/403, timeouts, breaker, Retry-After | Backoff; no bypass ni tormenta de reintentos |
| T19 | 1000 viajes misma estación | Un poll por estación/ventana, no 1000 |
| T20 | Dos workers y crash entre persistencia/entrega | Lease/outbox; eventos no perdidos y dedup |
| T21 | Mock submit, answer, fail, timeout_unknown | Estados correctos, no retry ciego |
| T22 | Usuario sin permiso / agente accede a otro recurso | 401/403/404 según política, cero PII |
| T23 | Inyección de HTML/prompt/URL en email/alerta | Texto tratado como dato, sin ejecución/red arbitraria |
| T24 | Demo con red deshabilitada | E2E completo, cero tráfico externo |
| T25 | Viaje llega, pasajero no confirma desembarque | TRAIN_ARRIVED, progreso UNKNOWN |
| T26 | Locución y contexto asiento 8A | Texto «ocho, letra A», preferencia persistida |
| T27 | API version conflict e idempotency | No pérdida de cambios ni doble resultado |
| T28 | UI teclado, contraste, labels, zoom, errores | Sin bloqueos de uso críticos; defectos registrados |
| T29 | Beta intenta activar VOICE_LIVE | Backend rechaza y test verifica cero requests |
| T30 | Git scan + logs + artefactos | Sin secretos ni datos reales |

### 16.2 Objetivos de rendimiento y fiabilidad (beta, no SLA)

| ID | Objetivo | Medición |
|---|---|---|
| NFR-01 | 1.000 viajes activos sintéticos, 10 estaciones | Benchmark reproducible en runner con CPU/RAM reportadas |
| NFR-02 | Proyección de cambios de un feed fixture en ≤5s p95 bajo carga NFR-01 | Desde parseo hasta commit outbox; no incluye red externa |
| NFR-03 | API lectura de ficha p95 ≤500ms con 10 concurrentes sintéticos | Medir tras warmup, sin dependencia externa |
| NFR-04 | Cero eventos duplicados en pruebas de replay/crash | Constraint + suite integración |
| NFR-05 | Cero llamadas reales y cero tráfico externo en modo demo | Egress bloqueado/instrumentado en E2E |
| NFR-06 | ≥80% cobertura de módulos dominio/matching/eventos | Coverage branch report; no sustituye tests semánticos |
| NFR-07 | Sin secretos, PII real ni datos privados en repositorio | Scan + revisión manual |
| NFR-08 | Recuperación de worker tras reinicio sin perder outbox | Test integración con DB persistente |

Si objetivos no se cumplen, informar cifras reales y causas, no ajustar umbrales a posteriori sin ADR. Latencia de publicación por operador fuera de control del CRM. No medir disponibilidad de producción con un test de CI.

## 17. Definition of Done de la beta

**Beta DEMO lista** si: repo privado accesible por el propietario; SDD/README actualizados; las tres entidades funcionan con datos sintéticos; import idempotente; matching fixture; conectores desacoplados; motor de estados y eventos; simulador de comunicaciones; UI con trazabilidad; pruebas obligatorias offline PASS; CI verde; no datos reales/secretos/llamadas; instrucciones reproducibles; tag y reporte de limitaciones. Si no existe alojamiento, se distingue entrega de código de demo alojada.

**Beta LIVE de datos ferroviarios lista** solo para fuentes que tengan gate real PASS, condiciones de uso verificadas, smoke reproducible, cadencia autorizada, cobertura explícita y fallback probado. No confundir validación de JSON Renfe con validación integral de viaje o vías Adif. Mantener voz real deshabilitada. Si fuentes no verificadas, UI muestra indisponibilidad o cobertura parcial; no mezclar fixtures con live.

**Integración Hermes/TALKINGbits real** es una fase posterior: requiere API documentada, permisos, pruebas de correlación, tratamiento legal, protocolo de contacto, verificación de locución accesible y autorización expresa de llamadas. No es requisito para entregar beta DEMO.

## 18. Decisiones iniciales y cuestiones abiertas

| ID | Decisión propuesta / incógnita | Tratamiento |
|---|---|---|
| ADR-01 | GitHub privado como fuente de verdad; runtime separado | Adoptar para beta, validar permisos y propietario |
| ADR-02 | Python/FastAPI/Postgres + Jinja2/HTMX | Elección del SDD, revisar si repo ya usa stack equivalente |
| ADR-03 | Modo DEMO por defecto y VOICE_LIVE bloqueado | Obligatorio en beta |
| ADR-04 | Viaje directo AVE, tres entidades visibles | Alcance inicial; multitramos posteriores |
| ADR-05 | Polling y umbrales configurables | Hipótesis iniciales, revisar medición y límites |
| Q-01 | Formato real del email y emisor autorizado | Pendiente propietario; usar booking.v1 fixture |
| Q-02 | GTFS ZIP descargable y correspondencia tripId real | Agente valida R01/R02/R03; no inferir |
| Q-03 | API autorizada / condiciones Adif y estabilidad HTML | Gate live pendiente, fallback fixture |
| Q-04 | Cobertura de barreras físicas AVE y ubicación de equipos | R04 Cercanías; buscar canal oficial específico con Renfe/Adif |
| Q-05 | Puntos de encuentro y personal asignado | No disponibles individualmente en fuentes públicas verificadas; pedir datos autorizados |
| Q-06 | Hosting y PostgreSQL persistente | No decidido; no contratar ni desplegar público sin autorización |
| Q-07 | Propietario/organización GitHub, permisos y branch protections | Agente inspecciona; no inventar |
| Q-08 | Contrato exacto TALKINGbits y autenticación Hermes | Revisar docs autorizadas en fase integración |
| Q-09 | Base jurídica, contacto, conservación, EIPD, seguridad | Pendiente DPO/responsables; solo sintéticos inicialmente |
| Q-10 | Diseño visual definitivo, reglas de avisos y horarios | Defaults de beta sujetos a validación de usuarios |

## 19. Fuentes técnicas y referencias

Consultadas el 14/12/2026; no se garantiza disponibilidad posterior.

- Renfe Data: https://data.renfe.com/ y fichas de §4. Atribución: datos de Renfe, CC BY 4.0 en fichas consultadas, https://creativecommons.org/licenses/by/4.0/; indicar normalización y transformaciones.
- Recurso R03: https://data.renfe.com/dataset/horarios-viaje-alta-velocidad-larga-media-distancia/resource/d772c2a8-26e8-4419-b25a-5967fe279c8f
- Adif estaciones: https://www.adif.es/viajeros/estaciones ; Huesca: https://www.adif.es/w/74200-huesca ; accesibilidad: https://www.adif.es/viajeros/accesibilidad-estaciones
- GTFS Schedule: https://gtfs.org/documentation/schedule/reference/
- GTFS Realtime: https://gtfs.org/documentation/realtime/reference/
- WCAG 2.2: https://www.w3.org/TR/WCAG22/
- RGPD: https://eur-lex.europa.eu/eli/reg/2016/679/oj

## 20. Formato del informe final del agente

El agente entregará un informe de handoff con:

1. URL real de repositorio y rama main, tag, SHA, PRs e issues; si no se pudo crear, motivo exacto.
2. Estado por checkpoint y criterio, incluyendo gates live bloqueados.
3. Enlace a CI y resultados medidos, cobertura, fallos conocidos, screenshots sintéticos.
4. Demo URL solo si realmente desplegada y autorizada; si no, instrucciones de arranque y plataformas compatibles, sin prometer costes/servicios.
5. Lista de funcionalidades demostradas y de funcionalidades NO implementadas. Diferenciar DEMO/LIVE, extracción pública y datos privados, comunicación agente-CRM y llamada.
6. ADRs y decisiones que requieren revisión de Enrique. Próximos pasos: validación Adif/GTFS si faltan, email real, revisión de seguridad, integración Hermes y TALKINGbits.

**Mensaje de inicio para el agente:**

> Implementa la beta de Renfe Contigo siguiendo `docs/SDD.md`. Empieza por CRM-00, inspecciona GitHub y establece el repositorio privado. Prioriza una beta DEMO funcional con las tres entidades y contratos de datos robustos. Valida fuentes oficiales con pruebas acotadas autorizadas; si una fuente no puede validarse, conserva el conector desacoplado y marca el gate live como BLOCKED. No inventes resultados, endpoints, permisos, credenciales ni datos del viajero. No dependas de almacenamiento local persistente de Enrique. No originar llamadas reales. Avanza por PRs verificables y deja toda la evidencia en GitHub. Al concluir, proporciona enlaces reales y el informe de §20.

**Fin de especificación v1.0.**
