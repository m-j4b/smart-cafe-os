// Shift-manager agent panel: goal -> the agent's own plan -> tool calls -> manager approvals -> reports.
// Mount: ShiftAgent.mount(document.getElementById("shiftagent"))
window.ShiftAgent = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const ST = { todo: "○", doing: "◐", done: "✓", blocked: "⛔" };
  const TOOL_AR = { plan_update: "تحديث الخطة", state_table_get: "قراءة الطاولات", task_assign: "مهمة لموظف", message_send: "رسالة",
    led_set: "لمبة الطاولة", calc_coverage: "تغطية المخزون", get_expected_delivery: "موعد التوريد", flag_recommend_set: "إيقاف/تشغيل ترشيح",
    order_purchase_draft: "مسودة طلبية", offer_validate: "فحص عرض", offer_create: "إنشاء عرض", report_write: "كتابة تقرير",
    decision_log: "تسجيل قرار", escalate: "تصعيد للمدير", think: "تفكير" };
  let css = false;
  function style() {
    if (css) return; css = true;
    const s = document.createElement("style");
    s.textContent = `
.sa{display:grid;gap:10px;font-size:13.5px}
.sa-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.sa textarea{width:100%;min-height:54px;border-radius:10px;border:1px solid rgba(127,127,127,.4);padding:8px;font:inherit;background:transparent;color:inherit}
.sa button{border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit;border-radius:999px;padding:6px 12px;font:600 13px/1 inherit;cursor:pointer}
.sa button.pri{background:#2f6bff;border-color:#2f6bff;color:#fff}
.sa button.ok{background:#16a34a;border-color:#16a34a;color:#fff}
.sa button.no{background:#dc2626;border-color:#dc2626;color:#fff}
.sa-badge{border-radius:999px;padding:3px 10px;font-weight:800;font-size:12px}
.sa-on{background:#16a34a22;color:#16a34a}.sa-off{background:#dc262622;color:#dc2626}
.sa-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px}
.sa-box{border:1px solid rgba(127,127,127,.3);border-radius:12px;padding:10px;display:grid;gap:6px;align-content:start}
.sa-box h4{margin:0;font-size:14px}
.sa-plan li{margin:2px 0}.sa-plan .done{opacity:.6;text-decoration:line-through}
.sa-ap{border:2px solid #f59e0b;border-radius:10px;padding:8px;display:grid;gap:5px}
.sa-ap small{opacity:.75}
.sa-ap input{border-radius:8px;border:1px solid rgba(127,127,127,.4);padding:5px 8px;background:transparent;color:inherit}
.sa-run{border-top:1px dashed rgba(127,127,127,.35);padding-top:6px}
.sa-steps{display:flex;flex-wrap:wrap;gap:4px;margin:4px 0}
.sa-steps span{border-radius:7px;padding:2px 7px;font-size:12px;background:rgba(127,127,127,.15)}
.sa-steps span.bad{background:#dc262633}
.sa-muted{opacity:.7;font-size:12.5px}
.sa-heat{border-collapse:collapse;font-size:11.5px;direction:ltr}
.sa-heat td,.sa-heat th{padding:2px 4px;text-align:center;min-width:22px}
.sa-heat th{opacity:.7;font-weight:600}.sa-heat td.d{text-align:right;direction:rtl;white-space:nowrap;font-weight:700}`;
    document.head.appendChild(s);
  }

  async function api(path, body) {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  }

  function mount(el) {
    style();
    el.innerHTML = `<div class="sa">
      <div class="sa-row"><span class="sa-badge sa-status">…</span><span class="sa-muted sa-model"></span>
        <label class="sa-row" style="margin-inline-start:auto"><input type="checkbox" class="sa-auto"> 🔁 تشغيل تلقائي (أيام متتالية بدون تدخل)</label></div>
      <div><b>🎯 الهدف</b> <span class="sa-muted sa-goalby"></span>
        <textarea class="sa-goal" placeholder="مثال: شغّل وردية المساء، خلّي الطاولات نظيفة خلال 5 دقائق، والمخزون فوق 1.2 يوم، وجهّز تقرير آخر الوردية"></textarea>
        <div class="sa-row"><button class="pri sa-set">أعطِ الهدف للوكيل</button><button class="sa-def">الهدف الافتراضي</button>
          <button class="sa-wake">راجع الوضع الآن</button><button class="sa-rep">📄 تقرير الآن</button><span class="sa-muted sa-msg"></span></div></div>
      <div class="sa-cols">
        <div class="sa-box"><h4>🗺️ خطة الوكيل (هو اللي قسّمها)</h4><ol class="sa-plan"></ol></div>
        <div class="sa-box"><h4>✋ بانتظار موافقتك</h4><div class="sa-aps"></div></div>
        <div class="sa-box"><h4>🧹 المهام</h4><div class="sa-tasks sa-muted"></div><h4>📄 التقارير</h4><div class="sa-reports"></div></div>
      </div>
      <div class="sa-box"><h4>📈 الزبائن وأيام الذروة (الوكيل بيكتشفها من عدّاد الباب)</h4>
        <div class="sa-row"><span class="sa-ffday"></span><button class="sa-ffsim">⏩ محاكاة 4 أسابيع سابقة</button>
          <button class="sa-ffrep">📄 تقرير أسبوعي</button></div>
        <div class="sa-ffsum sa-muted"></div><div style="overflow:auto"><table class="sa-heat"></table></div></div>
      <div class="sa-box"><h4>🧠 آخر قرارات الوكيل (فكّر ← أداة ← نتيجة)</h4><div class="sa-runs"></div></div></div>`;
    const $ = (s) => el.querySelector(s);
    let goalTyped = false;
    $(".sa-goal").addEventListener("input", () => { goalTyped = true; });

    function render(s) {
      const st = $(".sa-status");
      st.className = "sa-badge " + (s.active ? "sa-on" : "sa-off");
      st.textContent = s.active ? (s.busy ? "● الوكيل بيفكر…" : "● الوكيل شغال") : "○ الوكيل متوقف";
      $(".sa-model").textContent = `${s.model} · بدون أي ذكاء خارجي` + (s.error ? ` · ⚠️ ${s.error}` : "");
      if (!goalTyped) $(".sa-goal").value = s.goal || "";
      $(".sa-goalby").textContent = s.goal ? `(من: ${s.goal_by || "-"} · ${s.goal_at || ""})` : "";
      $(".sa-plan").innerHTML = (s.plan || []).map((p) => `<li class="${p.status}">${ST[p.status] || ""} ${esc(p.step)}</li>`).join("")
        || `<li class="sa-muted">لما يستلم الهدف بيكتب خطته هون</li>`;
      const pend = (s.approvals || []).filter((a) => a.status === "pending");
      $(".sa-aps").innerHTML = pend.map((a) => `<div class="sa-ap" data-id="${esc(a.id)}"><b>${esc(a.title_ar)}</b>
          <small>${esc(a.reason_ar || "")}</small><small>${(a.details || []).map(esc).join(" · ")}</small>
          <input placeholder="ملاحظة (اختياري)"><div class="sa-row"><button class="ok" data-d="approve">موافقة</button>
          <button class="no" data-d="reject">رفض</button></div></div>`).join("")
        || `<span class="sa-muted">ما في شي معلّق. الطلبيات والخصومات الكبيرة بتوقف هون لحتى توافق.</span>`;
      const done = (s.approvals || []).filter((a) => a.status !== "pending").slice(0, 3);
      if (done.length) $(".sa-aps").innerHTML += done.map((a) => `<div class="sa-muted">${a.status === "approved" ? "✅" : "❌"} ${esc(a.title_ar)} · ${esc(a.decided_by || "")}</div>`).join("");
      const open = (s.tasks || []).filter((t) => t.status === "sent");
      $(".sa-tasks").innerHTML = (open.length ? open : (s.tasks || []).slice(0, 4)).slice(0, 8).map((t) =>
        `${t.status === "sent" ? "⏳" : "✓"} ${esc(t.type_ar)} ${esc(t.table || "")} <small>(${t.by === "agent" ? "الوكيل" : "روتين"} · ${esc(t.clock || "")})</small>`).join("<br>") || "لا مهام";
      $(".sa-reports").innerHTML = (s.reports || []).slice(0, 5).map((r) => `<a href="/api/shift/reports/${encodeURIComponent(r)}" target="_blank">${esc(r)}</a>`).join("<br>") || `<span class="sa-muted">بينكتب تلقائياً آخر اليوم</span>`;
      $(".sa-runs").innerHTML = (s.runs || []).slice(0, 6).map((r) => `<div class="sa-run"><b>${esc(r.clock || "")}</b>
          <span class="sa-muted">· ${esc(r.trigger)} · ${r.events || 0} حدث</span>
          <div class="sa-steps">${(r.steps || []).filter((x) => x.tool !== "think").map((x) =>
            `<span class="${x.ok ? "" : "bad"}" title="${esc(JSON.stringify(x.input || {}))}\n→ ${esc(x.output || "")}">${x.ok ? "✓" : "❌"} ${esc(TOOL_AR[x.tool] || x.tool)}${x.input && x.input.table ? " " + esc(x.input.table) : ""}</span>`).join("")}</div>
          <div>${esc(r.reply || r.error || "")}</div></div>`).join("") || `<span class="sa-muted">لسا ما اشتغل</span>`;
    }

    function heatColor(v, max) {
      const t = max ? Math.min(1, v / max) : 0;
      return `rgba(${Math.round(47 + 186 * t)},${Math.round(107 - 40 * t)},${Math.round(255 - 180 * t)},${0.12 + 0.75 * t})`;
    }
    async function loadFootfall() {
      try {
        const f = await api("/api/footfall/analysis");
        const a = f.analysis || {}, fc = f.forecast;
        $(".sa-ffday").innerHTML = `📅 <b>${esc(f.weekday_ar)} ${esc(f.date)}</b> · اليوم لحد هلأ: ${f.today.guests} زبون`;
        if (!a.days) { $(".sa-ffsum").textContent = "لسا ما في بيانات. شغّل أيام (التشغيل التلقائي) أو اضغط محاكاة 4 أسابيع."; $(".sa-heat").innerHTML = ""; return; }
        $(".sa-ffsum").innerHTML = `${a.days} يوم بيانات (${esc((a.sources || []).join(", "))}) · أيام الذروة: <b>${esc((a.peak_days || []).join("، ") || "-")}</b>
          · أزحم الساعات: <b>${esc((a.top_hours || []).join("، "))}</b> · معدل ${a.avg_guests_per_day} زبون/يوم` +
          (fc ? `<br>🔮 توقع اليوم: ~${Math.round(fc.expected_guests)} زبون · الذروة ${esc(fc.peaks.map((w) => w.from + "-" + w.to).join("، ") || "-")} · ${fc.staff_hall_at_peak} موظفين صالة`
              : a.ready ? "" : "<br>التوقع بيبدأ بعد أسبوع بيانات كامل");
        const hrs = a.hours || [], heat = a.heat || {};
        const max = Math.max(1, ...Object.values(heat).flat());
        $(".sa-heat").innerHTML = `<tr><th></th>${hrs.map((h) => `<th>${h}</th>`).join("")}</tr>` + Object.entries(heat).map(([d, row]) =>
          `<tr><td class="d">${esc(d)}</td>${row.map((v, i) => `<td title="${esc(d)} ${hrs[i]}:00 → ${v} مجموعة/ساعة" style="background:${heatColor(v, max)}">${v >= 1 ? Math.round(v) : ""}</td>`).join("")}</tr>`).join("");
      } catch { /* server down */ }
    }
    async function load() { try { render(await api("/api/shift/state")); } catch { /* server down */ } loadFootfall(); }
    async function act(fn, msg) {
      $(".sa-msg").textContent = "…";
      try { const r = await fn(); $(".sa-msg").textContent = msg(r); } catch (e) { $(".sa-msg").textContent = "⚠️ " + e.message; }
      load();
    }
    $(".sa-set").onclick = () => act(() => api("/api/shift/goal", { goal: $(".sa-goal").value }), (r) => { goalTyped = false; return r.note || "✓ الهدف وصل للوكيل"; });
    $(".sa-def").onclick = () => act(() => api("/api/shift/goal", { goal: "" }), () => { goalTyped = false; return "✓ الهدف الافتراضي"; });
    $(".sa-wake").onclick = () => act(() => api("/api/shift/wake", {}), (r) => r.active ? "✓ الوكيل بيراجع" : "الوكيل متوقف");
    $(".sa-ffsim").onclick = () => act(() => api("/api/footfall/simulate", { weeks: 4 }), (r) => `✓ ${r.groups} مجموعة على ${r.days} يوم (بيانات محاكاة)`);
    $(".sa-ffrep").onclick = () => act(() => api("/api/shift/report", { period: "week" }), (r) => { window.open(r.url, "_blank"); return "✓ " + r.file; });
    $(".sa-rep").onclick = () => act(() => api("/api/shift/report", {}), (r) => "✓ " + r.file);
    $(".sa-auto").onchange = (e) => act(() => api("/api/judges/autopilot", { on: e.target.checked }), (r) => r.on ? "✓ التشغيل التلقائي شغال" : "التشغيل التلقائي طافي");
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-d]"); if (!b) return;
      const card = b.closest("[data-id]");
      act(() => api(`/api/shift/approvals/${encodeURIComponent(card.dataset.id)}`, { decision: b.dataset.d, note: card.querySelector("input").value }),
        () => b.dataset.d === "approve" ? "✓ وافقت" : "✓ رفضت");
    });
    api("/api/judges/state").then((j) => { $(".sa-auto").checked = !!j.autopilot; }).catch(() => {});

    function connect() {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`);
      ws.onmessage = (ev) => {
        let m; try { m = JSON.parse(ev.data); } catch { return; }
        if (m.type === "shift_agent") render(m);
        else if (m.type === "autopilot") $(".sa-auto").checked = !!m.on;
        else if (m.type === "agent_decision" || (m.type === "reaction" && m.source === "shift_agent")) load();
      };
      ws.onopen = () => setInterval(() => ws.readyState === 1 && ws.send("ping"), 20000);
      ws.onclose = () => setTimeout(connect, 2500);
    }
    load(); connect();
    setInterval(load, 15000);
  }
  return { mount };
})();
