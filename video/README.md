# Vídeo explicativo del CRM

Vídeo horizontal (1920×1080) con locución de ElevenLabs y capturas reales del CRM.
Sin dependencias de npm: solo Node 22+, Python y un Edge o Chrome instalado.

## Cómo funciona

1. `guion.json` tiene el guion por escenas (`locucion`) y la configuración de la voz.
2. `voz.py` pide a ElevenLabs el audio de cada escena y el instante de cada palabra, y
   escribe `voz/NN-id.mp3`, `voz/narracion.wav` y `tiempos.json`.
3. `video.html` dibuja las escenas. Cada escena dura lo que dura su voz y cada pieza entra
   cuando se dice una palabra (`data-cue="palabra"`) o a los N segundos (`data-at`).
4. `render.mjs` abre `video.html` en un navegador sin ventana, captura fotograma a
   fotograma y une la locución con ffmpeg en `out/renfe-contigo.mp4`.

## Comandos (desde la raíz del repo)

```bash
python video/voz.py --env RUTA/.env            # voz (gasta créditos de ElevenLabs)
python video/voz.py --env RUTA/.env --faltan   # solo las escenas cuyo texto ha cambiado
python video/voz.py --proveedor estimado       # sin audio, para maquetar
python -m http.server 8790                     # sirve el repo; el vídeo está en /video/video.html
node video/render.mjs http://localhost:8790/video/video.html TMP --capturas   # 2 imágenes por escena
FFMPEG=ruta/a/ffmpeg node video/render.mjs http://localhost:8790/video/video.html TMP
```

`TMP` es una carpeta de trabajo fuera del repo. La clave `ELEVENLABS_API_KEY` se lee de la
variable de entorno o del archivo `--env`; no se guarda ni se muestra.

## Capturas del CRM

`captura.mjs` entra en una instancia del CRM en marcha y guarda pantallas reales en `img/`
junto con `rects.json` (posición de cada bloque, para colocar los resaltados).

```bash
node video/captura.mjs plan.json video/img TMP/perfil
```

Las pantallas en vivo muestran datos reales de Renfe del 14/12/2026 con viajeros ficticios;
las de la demo usan datos sintéticos. La llamada del vídeo es simulada.
