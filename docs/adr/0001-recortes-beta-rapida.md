# ADR-0001 · Recortes de la beta rápida respecto al SDD

**Fecha:** 14/12/2026 · **Estado:** adoptada para el hackathon

## Contexto

`docs/SDD.md` describe una beta con 13 checkpoints. El equipo dispone de muy poco tiempo y
necesita un mockup funcional que recorra el guion DEMO-01 de principio a fin.

## Decisión

Se construye solo el camino de la demo. Desviaciones respecto al SDD:

| SDD | Beta rápida | Motivo |
|---|---|---|
| Repositorio privado `renfe-contigo-crm` | Repositorio del hackathon (público) | Es el repo del equipo; solo contiene datos sintéticos |
| PostgreSQL 16 + Alembic | SQLite + `create_all`; modelos portables | Arranque sin infraestructura |
| Python 3.12 | Python 3.12 o superior (probado con 3.13) | Versión disponible |
| Procesos `web` + `worker` con lease | Un solo proceso; el avance del reloj demo dispara el ciclo | Sin scheduler que operar |
| Adaptadores asíncronos | Adaptadores síncronos | Sencillez |
| Jinja2 + HTMX | Jinja2 + CSS y JS propios | Sin dependencias de CDN |
| RBAC completo y rotación de tokens | Usuario demo y token de servicio generados al arrancar | Suficiente para la demo |
| Adif A01–A03 real | Datos de ejemplo en la demo; en live queda pendiente (`ADIF_CHANNEL_PENDING`) | La integración se hará por un canal autorizado con Adif (fase 2). Hasta entonces las vías no se muestran ni se inventan |
| Renfe R02–R04 real | Modo live **activo y probado** (posiciones, trip updates, avisos) | Smoke real 14/12/2026; sin `startDate`: el día se resuelve con el horario |
| R01 GTFS real, R05/R06 | Import del GTFS real AV/LD (caché 24 h, cp1252, inserción masiva) | Verificado con el ZIP real |
| Proceso `worker` | Hilo de sondeo dentro del proceso web en LIVE | Sin infraestructura extra |
| Matching estricto por trip_id | Variantes del mismo tren con mismas horas = MATCHED con `alias_trip_ids` | Renfe publica varias variantes activas del mismo número |
| 30 pruebas + NFR | Una prueba de humo por módulo y el guion DEMO-01 | Tiempo |
| PR pequeños, issue y documento por checkpoint | Commits en `main` | Decisión del equipo |
| Docker Compose, DEMO-02 y DEMO-03 | Fuera | Tiempo |

## Lo que no se rebaja

Solo datos sintéticos; sin secretos en el repo; voz real prohibida en backend
(`VOICE_LIVE_ENABLED=true` impide arrancar); modo demo sin red externa; no se inventan vías,
asistencia ni tiempos; cada hecho lleva fuente, tipo y vigencia.

## Consecuencias

No es apto para datos reales ni para producción. Antes de cualquier uso real hay que
retomar los checkpoints del SDD marcados aquí como recortados.
