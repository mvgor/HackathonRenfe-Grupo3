// Control mínimo de un navegador sin ventana por el protocolo DevTools (sin dependencias).
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";

const BROWSERS = [
  process.env.BROWSER_PATH,
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
].filter(Boolean);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function openBrowser({ width, height, scale = 1, port = 9388, profile }) {
  const exe = BROWSERS.find((p) => existsSync(p));
  if (!exe) throw new Error("No se encontró Edge ni Chrome; define BROWSER_PATH");
  const proc = spawn(exe, [
    "--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    `--window-size=${width},${height}`, "--hide-scrollbars", "--no-first-run", "--disable-extensions",
    "--disable-background-timer-throttling", "--disable-renderer-backgrounding", "--disable-gpu",
    ...(process.env.BROWSER_ARGS ? process.env.BROWSER_ARGS.split(" ") : []), "about:blank",
  ], { stdio: "ignore" });
  let target;
  for (let i = 0; i < 60 && !target; i++) {
    await sleep(250);
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      target = list.find((t) => t.type === "page");
    } catch { /* aún arrancando */ }
  }
  if (!target) { proc.kill(); throw new Error("No se pudo conectar con el navegador"); }
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
  };
  const send = (method, params = {}) => new Promise((res) => {
    const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params }));
  });
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: scale, mobile: false });
  await send("Page.enable");
  const page = {
    send, sleep,
    async goto(url, wait = 900) { await send("Page.navigate", { url }); await sleep(wait); },
    async eval(expression) {
      const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
      if (r.result?.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || "error en la página");
      return r.result?.result?.value;
    },
    async shot(format = "jpeg", quality = 92) {
      const r = await send("Page.captureScreenshot", format === "png" ? { format } : { format, quality });
      return Buffer.from(r.result.data, "base64");
    },
    close() {
      try { ws.close(); } catch { /* nada */ }
      // En Windows, kill() deja vivos los procesos hijos del navegador: se cierra el árbol entero.
      if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(proc.pid), "/T", "/F"], { stdio: "ignore" });
      else proc.kill();
    },
  };
  return page;
}
