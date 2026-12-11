/* Guardian role: linked child's 5-axis radar and completed quest history. */
(function () {
  "use strict";
  const P = window.P2B;

  async function child(root, ui) {
    const { h, radar, table } = ui;
    const d = await P.api.get("/guardian/children");
    root.replaceChildren(...d.children.map((c) => h("div", {},
      h("div", { class: "card" }, h("h2", {}, c.display_name), h("p", {}, "نسبة الإتقان: " + c.mastery_pct + "%  |  الدقة: " + c.stats.accuracy_pct + "%"), radar(Object.fromEntries(c.radar.map((r) => [r.key, r.value])))),
      h("div", { class: "card" }, h("h3", {}, "المهام المكتملة"),
        table(["المهمة", "الأهداف المنجزة", "أخطاء", "تلميحات"], c.quests.filter((q) => c.completed_quests.includes(q.quest_id)).map((q) => h("tr", {}, h("td", {}, q.title), h("td", {}, q.objectives_completed), h("td", {}, q.errors), h("td", {}, q.hints))))))));
  }

  P.roles.guardian = { tabs: [{ id: "child", label: "ابني/ابنتي", render: child }] };
})();
