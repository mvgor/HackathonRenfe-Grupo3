// Captura pantallas reales del CRM para el vídeo.
// Uso: node video/captura.mjs <plan.json> <dir-salida> <dir-perfil-navegador>
// plan.json: { "instancias": { "live": {"url": "...", "login": "ruta/al/login.txt"} },
//              "capturas": [ {"n": "viajes", "en": "live", "ruta": "/viajes", "hasta": "Texto de un titular"} ] }
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { openBrowser } from "./cdp.mjs";

const [, , planPath, outDir, profile] = process.argv;
const plan = JSON.parse(readFileSync(planPath, "utf8"));
mkdirSync(outDir, { recursive: true });
// 1440x810 a escala 1,333 = imágenes de 1920x1080 con la interfaz bien legible.
const page = await openBrowser({ width: 1440, height: 810, scale: 4 / 3, profile });

async function login(inst) {
  const txt = readFileSync(inst.login, "utf8");
  const user = /usuario:\s*(\S+)/.exec(txt)[1];
  const pass = /contrasena:\s*(\S+)/.exec(txt)[1];
  await page.goto(inst.url + "/login");
  for (let i = 0; i < 12 && !(await page.eval("!!document.querySelector('input[type=password]')")); i++) await page.sleep(250);
  if (!(await page.eval("!!document.querySelector('input[type=password]')"))) return; // sesión ya iniciada
  await page.eval(`(() => { const f = [...document.forms].find(f => f.querySelector('input[type=password]'));
    f.querySelector('input[type=text],input:not([type])').value = ${JSON.stringify(user)};
    f.querySelector('input[type=password]').value = ${JSON.stringify(pass)}; f.requestSubmit(); })()`);
  await page.sleep(1200);
}

const meta = {};
let actual = null;
for (const c of plan.capturas) {
  const inst = plan.instancias[c.en];
  if (actual !== c.en) { await login(inst); actual = c.en; }
  await page.goto(inst.url + c.ruta, 1100);
  if (c.hasta) {
    await page.eval(`(() => { const h = [...document.querySelectorAll('h1,h2,h3')].find(h => h.innerText.includes(${JSON.stringify(c.hasta)}));
      if (h) { h.scrollIntoView({block: 'start'}); window.scrollBy(0, ${-(c.margen ?? 150)}); } })()`);
    await page.sleep(300);
  }
  // Rectángulos (en píxeles de la imagen) de los bloques que el vídeo puede resaltar.
  meta[c.n] = await page.eval(`(() => { const k = 4 / 3, out = {};
    for (const h of document.querySelectorAll('h1,h2,h3')) { const box = h.closest('section,article,.card') || h;
      const r = box.getBoundingClientRect(); if (r.bottom < 0 || r.top > innerHeight) continue;
      out[h.innerText.trim().slice(0, 40)] = [r.left, r.top, r.width, r.height].map(v => Math.round(v * k)); }
    return out; })()`);
  writeFileSync(`${outDir}/${c.n}.jpg`, await page.shot("jpeg", 93));
  console.log("captura", c.n);
}
writeFileSync(`${outDir}/rects.json`, JSON.stringify(meta, null, 1));
page.close();
