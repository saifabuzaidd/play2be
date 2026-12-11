/* Super-admin role: schools/subscriptions, AI providers + health, global mode, ledger, pricing, world catalog, plans. */
(function () {
  "use strict";
  const P = window.P2B;
  const api = P.api;

  async function schools(root, ui) {
    const { h, table, guard, toast, select } = ui;
    const [s, p, o] = await Promise.all([api.get("/super-admin/schools"), api.get("/super-admin/plans"), api.get("/super-admin/overview")]);
    const planOpts = Object.fromEntries(p.plans.map((x) => [x.plan_id || x.id, x.name_ar]));
    const rows = s.schools.map((x) => {
      const plan = select(planOpts, x.plan), days = h("input", { type: "number", min: 1, value: 30, style: "width:80px" });
      const upd = (body) => guard(async () => { await api.patch("/super-admin/schools/" + x.school_id, body); toast("تم التحديث"); schools(root, ui); });
      return h("tr", {}, h("td", {}, x.name), h("td", {}, x.governorate), h("td", {}, h("span", { class: "badge " + (x.status === "ACTIVE" ? "ok" : "bad") }, x.status)),
        h("td", {}, plan, h("button", { class: "btn btn-sm", onclick: () => upd({ plan: plan.value }) }, "ترقية/تعيين")),
        h("td", {}, ui.fmtTime(x.subscription_expires_at), h("div", { class: "row" }, days, h("button", { class: "btn btn-sm", onclick: () => upd({ expires_at: Math.max(Date.now() / 1000, x.subscription_expires_at || 0) + Number(days.value) * 86400 }) }, "تمديد (أيام)"))),
        h("td", {}, x.status === "ACTIVE" ? h("button", { class: "btn btn-bad btn-sm", onclick: () => upd({ status: "SUSPENDED" }) }, "إيقاف") : h("button", { class: "btn btn-ok btn-sm", onclick: () => upd({ status: "ACTIVE" }) }, "تفعيل")));
    });
    root.replaceChildren(h("div", { class: "card" }, h("h2", {}, "نظرة عامة"), h("pre", { class: "muted", dir: "ltr" }, JSON.stringify(o, null, 2))),
      h("div", { class: "card" }, h("h2", {}, "المدارس والاشتراكات"), table(["المدرسة", "المحافظة", "الحالة", "الباقة", "الانتهاء", ""], rows)));
  }

  async function ai(root, ui) {
    const { h, table, guard, toast, select, field } = ui;
    const [m, pr, u] = await Promise.all([api.get("/super-admin/ai/mode"), api.get("/super-admin/ai/providers"), api.get("/super-admin/ai/usage")]);
    const mode = select({ HYBRID_AUTO: "هجين تلقائي", LOCAL_ONLY: "محلي فقط", ZERO_AI_EMERGENCY: "طوارئ: بدون ذكاء اصطناعي" }, m.mode);
    const prices = pr.pricing || [];
    const rows = (pr.providers || pr).map((x0) => {
      const pp = prices.find((q) => q.provider_id === x0.provider_id && q.model === x0.model) || {};
      const x = Object.assign({}, x0, pp, { model: x0.model });
      const prio = h("input", { type: "number", value: x.priority, min: 1, max: 100, style: "width:70px" }), conc = h("input", { type: "number", value: x.max_concurrency, min: 1, style: "width:70px" }), cap = h("input", { type: "number", step: "0.01", value: x.monthly_usd_cap, style: "width:90px" });
      const inP = h("input", { type: "number", step: "0.01", value: (x.usd_per_1m_input !== undefined ? x.usd_per_1m_input : 0), style: "width:80px" }), outP = h("input", { type: "number", step: "0.01", value: (x.usd_per_1m_output !== undefined ? x.usd_per_1m_output : 0), style: "width:80px" });
      const health = h("span", { class: "muted" }, "");
      return h("tr", {}, h("td", {}, x.display_name, h("div", { class: "muted", dir: "ltr" }, x.kind + " / " + x.model)),
        h("td", {}, prio), h("td", {}, conc), h("td", {}, cap),
        h("td", {}, h("input", { type: "checkbox", checked: !!x.is_enabled, onchange: (e) => guard(async () => { await api.patch("/super-admin/ai/providers/" + x.provider_id, { is_enabled: e.target.checked }); toast("تم"); }) })),
        h("td", {}, h("button", { class: "btn btn-sm", onclick: () => guard(async () => { await api.patch("/super-admin/ai/providers/" + x.provider_id, { priority: Number(prio.value), max_concurrency: Number(conc.value), monthly_usd_cap: Number(cap.value) }); toast("تم الحفظ"); }) }, "حفظ")),
        h("td", {}, inP, outP, h("button", { class: "btn btn-sm", onclick: () => guard(async () => { await api.put("/super-admin/ai/pricing", { provider_id: x.provider_id, model: x.model, usd_per_1m_input: Number(inP.value), usd_per_1m_output: Number(outP.value) }); toast("تم حفظ الأسعار"); }) }, "حفظ السعر")),
        h("td", {}, h("button", { class: "btn btn-warn btn-sm", onclick: () => guard(async () => { health.textContent = "جاري الاختبار..."; const r = await api.post("/super-admin/ai/providers/" + x.provider_id + "/test"); health.textContent = r.healthy ? "سليم (" + r.latency_ms + "ms)" : "فشل: " + r.error; ai(root, ui); }) }, "اختبار حي"), health));
    });
    const ledger = (u.entries || []).slice(0, 50).map((r) => h("tr", {}, h("td", {}, ui.fmtTime(r.created_at)), h("td", {}, r.provider_id), h("td", {}, r.request_kind), h("td", {}, r.status), h("td", {}, r.input_tokens || 0), h("td", {}, r.output_tokens || 0), h("td", {}, (r.usd_cost || 0).toFixed(5))));
    root.replaceChildren(
      h("div", { class: "card" }, h("h2", {}, "وضع الذكاء الاصطناعي العام"), h("div", { class: "row" }, mode, h("button", { class: "btn", onclick: () => guard(async () => { await api.put("/super-admin/ai/mode", { mode: mode.value }); toast("تم تغيير الوضع"); }) }, "تطبيق"))),
      h("div", { class: "card" }, h("h2", {}, "مزودو الذكاء الاصطناعي"), table(["المزود", "الأولوية", "التزامن", "حد شهري $", "مفعّل", "", "تسعير $/1M (دخل/خرج)", "الصحة"], rows)),
      h("div", { class: "card" }, h("h2", {}, "سجل الاستهلاك (ai_usage_ledger)"), h("pre", { class: "muted", dir: "ltr" }, JSON.stringify(u.totals || [])), table(["الوقت", "المزود", "النوع", "الحالة", "دخل", "خرج", "USD"], ledger)));
  }

  async function catalog(root, ui) {
    const { h, table, guard, toast, select } = ui;
    const [w, pl] = await Promise.all([api.get("/super-admin/worlds"), api.get("/super-admin/plans")]);
    const wr = (w.worlds || w).map((x) => { const st = select({ active: "مفعّل", coming_soon: "قريبًا", disabled: "معطّل" }, x.status);
      return h("tr", {}, h("td", {}, x.name_ar || x.name || x.world_id), h("td", {}, st), h("td", {}, h("button", { class: "btn btn-sm", onclick: () => guard(async () => { await api.patch("/super-admin/worlds/" + x.world_id, { status: st.value }); toast("تم"); }) }, "حفظ"))); });
    const pr = pl.plans.map((x) => { const price = h("input", { type: "number", value: x.price_egp_monthly, style: "width:90px" }), ai = h("input", { type: "number", value: x.monthly_ai_quests, style: "width:70px" }), st = h("input", { type: "number", value: x.max_students, style: "width:80px" });
      return h("tr", {}, h("td", {}, x.name_ar), h("td", {}, price), h("td", {}, st), h("td", {}, ai), h("td", {}, h("button", { class: "btn btn-sm", onclick: () => guard(async () => { await api.patch("/super-admin/plans/" + (x.plan_id || x.id), { price_egp_monthly: Number(price.value), max_students: Number(st.value), monthly_ai_quests: Number(ai.value) }); toast("تم"); }) }, "حفظ"))); });
    root.replaceChildren(h("div", { class: "card" }, h("h2", {}, "كتالوج العوالم"), table(["العالم", "الحالة", ""], wr)),
      h("div", { class: "card" }, h("h2", {}, "الباقات"), table(["الباقة", "السعر ج.م", "أقصى طلاب", "طلبات AI", ""], pr)));
  }

  P.roles.super_admin = { tabs: [
    { id: "schools", label: "المدارس والاشتراكات", render: schools },
    { id: "ai", label: "الذكاء الاصطناعي", render: ai },
    { id: "catalog", label: "العوالم والباقات", render: catalog },
  ] };
})();
