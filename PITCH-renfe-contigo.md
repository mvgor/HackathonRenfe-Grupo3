# Renfe Contigo · Guía del pitch

Hackathon Renfe · Reto 3 (accesibilidad e inclusión digital) · Grupo 3
Preparado el 14/12/2026 a partir de la conversación grabada a las 12:30 y de lo construido hoy.

> **Regla de la organización:** máximo **8 diapositivas, sin contar la portada**, en PowerPoint.

---

## 1. La idea en una frase

**Renfe Contigo llama por teléfono al viajero que no puede leer una pantalla y le cuenta, con
voz natural, lo que pasa con su tren: antes de salir de casa, en la estación y durante el viaje.**

Versión de diez segundos para abrir o cerrar:

> «Una llamada de teléfono la sabe coger todo el mundo. Ahí no hay brecha digital.»

## 2. El problema

- Renfe ya avisa de retrasos y cambios, pero por canales que hay que **leer**: la app, el
  WhatsApp, el panel de la estación.
- Para una persona ciega, con baja visión o con poca soltura digital, ese aviso llega tarde o
  no llega.
- El servicio de asistencia en estación (Acerca, antes Atendo) funciona bien, pero solo
  acompaña **dentro de la estación**: desde que llegas hasta que subes al tren, y en destino.
  Antes de llegar y durante el viaje no hay nada. Esto es lo que nos trasladaron desde la ONCE.

**La historia para contarlo** (real, de un miembro del equipo): padre e hijo van a la estación
por separado. Al hijo le llega un WhatsApp en el taxi: el tren sale con 25 minutos de retraso.
Va tranquilo. El padre recibió el mismo mensaje, pero leerlo le supone sacar las gafas y
desbloquear el móvil al tercer intento. Llega angustiado, convencido de que pierden el tren.
Mismo aviso, dos viajes distintos.

## 3. La solución

Un **agente de voz con inteligencia artificial** conectado a un **CRM** que sigue cada viaje.
No es una locución grabada: se puede hablar con él.

| Momento | Qué hace |
|---|---|
| Una hora antes de la salida | Llama al viajero. Le dice si hay retraso, su coche y su asiento, y si tiene asistencia solicitada. Le pregunta si quiere que le vuelva a llamar si algo cambia |
| Si algo cambia | Vuelve a llamar: cambio de vía, retraso mayor del esperado |
| Antes de llegar a destino | Hora estimada de llegada y, cuando el dato exista, la vía |
| En cualquier momento | El viajero puede preguntar. Ejemplo de las pruebas: «¿Puedo llevar mi perro guía?» «Sí.» «¿Y un caimán en transportín?» «No, los animales exóticos no están permitidos.» |

Cómo habla: despacio, con los números en letra («vía seis», «doce minutos») y repitiendo lo
crítico. El asiento 8A se dice «ocho, letra A».

## 4. Cómo funciona por dentro

```
Reserva ──► CRM ◄── Datos de Renfe (horarios, posición del tren, retrasos, avisos)
             │
             ├─ detecta el cambio y decide si es urgente
             ▼
       Agente de voz ──► llamada al viajero ──► lo que responde vuelve al CRM
```

Cadena de la llamada: identificación del llamante en pantalla (branded call) → filtro de ruido
ambiente → voz a texto → modelo de lenguaje con el contexto del CRM → texto a voz.

**Tres reglas del producto que conviene decir en voz alta**, porque es lo que da confianza:

1. **No inventa.** Si un dato no se conoce, dice que no se conoce. Nunca se inventa una vía.
2. **Cada dato lleva su fuente y su hora.** Reserva, horario programado, dato observado y
   estimación se distinguen.
3. **No avisa dos veces de lo mismo.** Compara cada dato nuevo con lo último que comunicó.

## 5. Qué hay construido hoy

Separar con claridad lo que se puede enseñar de lo que es siguiente paso. Un jurado técnico
valora más un «esto funciona y esto no todavía» que una promesa redonda.

| Pieza | Estado hoy |
|---|---|
| CRM web (viajeros, viajes, comunicaciones) con la identidad de Renfe | **Funciona.** Se puede enseñar en directo |
| Datos reales de Renfe en vivo (horarios, posición, retrasos, avisos) | **Funciona.** Se consultan cada 30 segundos |
| Diez viajeros de prueba sobre trenes AVE reales del 14/12/2026 | **Funciona.** Nueve trenes confirmados contra el horario real y uno corregido |
| Detección de retrasos y cambios, con prioridad y sin duplicados | **Funciona** (guion de demostración de 17 pasos) |
| Estado de cada trayecto: pendiente, embarque, en curso, llegada próxima, finalizado | **Funciona**, indicando en qué evidencia se basa |
| Contexto que el CRM entrega al agente de voz para cada viajero | **Preparado.** Falta terminar la conexión de formato con el agente |
| Agente de voz conversacional | **En pruebas por el equipo.** Dentro del CRM la llamada es simulada |
| Vías y andenes (Adif) | **No disponible.** Adif deniega el acceso automatizado; hace falta un canal autorizado |
| Ascensores y escaleras averiadas | **Parcial.** Los avisos públicos de Renfe son de Cercanías, no de alta velocidad |
| Vídeo explicativo de 57 segundos con locución | **Hecho** |

## 6. Por qué le interesa a Renfe

Empezamos por un nicho (viajeros que necesitan asistencia, en trenes con reserva: alta
velocidad y media distancia), pero el mismo sistema escala en dos direcciones.

- **Horizontal: volumen.** Un agente puede atender muchas llamadas a la vez, a una fracción
  del coste de un centro de atención.
- **Vertical: más servicios.** Lo que hoy acompaña a un viajero ciego mañana sirve para
  cualquier incidencia.

Tres escenarios para el jurado:

1. **Incidencia masiva.** Se cancela o se retrasa una franja entera. El sistema llama a todos
   los afectados. La imagen para contarlo: cuando la televisión llega a la estación por la
   noche, las colas de los competidores están llenas de gente enfadada y la de Renfe está
   vacía, porque cada viajero ya sabe qué pasa con su tren.
2. **Respaldo del centro de atención.** En picos de demanda el agente también **recibe**
   llamadas. Nadie espera media hora al teléfono ni se va a la estación porque cree que es más
   rápido que llamar.
3. **Idiomas.** Puede descolgar en el idioma del prefijo del número que llama. Es una
   capacidad de la tecnología, no algo que hagamos hoy: decirlo como futuro.

## 7. La presentación: portada + 8 diapositivas

Una idea por diapositiva. Poco texto: el texto lo pone quien habla.

| N.º | Titular en pantalla | Qué se cuenta | Qué se ve |
|---|---|---|---|
| Portada | Renfe Contigo | Nombre, reto y equipo | Logotipo, una línea: «Tu viaje, contado por voz» |
| 1 | «Papá, han mandado un WhatsApp» | La historia del padre. Mismo aviso, dos viajes distintos | Un móvil con el aviso y, al lado, un panel de salidas borroso |
| 2 | El aviso existe. No llega a todos | Personas ciegas, con baja visión o con brecha digital. La asistencia actual solo cubre la estación | Línea del viaje: casa → estación → tren → destino, con el tramo cubierto hoy y los huecos |
| 3 | Una llamada la coge todo el mundo | La solución: un agente de voz que llama, informa y escucha | El teléfono sonando con «Renfe Contigo» y una frase del agente |
| 4 | Así acompaña el viaje | Una hora antes, si algo cambia, antes de llegar | Tres momentos en una línea de tiempo |
| 5 | Datos reales, sin inventar | El CRM: datos de Renfe cada 30 segundos, fuente y hora de cada dato | Captura real del CRM con un tren en curso |
| 6 | **Demo** | Enseñar el CRM en vivo y, si da tiempo, una llamada | El CRM en directo o el vídeo de 57 segundos |
| 7 | De un nicho a toda la red | Escala horizontal y vertical; incidencias masivas; respaldo del centro de atención | Tres iconos con una cifra cada uno (solo cifras confirmadas) |
| 8 | Lo que hay hoy y lo que pedimos | Qué funciona, qué falta y qué necesitamos de Renfe y Adif | Dos columnas: «Hecho» y «Siguiente paso». Cierre con la frase de la sección 1 |

### Notas de diseño

- **Color:** morado corporativo `#5B064B` como único color de marca; blanco y gris muy claro
  de fondo; ámbar para retrasos y rojo solo para lo urgente.
- **Tipografía:** una sola familia sin serifa, titulares grandes (mínimo 40 pt) y cuerpo
  nunca por debajo de 24 pt. Si no se lee desde el fondo de la sala, sobra.
- **Accesibilidad del propio pitch:** es un reto de accesibilidad, así que la presentación
  tiene que dar ejemplo. Contraste alto, nada que dependa solo del color, y quien habla
  describe en voz alta lo que aparece en pantalla.
- **Capturas reales** del CRM mejor que maquetas: demuestran que existe.
- **Una cifra por diapositiva** como máximo, grande.
- El logotipo de Renfe es marca de su titular: úsese el del kit de la organización si lo hay.

## 8. Guion del speech

Pensado para unos cinco minutos; ajustar al tiempo que dé la organización (no consta en la
grabación).

| Tiempo | Diapositiva | Qué se dice |
|---|---|---|
| 0:00 | 1 | La historia del padre, en primera persona. Sin presentar al equipo todavía |
| 0:40 | 2 | «El aviso existía. El problema es que hay que leerlo.» Quiénes se quedan fuera y qué nos dijo la ONCE |
| 1:10 | 3 | «Una llamada de teléfono la sabe coger todo el mundo.» Qué es Renfe Contigo |
| 1:40 | 4 | Los tres momentos del viaje. Cómo habla: despacio, números en letra, repite lo crítico |
| 2:15 | 5 | El CRM y las tres reglas: no inventa, cada dato con su fuente, no repite avisos |
| 2:45 | 6 | Demo |
| 4:00 | 7 | Del nicho a toda la red: incidencias masivas y respaldo del centro de atención |
| 4:35 | 8 | Qué funciona hoy, qué falta y qué pedimos. Cierre con la frase |

## 9. La demo

**Plan principal (unos 75 segundos):**

1. CRM en vivo, lista de viajes: diez viajeros sobre trenes reales, cada uno con su estado.
2. Abrir un tren en curso: retraso real, próximas paradas, y de cada dato su fuente y su hora.
3. Enseñar el bloque «Necesidades de accesibilidad» y el contexto que recibe el agente.
4. Si el agente de voz está listo: que llame a un miembro del equipo y preguntarle algo.

**Planes de reserva, por orden:**

- Si falla la red: el modo demo del CRM funciona sin conexión y recorre retraso, vía 4, cambio
  urgente a vía 6 y llamada.
- Si falla todo: el vídeo de 57 segundos.

**Riesgo conocido:** el ruido de la sala. En las pruebas el agente escuchaba a todo el mundo
hasta ajustar el filtro de ruido. Probar la llamada en la sala real antes de salir, con el
teléfono cerca de la boca, y tener decidido de antemano quién corta si no funciona.

## 10. Preguntas difíciles

| Pregunta | Respuesta |
|---|---|
| ¿De dónde sale la vía? | De Adif. Hoy su web deniega el acceso automatizado, así que en vivo aparece como «no disponible» y no la inventamos. Necesitamos un canal autorizado |
| ¿Y si la IA se equivoca? | El agente solo dice lo que hay en el CRM, con su fuente y su vigencia. Si un dato caduca o hay dos fuentes que se contradicen, no lo afirma y remite al personal de la estación |
| ¿Qué pasa con los datos de discapacidad? | Guardamos necesidades funcionales (por ejemplo, «repetir los datos críticos»), no diagnósticos. Toda la prueba usa datos ficticios. El uso real requiere revisión del delegado de protección de datos |
| ¿Hace llamadas reales? | El agente de voz está en pruebas. En el CRM de la beta las llamadas son simuladas y la voz real está bloqueada a propósito hasta tener autorización |
| ¿Sustituye a Acerca? | No. Lo completa: cubre el antes y el durante, que hoy no cubre nadie |
| ¿Puede comprar o cambiar billetes? | No en esta versión. Haría falta una integración oficial con los sistemas de venta |
| ¿Cuánto cuesta? | Dar solo la cifra que tengamos confirmada (ver sección 11) |

## 11. Antes de decirlo en público

Cosas que salieron en la conversación y que **hay que confirmar o matizar**:

- **Coste por minuto del agente.** En la grabación no se entiende la cifra. Confirmarla con
  quien lleva la parte de voz antes de ponerla en una diapositiva.
- **Tamaño y coste del centro de atención** (300–400 agentes, coste por persona). Son datos
  que comentó de palabra la persona de Renfe. No atribuirlos ni proyectarlos sin su permiso;
  mejor decir «un centro de atención de cientos de personas».
- **Tecnología interna de Renfe** (centralitas y proveedores que se mencionaron). Es
  información interna: fuera de las diapositivas.
- **«Operar con la mitad de personas».** Es una hipótesis, no un resultado. Decir «ajustar el
  dimensionamiento en picos», no prometer un recorte.
- **«Te recomiendo que cojas la escalera mecánica».** No prometer rutas alternativas a una
  persona ciega: el propio diseño lo prohíbe si la seguridad de la ruta no está confirmada.
  Decir «le avisa de que el ascensor está averiado y le remite al personal de asistencia».
- **«Si no tiene la asistencia contratada, se le ofrece».** Hoy el sistema informa del estado
  de la asistencia; no la solicita ni la confirma en nombre del viajero.
- **Idiomas por prefijo.** Es capacidad de la tecnología, no funciona hoy. Decirlo en futuro.
- **Nombres propios.** La transcripción automática escribe mal algunos: es Acerca (antes
  Atendo), y la referencia a quien nos orientó es la ONCE.

## 12. Qué pedimos

- Un **canal autorizado con Adif** para vías y estado de ascensores y escaleras.
- El **formato real del correo de confirmación** de Renfe, para que la reserva entre sola.
- Una **prueba piloto** con un grupo pequeño de viajeros, de la mano de la ONCE.

---

*Origen: transcripción automática en local de la grabación del 14/12/2026 a las 12:30
(faster-whisper, modelo large-v3-turbo; 14 minutos). Guardada en `transcripcion.txt`, junto a
este documento. Puede contener errores de reconocimiento.*
