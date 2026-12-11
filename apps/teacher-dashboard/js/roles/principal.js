/* Principal role: signup, quota meter, approval queues, classrooms, invite rotation, device reset. */
(function () {
  "use strict";
  const P = window.P2B;
  const api = P.api;

  function signupForm(box, ui, onDone) {
    const { h, field, select, guard, toast, codeBox } = ui;
    const f = {
      school_name: h("input"), governorate: h("input"), city: h("input"),
      school_type: select({ government: "حكومية", private: "خاصة", international: "دولية" }, "government"),
      principal_name: h("input"), login_name: h("input", { dir: "ltr" }), password: h("input", { type: "password" }),
    };
    const labels = { school_name: "اسم المدرسة", governorate: "المحافظة", city: "المدينة", school_type: "نوع المدرسة", principal_name: "اسم المدير", login_name: "اسم المستخدم", password: "كلمة المرور (10 أحرف على الأقل)" };
    const plansBox = h("div", { class: "muted" }, "جاري تحميل الباقات...");
    api.anon.get("/plans").then((r) => {
      plansBox.replaceChildren(h("strong", {}, "الباقات المتاحة (تبدأ كل مدرسة بالتجربة المجانية ويمكن الترقية من الإدارة):"),
        ui.table(["الباقة", "السعر/شهر (ج.م)", "فصول", "طلاب", "طلبات AI شهريًا"], r.plans.map((p) => h("tr", {}, h("td", {}, p.name_ar), h("td", {}, p.price_egp_monthly), h("td", {}, p.max_classrooms), h("td", {}, p.max_students), h("td", {}, p.monthly_ai_quests)))));
    }).catch((e) => { plansBox.textContent = e.message; });
    const out = h("div", {});
    box.append(plansBox, Object.keys(f).map((k) => field(labels[k], f[k])), h("button", { class: "btn", style: "margin-top:12px", onclick: () => guard(async () => {
      const body = {}; Object.keys(f).forEach((k) => { body[k] = f[k].value.trim ? f[k].value.trim() : f[k].value; }); body.password = f.password.value;
      const r = await api.anon.post("/schools/signup", body);
      out.replaceChildren(h("div", { class: "story" }, h("p", {}, "تم إنشاء المدرسة. احفظ الكودين:"), h("p", {}, "كود المعلمين: ", codeBox(r.teacher_invite_code)), h("p", {}, "كود أولياء الأمور: ", codeBox(r.parent_invite_code))),
        h("button", { class: "btn btn-sm", onclick: onDone }, "الذهاب لتسجيل الدخول"));
      toast("تم تسجيل المدرسة");
    }) }, "تسجيل المدرسة"), out);
  }

  async function overview(root, ui) {
    const { h, meter, codeBox, guard, toast } = ui;
    const e = await api.get("/school/entitlements");
    const rotate = (kind) => guard(async () => { const r = await api.post("/school/invites/rotate", { kind }); toast("كود جديد: " + r.code); overview(root, ui); });
    root.replaceChildren(
      h("div", { class: "grid" },
        h("div", { class: "card" }, h("h2", {}, "الاشتراك: " + (e.plan_name_ar || e.plan)), h("p", {}, h("span", { class: "badge " + (e.expired ? "bad" : "ok") }, e.expired ? "منتهي" : e.status)),
          h("label", {}, "الفصول"), meter(e.usage.classrooms, e.max_classrooms),
          h("label", {}, "الطلاب"), meter(e.usage.students, e.max_students),
          h("label", {}, "طلبات الذكاء الاصطناعي هذا الشهر"), meter(e.monthly_ai_used, e.monthly_ai_limit),
          h("label", {}, "المعامل النشطة"), meter(e.usage.active_labs, e.max_concurrent_labs)),
        h("div", { class: "card" }, h("h2", {}, "أكواد الدعوة"), h("p", { class: "muted" }, "التدوير يُبطل الكود القديم فورًا."),
          h("div", { class: "row" }, h("span", {}, "معلمون (TCH-)"), h("button", { class: "btn btn-sm", onclick: () => rotate("TCH") }, "تدوير كود المعلمين")),
          h("div", { class: "row", style: "margin-top:8px" }, h("span", {}, "أولياء الأمور (PAR-)"), h("button", { class: "btn btn-sm", onclick: () => rotate("PAR") }, "تدوير كود أولياء الأمور")),
          h("p", { class: "muted" }, "أكواد الفصول (CLS-) وأكواد الطلاب (P2B-) تُصدر عند إنشاء الفصل أو الطالب."))));
  }

  async function approvals(root, ui) {
    const { h, table, guard, toast } = ui;
    const [t, g, cl] = await Promise.all([api.get("/school/pending-teachers"), api.get("/school/pending-guardians"), api.get("/school/classrooms")]);
    const rooms = cl.classrooms || [];
    const teacherRows = t.teachers.map((x) => {
      const sel = h("select", { multiple: true, size: Math.min(4, Math.max(2, rooms.length)) }, rooms.map((r) => h("option", { value: r.classroom_id }, r.name + " - " + (r.grade_name || ""))));
      return h("tr", {}, h("td", {}, x.display_name), h("td", {}, x.login_name), h("td", {}, sel),
        h("td", {}, h("button", { class: "btn btn-ok btn-sm", onclick: () => guard(async () => {
          const ids = Array.from(sel.selectedOptions).map((o) => o.value);
          if (!ids.length) throw new Error("اختر فصلًا واحدًا على الأقل");
          await api.post("/school/teachers/" + x.teacher_id + "/approve", { classroom_ids: ids }); toast("تمت الموافقة"); approvals(root, ui);
        }) }, "موافقة")));
    });
    const guardianRows = g.guardians.map((x) => h("tr", {}, h("td", {}, x.display_name), h("td", {}, x.student_name), h("td", {}, h("span", { class: "badge warn" }, "حد أقصى وليّا أمر لكل طالب")),
      h("td", {}, h("div", { class: "row" },
        h("button", { class: "btn btn-ok btn-sm", onclick: () => guard(async () => { await api.post("/school/guardians/" + x.guardian_id + "/decision", { approve: true }); toast("تمت الموافقة"); approvals(root, ui); }) }, "موافقة"),
        h("button", { class: "btn btn-bad btn-sm", onclick: () => guard(async () => { await api.post("/school/guardians/" + x.guardian_id + "/decision", { approve: false }); toast("تم الرفض"); approvals(root, ui); }) }, "رفض")))));
    root.replaceChildren(
      h("div", { class: "card" }, h("h2", {}, "طلبات المعلمين"), table(["الاسم", "المستخدم", "الفصول", ""], teacherRows)),
      h("div", { class: "card" }, h("h2", {}, "طلبات أولياء الأمور"), table(["الاسم", "الطالب", "ملاحظة", ""], guardianRows)));
  }

  async function classrooms(root, ui) {
    const { h, field, select, table, guard, toast, codeBox, GRADES, SUBJECTS } = ui;
    const cl = await api.get("/school/classrooms");
    const name = h("input"), grade = select(GRADES, "g4"), subject = select(SUBJECTS, "sci"), section = h("input", { value: "A" });
    const issued = h("div", {});
    const rows = cl.classrooms.map((r) => h("tr", {}, h("td", {}, r.name), h("td", {}, r.grade_name), h("td", {}, r.subject_name), h("td", {}, r.student_count),
      h("td", {}, h("button", { class: "btn btn-sm", onclick: () => studentsOf(r) }, "الطلاب والأجهزة"))));
    const panel = h("div", {});
    async function studentsOf(room) {
      const s = await api.get("/school/classrooms/" + room.classroom_id + "/students");
      const newName = h("input", { placeholder: "اسم الطالب" });
      panel.replaceChildren(h("div", { class: "card" }, h("h3", {}, "طلاب " + room.name),
        h("div", { class: "row" }, newName, h("button", { class: "btn btn-sm", onclick: () => guard(async () => {
          const r = await api.post("/school/classrooms/" + room.classroom_id + "/students", { display_name: newName.value.trim() });
          toast("كود الطالب " + r.access_code + " والرقم السري " + r.pin); studentsOf(room);
        }) }, "إضافة طالب")),
        table(["الطالب", "الجهاز", ""], s.students.map((st) => h("tr", {}, h("td", {}, st.display_name), h("td", {}, h("span", { class: "badge " + (st.device_locked || st.device_bound ? "warn" : "ok") }, st.device_locked || st.device_bound ? "مربوط بجهاز" : "غير مربوط")),
          h("td", {}, h("div", { class: "row" },
            h("button", { class: "btn btn-warn btn-sm", onclick: () => guard(async () => { await api.post("/school/students/" + st.student_id + "/reset-device"); toast("تم فك ربط الجهاز"); studentsOf(room); }) }, "إعادة ضبط قفل الجهاز"),
            h("button", { class: "btn btn-sm", onclick: () => guard(async () => { const r = await api.post("/school/students/" + st.student_id + "/credentials"); toast("كود جديد " + r.access_code + " / رقم سري " + r.pin); }) }, "كود جديد"))))))));
    }
    root.replaceChildren(
      h("div", { class: "card" }, h("h2", {}, "إنشاء فصل"), h("div", { class: "row" }, field("الاسم", name), field("الصف", grade), field("المادة", subject), field("الشعبة", section),
        h("button", { class: "btn", onclick: () => guard(async () => {
          const r = await api.post("/school/classrooms", { name: name.value.trim(), grade_id: grade.value, subject_id: subject.value, section: section.value.trim() || "A" });
          issued.replaceChildren(h("p", {}, "كود الفصل: ", codeBox(r.class_code))); toast("تم إنشاء الفصل"); classrooms(root, ui);
        }) }, "إنشاء")), issued),
      h("div", { class: "card" }, h("h2", {}, "الفصول"), table(["الفصل", "الصف", "المادة", "الطلاب", ""], rows)), panel);
  }

  P.roles.principal = {
    signupForm,
    tabs: [
      { id: "overview", label: "الاشتراك والدعوات", render: overview },
      { id: "approvals", label: "طلبات الموافقة", render: approvals },
      { id: "classrooms", label: "الفصول والطلاب", render: classrooms },
    ],
  };
})();
