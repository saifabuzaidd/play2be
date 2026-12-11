// usage: node browser_check.js <edge> <baseUrl> <sessions.json>   (Node 24: global fetch + WebSocket)
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const [edge, base, sessFile] = process.argv.slice(2);
const sessions = JSON.parse(fs.readFileSync(sessFile, "utf8"));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "p2b_edge_"));
  const proc = spawn(edge, ["--headless=new", "--disable-gpu", "--no-first-run", "--remote-debugging-port=9333", "--user-data-dir=" + profile, "about:blank"], { stdio: "ignore" });
  const report = { roles: {}, errors: [] };
  try {
    let targets = null;
    for (let i = 0; i < 40 && !targets; i++) { try { targets = await (await fetch("http://127.0.0.1:9333/json/list")).json(); } catch (e) { await sleep(500); } }
    const page = targets.find((t) => t.type === "page");
    const ws = new WebSocket(page.webSocketDebuggerUrl);
    await new Promise((r) => (ws.onopen = r));
    let id = 0; const pending = new Map(); let current = "boot";
    ws.onmessage = (m) => {
      const d = JSON.parse(m.data);
      if (d.id && pending.has(d.id)) { pending.get(d.id)(d.result || d.error); pending.delete(d.id); return; }
      if (d.method === "Runtime.exceptionThrown") report.errors.push(current + ": exception " + (d.params.exceptionDetails.exception ? d.params.exceptionDetails.exception.description : d.params.exceptionDetails.text));
      if (d.method === "Runtime.consoleAPICalled" && d.params.type === "error") report.errors.push(current + ": console.error " + d.params.args.map((a) => a.value || a.description).join(" "));
      if (d.method === "Log.entryAdded" && d.params.entry.level === "error" && !/favicon/.test(d.params.entry.url || "")) report.errors.push(current + ": log " + d.params.entry.text + " " + (d.params.entry.url || ""));
    };
    const send = (method, params) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params: params || {} })); });
    const ev = async (expr) => (await send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true })).result.value;
    await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
    const load = async () => { await send("Page.navigate", { url: base + "/" }); await sleep(2500); };

    current = "login";
    await ev("sessionStorage.clear()"); await load();
    report.roles.login = { dir: await ev("document.documentElement.dir"), lang: await ev("document.documentElement.lang"), downloadBtn: await ev("(document.getElementById('download-btn')||{}).textContent"), loginCard: await ev("!!document.querySelector('#view select')"), roleOptions: await ev("document.querySelectorAll('#view select option').length") };

    for (const [role, sess] of Object.entries(sessions)) {
      current = role;
      await ev("sessionStorage.setItem('p2b_session', " + JSON.stringify(JSON.stringify(sess)) + ")"); await load();
      const tabs = await ev("document.querySelectorAll('#nav button').length");
      const info = { dir: await ev("getComputedStyle(document.body).direction"), tabs, tabResults: [] };
      for (let i = 0; i < tabs; i++) {
        await ev("document.querySelectorAll('#nav button')[" + i + "].click()"); await sleep(1800);
        info.tabResults.push({ label: await ev("document.querySelectorAll('#nav button')[" + i + "].textContent"), chars: await ev("document.getElementById('view').innerText.length"), toastError: await ev("(()=>{const t=document.getElementById('toast');return t && !t.hidden && t.classList.contains('err') ? t.textContent : ''})()") });
      }
      report.roles[role] = info;
    }
    ws.close();
  } finally { proc.kill(); }
  console.log(JSON.stringify(report));
})().catch((e) => { console.log(JSON.stringify({ fatal: String(e) })); process.exit(2); });
