/* Teacher role: parametric + AI quest builders, editable Arabic storyboard, assignment, lab lobby, radar and heatmap. */
(function () {
  "use strict";
  const P = window.P2B;
  const api = P.api;

  async function myClasses() { return (await api.get("/school/classrooms")).classrooms; }

  function storyboard(quest, review, ui, after) {
    const { h, field, guard, toast } = ui;
    const title = h("input", { value: review.title }), concept = h("input", { value: review.core_concept });
    const story = h("textarea", {}, review.story_text), success = h("input", { value: review.success_message });
    const hintInputs = review.hints.map((x) => h("input", { value: x.text }));
    const mmap = (quest.pedagogical_feedback || {}).misconceptions_map || {};
    const mInputs = Object.keys(mmap).map((k) => [k, h("textarea", {}, mmap[k])]);
    const steps = (quest.objectives || []).map((o, i) => h("div", { class: "story" }, h("strong", {}, (i + 1) + ". " + (o.title || o.type)), h("div", { class: "muted" }, o.type + " - " + (o.description || ""))));
    const id = quest.quest_id || (quest.meta && quest.meta.quest_id);
    return h("div", { class: "card" }, h("h2", {}, "المعاينة (قابلة للتعديل قبل النشر)"),
      field("العنوان", title), field("المفهوم", concept), field("نص القصة / الحوار", story), field("رسالة النجاح", success),
      h("h3", {}, "التلميحات السقراطية"), hintInputs.map((x, i) => field("تلميح " + (i + 1) + " (بعد " + review.hints[i].trigger_time_sec + " ث)", x)),
      mInputs.length ? h("h3", {}, "تصحيح المفاهيم الخاطئة") : null, mInputs.map(([k, el]) => field(k, el)),
      h("h3", {}, "خطوات المهمة"), steps,
      h("div", { class: "row", style: "margin-top:12px" },
        h("button", { class: "btn", onclick: () => guard(async () => {
          const edited = JSON.parse(JSON.stringify(quest));
          edited.pedagogical_feedback = edited.pedagogical_feedback || {};
          edited.pedagogical_feedback.misconceptions_map = Object.fromEntries(mInputs.map(([k, el]) => [k, el.value.trim()]));
          await api.put("/quest/" + id, { title: title.value, core_concept: concept.value, story_text: story.value, success_message: success.value,
            hints: review.hints.map((x, i) => ({ trigger_time_sec: x.trigger_time_sec, text: hintInputs[i].value })), quest: edited });
          toast("تم حفظ التعديلات"); }) }, "حفظ التعديلات"),
        h("button", { class: "btn btn-ok", onclick: () => guard(async () => { await api.post("/quest/" + id + "/approve"); toast("تم نشر المهمة"); after(id); }) }, "اعتماد ونشر")));
  }

  async function builder(root, ui) {
    const { h, field, select, guard, toast, GRADES, SUBJECTS } = ui;
    const grade = select(GRADES, "g4"), subject = select(SUBJECTS, "sci"), variant = h("input", { type: "number", value: 0, min: 0, max: 999 });
    const lesson = h("textarea", { placeholder: "الصق نص الدرس هنا لتوليد مهمة بالذكاء الاصطناعي" });
    const out = h("div", {});
    const show = (r) => { out.replaceChildren(storyboard(r.quest, r.review, ui, () => assignPanel(out, ui, (r.quest.quest_id)))); };
    root.replaceChildren(
      h("div", { class: "grid" },
        h("div", { class: "card" }, h("h2", {}, "منشئ المهام بدون ذكاء اصطناعي"), h("p", { class: "muted" }, "مجاني وفوري ويعتمد على منهج الصف."),
          field("الصف", grade), field("المادة", subject), field("رقم التنويعة", variant),
          h("button", { class: "btn", style: "margin-top:10px", onclick: () => guard(async () => show(await api.post("/quest/synthesize", { grade_id: grade.value, subject_id: subject.value, variant: Number(variant.value) || 0 }))) }, "توليد مهمة")),
        h("div", { class: "card" }, h("h2", {}, "مولّد المهام من الدرس (AI)"), h("p", { class: "muted" }, "يستهلك من رصيد الذكاء الاصطناعي الشهري للمدرسة."),
          field("نص الدرس", lesson),
          h("button", { class: "btn", style: "margin-top:10px", onclick: () => guard(async () => { toast("جاري التوليد..."); show(await api.post("/quest/generate", { lesson_text: lesson.value, grade_id: grade.value, subject_id: subject.value })); }) }, "توليد بالذكاء الاصطناعي"))),
      out);
  }

  async function assignPanel(out, ui, questId) {
    const { h, guard, toast, table } = ui;
    const rooms = await myClasses();
    const sel = h("select", { multiple: true, size: Math.min(5, Math.max(2, rooms.length)) }, rooms.map((r) => h("option", { value: r.classroom_id }, r.name)));
    out.append(h("div", { class: "card" }, h("h2", {}, "إسناد المهمة لفصل"), sel,
      h("button", { class: "btn", style: "margin-top:8px", onclick: () => guard(async () => {
        await api.post("/quest/" + questId + "/assign", { classroom_ids: Array.from(sel.selectedOptions).map((o) => o.value), make_global_active: false }); toast("تم الإسناد");
      }) }, "إسناد")));
  }

  async function library(root, ui) {
    const { h, table, guard, toast } = ui;
    const r = await api.get("/quest");
    const rows = (r.quests || []).map((q) => h("tr", {}, h("td", {}, q.title || q.quest_id), h("td", {}, h("span", { class: "badge" }, q.status)), h("td", {}, q.source || ""),
      h("td", {}, h("button", { class: "btn btn-sm", onclick: () => guard(async () => {
        const d = await api.get("/quest/" + q.quest_id); const quest = d.quest || d;
        const holder = h("div", {}); root.append(holder);
        holder.replaceChildren(storyboard(quest, { title: (quest.meta || {}).title || "", core_concept: (quest.meta || {}).core_concept || "", story_text: ((quest.objectives || []).find((o) => o.type === "DISCOVER_SIGN") || { payload: {} }).payload.story_text || "",
          hints: (quest.hints || []).map((x) => ({ trigger_time_sec: x.trigger_time_sec, text: x.text })), success_message: (quest.pedagogical_feedback || {}).global_success_message || "" }, ui, (id) => assignPanel(holder, ui, id)));
      }) }, "معاينة وتعديل"))));
    root.replaceChildren(h("div", { class: "card" }, h("h2", {}, "مكتبة المهام"), table(["المهمة", "الحالة", "المصدر", ""], rows)));
  }

  async function lab(root, ui) {
    const { h, field, select, guard, toast, table } = ui;
    const rooms = await myClasses();
    const sel = select(Object.fromEntries(rooms.map((r) => [r.classroom_id, r.name])), rooms[0] && rooms[0].classroom_id);
    const out = h("div", {});
    let timer = null;
    const lobby = async (labId, pin, expires) => {
      const c = await api.get("/school/lab-sessions/" + labId + "/check-ins");
      const items = c.check_ins || c.checkins || [];
      out.replaceChildren(h("div", { class: "card" }, h("h2", {}, "ردهة المعمل (45 دقيقة)"), h("div", { class: "pin" }, pin), h("p", { class: "muted" }, "ينتهي: " + ui.fmtTime(expires)),
        table(["الطالب", "الحالة", ""], items.map((x) => h("tr", {}, h("td", {}, x.display_name || x.student_name || x.student_id), h("td", {}, x.status),
          h("td", {}, x.status === "PENDING" || x.status === "PENDING_APPROVAL" ? h("button", { class: "btn btn-ok btn-sm", onclick: () => guard(async () => { await api.post("/school/lab-sessions/" + labId + "/check-ins/" + x.checkin_id, { approve: true }); lobby(labId, pin, expires); }) }, "قبول") : ""))))));
    };
    root.replaceChildren(h("div", { class: "card" }, h("h2", {}, "جلسة معمل"), h("div", { class: "row" }, field("الفصل", sel),
      h("button", { class: "btn", onclick: () => guard(async () => {
        const r = await api.post("/school/classrooms/" + sel.value + "/lab-sessions", {});
        await lobby(r.lab_id, r.pin, r.expires_at); clearInterval(timer); timer = setInterval(() => { if (!document.body.contains(out)) return clearInterval(timer); lobby(r.lab_id, r.pin, r.expires_at).catch(() => {}); }, 8000);
      }) }, "بدء جلسة جديدة"))), out);
  }

  async function skills(root, ui) {
    const { h, select, guard, radar, heatColor, AXES, AXIS_AR } = ui;
    const rooms = await myClasses();
    const sel = select(Object.fromEntries(rooms.map((r) => [r.classroom_id, r.name])), rooms[0] && rooms[0].classroom_id);
    const out = h("div", {});
    const load = () => guard(async () => {
      if (!sel.value) { out.replaceChildren(h("p", { class: "muted" }, "لا توجد فصول.")); return; }
      const d = await api.get("/school/classrooms/" + sel.value + "/skills");
      const heat = h("div", { class: "heat", style: "grid-template-columns:140px repeat(5,1fr)" }, h("div", {}, ""), AXES.map((a) => h("div", {}, AXIS_AR[a])),
        d.heatmap.map((s) => [h("div", {}, s.display_name), AXES.map((a) => h("div", { style: "background:" + heatColor(s.values[a] || 0) }, s.values[a] || 0))]));
      const avg = {}; AXES.forEach((a) => { avg[a] = Math.min(100, Math.round((d.class_average[a] || 0) / 45 * 100)); });
      out.replaceChildren(h("div", { class: "grid" }, h("div", { class: "card" }, h("h3", {}, "متوسط الفصل"), radar(avg)), h("div", { class: "card" }, h("h3", {}, "خريطة حرارة الفصل"), heat)),
        d.students.map((s) => h("div", { class: "card" }, h("h3", {}, s.display_name + " - الإتقان " + s.mastery_pct + "%"), radar(Object.fromEntries(s.radar.map((r) => [r.key, r.value]))))));
    });
    sel.addEventListener("change", load);
    root.replaceChildren(h("div", { class: "card" }, h("h2", {}, "مهارات الفصل"), sel), out); await load();
  }

  P.roles.teacher = { tabs: [
    { id: "builder", label: "إنشاء مهمة", render: builder },
    { id: "library", label: "مكتبة المهام", render: library },
    { id: "lab", label: "جلسة المعمل", render: lab },
    { id: "skills", label: "المهارات والخريطة", render: skills },
  ] };
})();
