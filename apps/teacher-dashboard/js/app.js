/* Role router, session bootstrap and shared UI helpers (no innerHTML with server data). */
(function () {
  "use strict";
  const { api, session } = window.P2B;

  const AXES = ["engineering", "logic", "creativity", "mathematics", "planning"];
  const AXIS_AR = { engineering: "هندسة", logic: "منطق", creativity: "إبداع", mathematics: "رياضيات", planning: "تخطيط" };
  const GRADES = { g4: "الصف الرابع الابتدائي", g5: "الصف الخامس الابتدائي", g6: "الصف السادس الابتدائي", g7: "الصف الأول الإعدادي" };
  const SUBJECTS = { sci: "علوم", math: "رياضيات", soc: "دراسات اجتماعية", ict: "حاسب آلي" };

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") el.className = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (v === true) el.setAttribute(k, "");
      else if (v !== false && v !== null && v !== undefined) el.setAttribute(k, v);
    }
    for (const kid of kids.flat()) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }

  let toastTimer = null;
  function toast(msg, isErr) {
    const t = document.getElementById("toast");
    t.textContent = msg; t.className = "toast" + (isErr ? " err" : ""); t.hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4500);
  }
  async function guard(fn) {
    try { return await fn(); } catch (e) { toast(e.message || "حدث خطأ غير متوقع", true); return undefined; }
  }
  function field(label, input) { return h("div", {}, h("label", {}, label), input); }
  function select(options, value) {
    const s = h("select", {});
    for (const [v, t] of Object.entries(options)) s.append(h("option", { value: v, selected: v === value }, t));
    return s;
  }
  function table(headers, rows) {
    return h("table", {}, h("thead", {}, h("tr", {}, headers.map((x) => h("th", {}, x)))),
      h("tbody", {}, rows.length ? rows : [h("tr", {}, h("td", { colspan: headers.length, class: "muted" }, "لا توجد بيانات"))]));
  }
  function meter(used, limit) {
    const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
    const cls = pct >= 100 ? "meter full" : pct >= 80 ? "meter high" : "meter";
    return h("div", {}, h("div", { class: cls }, h("i", { style: "width:" + pct + "%" })), h("span", { class: "muted" }, used + " / " + limit + " (" + pct + "%)"));
  }
  function radar(values) {
    const NS = "http://www.w3.org/2000/svg", size = 260, c = size / 2, r = 90;
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 " + size + " " + size); svg.setAttribute("class", "radar");
    const pt = (i, f) => { const a = -Math.PI / 2 + (i * 2 * Math.PI) / AXES.length; return [c + Math.cos(a) * r * f, c + Math.sin(a) * r * f]; };
    const add = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text) e.textContent = text; svg.append(e); };
    [0.25, 0.5, 0.75, 1].forEach((f) => add("polygon", { points: AXES.map((_, i) => pt(i, f).join(",")).join(" "), fill: "none", stroke: "#d5dbea" }));
    AXES.forEach((a, i) => { const [x, y] = pt(i, 1.2); add("text", { x, y, "text-anchor": "middle", "font-size": 12, fill: "#44506b" }, AXIS_AR[a]); });
    add("polygon", { points: AXES.map((a, i) => pt(i, Math.max(0, Math.min(100, values[a] || 0)) / 100).join(",")).join(" "), fill: "rgba(42,109,244,.3)", stroke: "#2a6df4", "stroke-width": 2 });
    return svg;
  }
  function heatColor(v) { const g = Math.round(235 - Math.min(100, v) * 1.5); return "rgb(" + g + ",235," + g + ")"; }
  function codeBox(text) { return h("span", { class: "code" }, text); }
  function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString("ar-EG") : "-"; }

  const ui = { h, toast, guard, field, select, table, meter, radar, heatColor, codeBox, fmtTime, AXES, AXIS_AR, GRADES, SUBJECTS, render: null, go: null };
  window.P2B.ui = ui;

  const LOGINS = {
    principal: { label: "مدير المدرسة", path: "/auth/principal/login" },
    teacher: { label: "معلم", path: "/auth/teacher/login" },
    guardian: { label: "ولي أمر", path: "/auth/guardian/login" },
  };
  const ROLE_TABS = {};
  let current = null;

  function view(...nodes) { const v = document.getElementById("view"); v.replaceChildren(...nodes); return v; }
  ui.render = view;

  function renderNav(role) {
    const nav = document.getElementById("nav");
    nav.replaceChildren();
    const mod = window.P2B.roles[role];
    if (!mod) return;
    const tabs = mod.tabs;
    tabs.forEach((t) => nav.append(h("button", { "data-tab": t.id, onclick: () => openTab(role, t.id) }, t.label)));
  }
  async function openTab(role, id) {
    document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === id));
    const mod = window.P2B.roles[role];
    const tab = mod.tabs.find((t) => t.id === id);
    const root = h("div", {});
    view(root);
    await guard(() => tab.render(root, ui));
  }
  ui.go = openTab;

  function showLogin() {
    document.getElementById("nav").replaceChildren();
    document.getElementById("logout-btn").hidden = true;
    const role = h("select", {}, Object.entries(LOGINS).map(([k, v]) => h("option", { value: k }, v.label)),
      h("option", { value: "super_admin" }, "مشرف المنصة"), h("option", { value: "signup" }, "تسجيل مدرسة جديدة"));
    const box = h("div", { class: "card", style: "max-width:460px;margin:30px auto" });
    const draw = () => {
      box.replaceChildren(h("h2", {}, "تسجيل الدخول"), field("الدور", role));
      if (role.value === "signup") return window.P2B.roles.principal.signupForm(box, ui, () => { role.value = "principal"; draw(); });
      if (role.value === "guardian") box.append(h("p", { class: "muted" }, "أول مرة؟ سجّل بكود PAR- من المدرسة ثم ادخل من هنا."), parentRegisterToggle());
      const user = h("input", { autocomplete: "username" }), pass = h("input", { type: "password", autocomplete: "current-password" });
      if (role.value === "super_admin") box.append(field("كلمة المرور", pass));
      else box.append(field("اسم المستخدم", user), field("كلمة المرور", pass));
      box.append(h("button", { class: "btn", style: "margin-top:12px", onclick: () => guard(async () => {
        if (role.value === "super_admin") {
          const r = await api.anon.post("/super-admin/login", { password: pass.value });
          session.set("super_admin", r.access_token, {});
        } else {
          const r = await api.anon.post(LOGINS[role.value].path, { login_name: user.value.trim(), password: pass.value });
          session.set(role.value, r.access_token, { school: r.school, user: r.teacher || r.guardian || r.principal || null });
        }
        boot();
      }) }, "دخول"));
    };
    role.addEventListener("change", draw); draw();
    view(box);
  }
  function parentRegisterToggle() {
    const f = {}; ["parent_code", "class_code", "student_code", "display_name", "login_name", "password"].forEach((k) => { f[k] = h("input", { type: k === "password" ? "password" : "text", dir: k.endsWith("code") ? "ltr" : "rtl" }); });
    const labels = { parent_code: "كود ولي الأمر PAR-", class_code: "كود الفصل CLS-", student_code: "كود الطالب P2B-", display_name: "الاسم", login_name: "اسم المستخدم", password: "كلمة المرور" };
    return h("details", {}, h("summary", {}, "ربط حساب ولي أمر جديد"), Object.keys(f).map((k) => field(labels[k], f[k])),
      h("button", { class: "btn btn-sm", style: "margin-top:8px", onclick: () => guard(async () => {
        const body = {}; Object.keys(f).forEach((k) => { body[k] = f[k].value.trim(); });
        await api.anon.post("/auth/parent/register", body);
        toast("تم إرسال الطلب، بانتظار موافقة مدير المدرسة");
      }) }, "إرسال طلب الربط"));
  }

  async function boot() {
    const s = session.get();
    if (!s) return showLogin();
    current = s.role;
    document.getElementById("logout-btn").hidden = false;
    const mod = window.P2B.roles[current];
    if (!mod) { session.clear(); return showLogin(); }
    renderNav(current);
    await openTab(current, mod.tabs[0].id);
  }

  document.getElementById("logout-btn").addEventListener("click", async () => {
    try { await api.post("/auth/logout"); } catch (e) { /* session already invalid */ }
    session.clear(); boot();
  });
  window.addEventListener("p2b-unauthorized", () => { toast("انتهت الجلسة، سجّل الدخول مرة أخرى", true); showLogin(); });
  document.getElementById("download-btn").addEventListener("click", async (ev) => {
    ev.preventDefault();
    await guard(async () => {
      const info = await fetch("/api/v1/client-download");
      if ((info.headers.get("content-type") || "").includes("application/json")) {
        const j = await info.json(); toast(j.message_ar || j.message || "النسخة غير متاحة بعد", true); return;
      }
      const url = URL.createObjectURL(await info.blob());
      const a = h("a", { href: url, download: "Play2Be_Client_Win64.zip" }); document.body.append(a); a.click(); a.remove(); URL.revokeObjectURL(url);
    });
  });
  boot();
})();
