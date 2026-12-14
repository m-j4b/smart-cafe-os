// Staff smartwatches on the dashboard: what the agent sent to each person's wrist and whether they saw it.
// StaffWatches.mount(el). Data: /api/watch. One watch full screen: /watch?staff=H1
window.StaffWatches = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const NAME = { C: "الكاشير", H1: "صالة 1", H2: "صالة 2", H3: "صالة 3", K1: "باريستا", K2: "مطبخ" };
  const ST = { sent: ["📳 وصلت", "sent"], acked: ["👀 شافها", "acked"], done: ["✓ خلص", "done"] };
  function style() {
    if (document.getElementById("sw-css")) return;
    const s = document.createElement("style"); s.id = "sw-css";
    s.textContent = `
.sw{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:14px}
.sw-w{display:grid;justify-items:center;gap:6px;text-decoration:none;color:inherit}
.sw-face{width:170px;height:170px;border-radius:50%;background:radial-gradient(circle at 40% 30%,#1f2937,#030712);border:7px solid #4b5563;
  box-shadow:0 0 0 3px #111,0 8px 20px rgba(0,0,0,.35);color:#f9fafb;display:grid;align-content:center;justify-items:center;text-align:center;padding:16px;position:relative}
.sw-face.buzz{animation:swbuzz .5s ease-in-out 3;border-color:#f59e0b}
.sw-face .t{font:700 11px/1 monospace;opacity:.7}.sw-face b{font-size:14px;line-height:1.3;margin:4px 0}
.sw-face small{font-size:11px;opacity:.85;line-height:1.3}
.sw-face .st{margin-top:5px;font-size:11px;padding:1px 8px;border-radius:99px;background:#374151}
.sw-face .st.sent{background:#b45309}.sw-face .st.acked{background:#1d4ed8}.sw-face .st.done{background:#15803d}
.sw-face .n{position:absolute;top:10px;inset-inline-end:22px;background:#dc2626;color:#fff;border-radius:99px;font-size:11px;padding:0 6px}
.sw-cap{font-weight:700}.sw-cap small{font-weight:400;opacity:.7;display:block;text-align:center}
.sw-foot{margin-top:10px;font-size:13px;opacity:.8}
@keyframes swbuzz{0%,100%{transform:rotate(0)}25%{transform:rotate(-4deg)}75%{transform:rotate(4deg)}}`;
    document.head.appendChild(s);
  }
  function mount(el) {
    if (!el) return;
    style();
    let seen = {};
    async function load() {
      let j;
      try { j = await (await fetch("/api/watch")).json(); } catch { return; }
      el.innerHTML = `<div class="sw">${j.staff.map((s) => {
        const c = s.last[0];
        const fresh = c && seen[s.staff_id] && seen[s.staff_id] !== c.id;
        if (c) seen[s.staff_id] = c.id;
        const [stx, scl] = c ? ST[c.status] || ["", ""] : ["", ""];
        return `<a class="sw-w" href="/watch?staff=${esc(s.staff_id)}" target="_blank" rel="noopener" title="افتح ساعة ${esc(NAME[s.staff_id] || s.staff_id)}">
          <div class="sw-face ${fresh ? "buzz" : ""}">${s.unseen ? `<span class="n">${s.unseen}</span>` : ""}
            ${c ? `<span class="t">${esc(c.clock)}</span><b>${esc(c.title)}</b><small>${esc(c.text)}</small><span class="st ${scl}">${stx}</span>`
                : `<span class="t">⌚</span><small>ما في مهام</small>`}</div>
          <div class="sw-cap">${esc(s.staff_id)} · ${esc(NAME[s.staff_id] || "")}<small>${s.today} مهمة اليوم${s.avg_ack_min != null ? ` · بيشوف بعد ~${s.avg_ack_min} د` : ""}</small></div></a>`;
      }).join("")}</div>
      <div class="sw-foot">📳 ${j.stats.sent} تنبيه · 👀 ${j.stats.acked} انشافت · ✓ ${j.stats.done} خلصت. اضغط على أي ساعة لتفتحها كأنك الموظف.</div>`;
    }
    load(); setInterval(load, 3000);
  }
  return { mount };
})();
