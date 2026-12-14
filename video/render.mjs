// Renderiza video.html a MP4: captura fotograma a fotograma y une la locución.
// Uso: node video/render.mjs <url-de-video.html> <dir-trabajo> [--capturas] [--fps 25]
//   --capturas: solo imágenes de revisión (dos por escena) en <dir-trabajo>/capturas
// Requiere FFMPEG (ruta al ejecutable) para el MP4. Salida: video/out/renfe-contigo.mp4
import { mkdirSync, writeFileSync, readFileSync, rmSync, existsSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { openBrowser } from "./cdp.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const [, , url, work, ...flags] = process.argv;
const stills = flags.includes("--capturas");
const fps = flags.includes("--fps") ? +flags[flags.indexOf("--fps") + 1] : 25;
const page = await openBrowser({ width: 1920, height: 1080, scale: 1, profile: join(work, "perfil"), port: 9391 });
await page.goto(url + "?capture&t=0", 1500);
for (let i = 0; i < 40 && !(await page.eval("window.ready === true")); i++) await page.sleep(250);
const total = await page.eval("window.TOTAL");
const frame = async (t) => {
  await page.eval(`seek(${t}); new Promise(r => setTimeout(r, 25))`);
  return page.shot("jpeg", 92);
};

if (stills) {
  const T = JSON.parse(readFileSync(join(here, "tiempos.json"), "utf8"));
  const dir = join(work, "capturas");
  rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
  let n = 0;
  for (const e of T.escenas) for (const k of [0.5, 0.96]) {
    writeFileSync(join(dir, `${String(++n).padStart(2, "0")}.jpg`), await frame(e.inicio + e.voz_s * k));
  }
  console.log("capturas:", n, "en", dir);
  page.close();
} else {
  const dir = join(work, "fotogramas");
  rmSync(dir, { recursive: true, force: true }); mkdirSync(dir, { recursive: true });
  const n = Math.ceil(total * fps), t0 = Date.now();
  for (let f = 0; f < n; f++) {
    writeFileSync(join(dir, `f_${String(f).padStart(5, "0")}.jpg`), await frame(f / fps));
    if (f % 150 === 0) console.log(`fotograma ${f}/${n} · ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  }
  page.close();
  const out = join(here, "out"); mkdirSync(out, { recursive: true });
  const audio = join(here, "voz", "narracion.wav");
  const args = ["-y", "-loglevel", "error", "-framerate", String(fps), "-i", join(dir, "f_%05d.jpg")];
  if (existsSync(audio)) args.push("-i", audio);
  // Rango de color de vídeo estándar (no el de JPEG) para que se vea igual en cualquier reproductor.
  args.push("-vf", "scale=out_range=tv,format=yuv420p", "-color_range", "tv", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-r", String(fps));
  if (existsSync(audio)) args.push("-c:a", "aac", "-b:a", "192k", "-shortest");
  args.push("-movflags", "+faststart", join(out, "renfe-contigo.mp4"));
  const r = spawnSync(process.env.FFMPEG || "ffmpeg", args, { stdio: "inherit" });
  console.log(r.status === 0 ? `MP4 listo: ${join(out, "renfe-contigo.mp4")} (${total.toFixed(1)} s)` : "ffmpeg falló");
}
