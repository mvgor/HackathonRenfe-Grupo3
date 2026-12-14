"""Genera la locución del vídeo y los tiempos por palabra.

    python video/voz.py --env RUTA/.env            # ElevenLabs (gasta créditos)
    python video/voz.py --proveedor estimado        # sin audio: tiempos aproximados para maquetar
    python video/voz.py --env RUTA/.env --faltan    # solo las escenas cuyo texto ha cambiado

La clave se lee de ELEVENLABS_API_KEY (variable de entorno o archivo --env). No se imprime
ni se guarda en ningún sitio. Salidas: video/voz/NN-id.mp3, video/voz/narracion.wav y
video/tiempos.json.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

AQUI = Path(__file__).parent
VOZ = AQUI / "voz"
API = "https://api.elevenlabs.io/v1/text-to-speech/{voz}/with-timestamps?output_format=mp3_44100_128"
RATE = 44100


def ffmpeg() -> str:
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return "ffmpeg"


def leer_clave(env: str | None) -> str:
    clave = os.environ.get("ELEVENLABS_API_KEY", "")
    if not clave and env:
        for linea in Path(env).read_text(encoding="utf-8").splitlines():
            if linea.strip().startswith("ELEVENLABS_API_KEY"):
                clave = linea.split("=", 1)[1].strip().strip("\"'")
    if not clave:
        sys.exit("Falta ELEVENLABS_API_KEY (variable de entorno o --env RUTA/.env)")
    return clave


def texto_hablado(locucion: str, diccion: dict[str, str]) -> tuple[str, list[tuple[str, int, int]]]:
    """Aplica la dicción palabra a palabra y devuelve el texto y el tramo de cada palabra."""
    trozos, tramos, pos = [], [], 0
    for palabra in locucion.split():
        nucleo = palabra.strip(".,;:!?¡¿«»\"()")
        dicha = palabra.replace(nucleo, diccion[nucleo]) if nucleo in diccion else palabra
        tramos.append((palabra, pos, pos + len(dicha)))
        trozos.append(dicha)
        pos += len(dicha) + 1
    return " ".join(trozos), tramos


def a_wav(mp3: Path, wav: Path) -> float:
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", str(RATE),
                    "-c:a", "pcm_s16le", str(wav)], check=True)
    with wave.open(str(wav)) as w:
        return w.getnframes() / w.getframerate()


def elevenlabs(texto: str, cfg: dict, clave: str, antes: str, despues: str) -> tuple[bytes, dict]:
    import httpx

    cuerpo = {"text": texto, "model_id": cfg["modelo"], "voice_settings": cfg.get("ajustes", {}),
              "previous_text": antes or None, "next_text": despues or None}
    r = httpx.post(API.format(voz=cfg["voz_id"]), headers={"xi-api-key": clave},
                   json={k: v for k, v in cuerpo.items() if v is not None}, timeout=120)
    if r.status_code != 200:
        sys.exit(f"ElevenLabs respondió {r.status_code}: {r.text[:300]}")
    datos = r.json()
    return base64.b64decode(datos["audio_base64"]), datos.get("alignment") or {}


def palabras_de(tramos, alineacion: dict, duracion: float, n_chars: int) -> list[dict]:
    ini = alineacion.get("character_start_times_seconds") or []
    fin = alineacion.get("character_end_times_seconds") or []
    exacto = len(ini) == n_chars and len(fin) == n_chars
    out = []
    for palabra, a, b in tramos:
        if exacto:
            s, e = ini[a], fin[b - 1]
        else:  # reparto proporcional a los caracteres
            s, e = duracion * a / n_chars, duracion * b / n_chars
        out.append({"w": palabra, "s": round(s, 3), "e": round(e, 3)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env")
    ap.add_argument("--proveedor", choices=["elevenlabs", "estimado"], default="elevenlabs")
    ap.add_argument("--voz", help="ID de voz de ElevenLabs (por defecto, la del guion)")
    ap.add_argument("--faltan", action="store_true", help="no regraba las escenas sin cambios")
    args = ap.parse_args()

    guion = json.loads((AQUI / "guion.json").read_text(encoding="utf-8"))
    cfg = guion["voz"]
    if args.voz:
        cfg["voz_id"] = args.voz
    VOZ.mkdir(exist_ok=True)
    previo = {}
    if (AQUI / "tiempos.json").exists():
        previo = {e["id"]: e for e in json.loads((AQUI / "tiempos.json").read_text(encoding="utf-8"))["escenas"]}
    clave = leer_clave(args.env) if args.proveedor == "elevenlabs" else ""

    escenas, pcm, t = [], bytearray(), cfg["entrada_s"]
    silencio = lambda s: b"\x00\x00" * int(RATE * s)  # noqa: E731
    pcm += silencio(cfg["entrada_s"])
    textos = [e["locucion"] for e in guion["escenas"]]
    for i, esc in enumerate(guion["escenas"]):
        hablado, tramos = texto_hablado(esc["locucion"], cfg.get("diccion", {}))
        huella = hashlib.sha256(f'{cfg["voz_id"]}|{cfg["modelo"]}|{hablado}'.encode()).hexdigest()[:16]
        mp3, wav = VOZ / f"{i + 1:02d}-{esc['id']}.mp3", VOZ / f"{i + 1:02d}-{esc['id']}.wav"
        ant = previo.get(esc["id"], {})
        if args.proveedor == "estimado":
            dur = max(1.5, len(hablado.split()) / 2.55)
            palabras = palabras_de(tramos, {}, dur, len(hablado))
            proveedor = "estimado"
        elif args.faltan and ant.get("huella") == huella and ant.get("proveedor") == "elevenlabs" and mp3.exists():
            dur, palabras, proveedor = a_wav(mp3, wav), ant["palabras"], "elevenlabs"
            print(f"  {esc['id']}: sin cambios")
        else:
            audio, alineacion = elevenlabs(hablado, cfg, clave, textos[i - 1] if i else "",
                                           textos[i + 1] if i + 1 < len(textos) else "")
            mp3.write_bytes(audio)
            dur = a_wav(mp3, wav)
            palabras = palabras_de(tramos, alineacion, dur, len(hablado))
            proveedor = "elevenlabs"
            print(f"  {esc['id']}: {dur:.2f} s, {len(hablado)} caracteres")
        if proveedor == "elevenlabs":
            with wave.open(str(wav)) as w:
                pcm += w.readframes(w.getnframes())
        else:
            pcm += silencio(dur)
        pcm += silencio(cfg["pausa_s"])
        escenas.append({"id": esc["id"], "inicio": round(t, 3), "duracion": round(dur + cfg["pausa_s"], 3),
                        "voz_s": round(dur, 3), "huella": huella, "proveedor": proveedor, "palabras": palabras})
        t += dur + cfg["pausa_s"]
    pcm += silencio(cfg["salida_s"])
    total = round(t + cfg["salida_s"], 3)
    with wave.open(str(VOZ / "narracion.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(pcm))
    for f in VOZ.glob("[0-9][0-9]-*.wav"):
        f.unlink()
    (AQUI / "tiempos.json").write_text(
        json.dumps({"total": total, "escenas": escenas}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Total: {total:.1f} s · {sum(len(e['palabras']) for e in escenas)} palabras · tiempos.json escrito")


if __name__ == "__main__":
    main()
