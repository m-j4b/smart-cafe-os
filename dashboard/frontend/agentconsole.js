// Agent operations room: the agent is the heart of the project.
// Goal -> its own plan -> what it watches -> decisions with reasons -> tools that act outside the chat -> manager approval -> reports.
// Mount: AgentConsole.mount(document.getElementById("agentconsole"))
window.AgentConsole = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  };
  const ST = { todo: ["○", "لسا"], doing: ["◐", "شغّال"], done: ["✓", "تمام"], blocked: ["✋", "بانتظارك"] };
  const EV = { new_goal: "🎯 هدف جديد", wake: "🔔 تنبيه", table_state: "🪑 حالة طاولة", guest_left: "👋 زبون غادر", spill_detected: "🫗 انسكاب",
    item_left_behind: "👜 غرض منسي", call_staff: "🙋 نداء", bill_requested: "💳 فاتورة", customer_entered: "🚪 دخول", door_event: "♿ عند الباب",
    "routine review": "🕐 مراجعة دورية", closing: "🌙 الإغلاق", manager_decision: "✋ قرار المدير", delivery_arrived: "🚚 توريد",
    uniform_violation: "👔 زي", staff_violation: "👔 زي", call_staff_alert: "🙋 نداء" };
  const TRIG = { events: "أحداث جديدة", cycle: "متابعة", closing: "إغلاق اليوم" };
  let css = false;
  function style() {
    if (css) return; css = true;
    const s = document.createElement("style");
    s.textContent = `
.ac{display:grid;gap:14px;font-size:14px}
.ac-intro{font-size:14px;line-height:1.7;opacity:.9}
.ac-flow{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:8px}
@media(max-width:1000px){.ac-flow{grid-template-columns:repeat(3,1fr)}}
.ac-step{border-radius:14px;padding:10px;background:rgba(127,127,127,.1);text-align:center;position:relative}
.ac-step b{display:block;font:800 22px/1.2 var(--f-head,inherit)}
.ac-step span{font-size:12.5px;opacity:.85}
.ac-step:not(:last-child)::after{content:"←";position:absolute;left:-12px;top:50%;transform:translateY(-50%);opacity:.5;font-weight:800}
.ac-cols{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:14px}
@media(max-width:1000px){.ac-cols{grid-template-columns:1fr}}
.ac-box{border:1px solid rgba(127,127,127,.3);border-radius:14px;padding:12px;display:grid;gap:8px;align-content:start}
.ac-box h4{margin:0;font-size:15px}
.ac-box .sub{font-size:12.5px;opacity:.75;margin-top:-4px}
.ac textarea{width:100%;min-height:58px;border-radius:10px;border:1px solid rgba(127,127,127,.4);padding:8px;font:inherit;background:transparent;color:inherit;box-sizing:border-box}
.ac button{border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit;border-radius:999px;padding:7px 12px;font:600 13px/1 inherit;cursor:pointer}
.ac button.pri{background:#2f6bff;border-color:#2f6bff;color:#fff}.ac button.ok{background:#16a34a;border-color:#16a34a;color:#fff}.ac button.no{background:#dc2626;border-color:#dc2626;color:#fff}
.ac-row{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.ac-obj{display:grid;grid-template-columns:28px 1fr auto;gap:8px;align-items:start;padding:7px 8px;border-radius:10px;background:rgba(127,127,127,.07)}
.ac-obj small{display:block;opacity:.7;font-size:12px}
.ac-risks{display:grid;gap:6px}
.ac-risk{display:grid;grid-template-columns:130px 1fr;gap:2px 10px;padding:8px 10px;border-radius:10px;background:rgba(22,163,74,.10);border-inline-start:4px solid #16a34a}
.ac-risk.warn{background:rgba(245,158,11,.12);border-color:#f59e0b}.ac-risk.bad{background:rgba(220,38,38,.12);border-color:#dc2626}
.ac-risk small{grid-column:2;opacity:.8;font-size:12px}
.ac-plan{max-height:260px;overflow:auto;display:grid;gap:6px}
.ac-more summary{cursor:pointer;font-weight:700;margin-top:6px}
.ac-pill{border-radius:999px;padding:2px 9px;font-size:11.5px;font-weight:700;background:rgba(127,127,127,.18);white-space:nowrap}
.ac-pill.doing{background:#3b82f633}.ac-pill.done{background:#16a34a33}.ac-pill.blocked{background:#f59e0b44}.ac-pill.bad{background:#dc262633}
.ac-gate{display:grid;gap:6px}
.ac-g{display:grid;grid-template-columns:26px 1fr;gap:8px;padding:7px 8px;border-radius:10px;background:rgba(22,163,74,.08)}
.ac-g.no{background:rgba(245,158,11,.12)}
.ac-g small{display:block;opacity:.75;font-size:12px}
.ac-ap{border:2px solid #f59e0b;border-radius:12px;padding:8px;display:grid;gap:5px}
.ac-ap input{border-radius:8px;border:1px solid rgba(127,127,127,.4);padding:5px 8px;background:transparent;color:inherit}
.ac-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px}
.ac-k{border-radius:12px;padding:8px 10px;background:rgba(127,127,127,.1)}
.ac-k b{display:block;font:800 22px/1.2 var(--f-head,inherit)}.ac-k span{font-size:12px;opacity:.8}
.ac-runs{display:grid;gap:8px;max-height:520px;overflow:auto}
.ac-run{border-radius:12px;padding:9px 10px;background:rgba(127,127,127,.07);display:grid;gap:6px}
.ac-run.fresh{animation:acnew 1.4s}
@keyframes acnew{0%{background:rgba(47,107,255,.3)}}
.ac-run header{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12.5px}
.ac-st{display:grid;grid-template-columns:auto 1fr;gap:8px;align-items:start;font-size:13px}
.ac-tool{border-radius:8px;padding:2px 8px;font-size:12px;font-weight:700;background:#2f6bff22;white-space:nowrap}
.ac-tool.bad{background:#dc262633}
.ac-tools{width:100%;border-collapse:collapse;font-size:12.5px}
.ac-tools td,.ac-tools th{padding:5px 6px;border-bottom:1px solid rgba(127,127,127,.2);text-align:right}
.ac-tools td.n{font-weight:800;text-align:center}
.ac-muted{opacity:.7;font-size:12.5px}`;
    document.head.appendChild(s);
  }

  function mount(el) {
    style();
    el.innerHTML = `<div class="ac">
      <div class="ac-intro">الوكيل <b>شغّال لحاله طول الوردية</b>، ومش بيستنى منك أوامر. كل كم ثانية بيقرأ الكاميرات والطاولات والطلبات والمطبخ والمخزون والحجوزات والموظفين،
        <b>بيحس بالخطر</b> (طابور طويل، مادة رح تخلص، طاولة متسخة، زبون بيستنى)، <b>بيقرر ويشرح السبب</b>، و<b>بينفّذ بأدوات حقيقية</b>
        (مهام للموظفين، لمبات الطاولات، رسائل، طلبيات، تقارير). <b>القرارات الحساسة بس</b> (شراء، خصم كبير، حجز كبير) بتوصلك للموافقة.
        كل هذا بعقل خاص بالمشروع (قواعد + مخطِّط) بدون أي ذكاء اصطناعي خارجي.</div>
      <div class="ac-flow"></div>
      <div class="ac-cols">
        <div class="ac-box"><h4>📡 رادار المخاطر <span class="ac-muted" style="font-weight:400">· الوكيل بيقيسها لحاله كل دورة</span></h4>
          <div class="ac-risks"></div>
          <h4 style="margin-top:6px">🗺️ اللي بيراقبه وبيديره</h4>
          <div class="ac-plan"></div>
          <details class="ac-more"><summary>✍️ تعليمات إضافية للوكيل (اختياري)</summary>
          <div class="sub">مثلاً: "خلّي الطاولات تتنظف خلال 3 دقائق وتقرير كل ساعة". الوكيل بيضيفها لشغله، وبيضل يراقب كل شي.</div>
          <textarea class="ac-goal"></textarea>
          <div class="ac-row"><button class="pri ac-set">أضف التعليمات</button><button class="ac-def">رجّع الافتراضي</button>
            <button class="ac-wake">راجع الوضع هلأ</button><button class="ac-rep">📄 تقرير الآن</button><button class="ac-week">📈 تقرير أسبوعي</button>
            <label class="ac-row ac-muted"><input type="checkbox" class="ac-auto"> 🔁 أيام متتالية تلقائياً</label></div>
          <div class="ac-msg ac-muted"></div></details></div>
        <div style="display:grid;gap:14px;align-content:start">
          <div class="ac-box"><h4>✋ قرارات بانتظار موافقتك</h4><div class="sub">الطلبيات، الخصومات الكبيرة، الحجوزات الكبيرة: الوكيل ما بينفذها إلا بموافقتك</div><div class="ac-aps"></div></div>
          <div class="ac-box"><h4>🏁 شروط المسابقة للوكيل (مع الدليل الحي)</h4><div class="ac-gate"></div></div>
        </div>
      </div>
      <div class="ac-box"><h4>📏 أداء الوكيل</h4><div class="ac-kpis"></div></div>
      <div class="ac-cols">
        <div class="ac-box"><h4>⚡ قرارات الوكيل لحظة بلحظة</h4><div class="sub">كل سطر: شو شاف الوكيل ← شو قرر وليش ← الأداة اللي استعملها ← النتيجة</div><div class="ac-runs"></div></div>
        <div style="display:grid;gap:14px;align-content:start">
          <div class="ac-box"><h4>🧰 أدوات الوكيل (وين بيصير الفعل)</h4><table class="ac-tools"></table></div>
          <div class="ac-box"><h4>📄 التقارير</h4><div class="ac-reports ac-muted"></div></div>
        </div>
      </div></div>`;
    const $ = (s) => el.querySelector(s);
    let typed = false, lastRun = null;
    $(".ac-goal").addEventListener("input", () => (typed = true));

    function render(s) {
      const m = s.metrics || {}, pend = (s.approvals || []).filter((a) => a.status === "pending");
      if (!typed) $(".ac-goal").value = s.goal || "";
      const risks = s.risks || [];
      const hot = risks.filter((r) => r.level !== "ok").length;
      $(".ac-risks").innerHTML = risks.map((r) => `<div class="ac-risk ${r.level}"><b>${esc(r.area)}</b><span>${esc(r.text)}</span>
        <small>${r.level === "ok" ? "✓ " : "⚡ الوكيل: "}${esc(r.action)}</small></div>`).join("") || `<span class="ac-muted">بيبلش يقيس أول ما يفتح الكافيه</span>`;
      const steps = [["📡", "مخاطر الآن", hot], ["🗺️", "بيراقب", (s.plan || []).length],
        ["👁️", "أحداث شافها", m.events_seen ?? 0], ["⚡", "أفعال نفّذها", m.actions ?? 0],
        ["✋", "بانتظارك", pend.length], ["📄", "تقارير", m.reports ?? 0]];
      $(".ac-flow").innerHTML = steps.map(([i, l, v]) => `<div class="ac-step"><span>${i} ${l}</span><b>${esc(v)}</b></div>`).join("");
      const objs = s.objectives || [];
      $(".ac-plan").innerHTML = (s.plan || []).map((p, i) => {
        const o = objs.find((x) => x.key === p.key) || {}, [ic, lab] = ST[p.status] || ["", p.status];
        return `<div class="ac-obj"><b>${ic}</b><div>${esc(p.step)}<small>${esc(o.why || "")}</small></div><span class="ac-pill ${p.status}">${lab}</span></div>`;
      }).join("") || `<span class="ac-muted">بيبلش أول ما يفتح الكافيه</span>`;
      $(".ac-aps").innerHTML = pend.map((a) => `<div class="ac-ap" data-id="${esc(a.id)}"><b>${esc(a.title_ar)}</b>
          <span class="ac-muted">ليش: ${esc(a.reason_ar || "")}</span><span class="ac-muted">${(a.details || []).map(esc).join(" · ")}</span>
          <input placeholder="ملاحظة (اختياري)"><div class="ac-row"><button class="ok" data-d="approve">موافقة</button><button class="no" data-d="reject">رفض</button></div></div>`).join("")
        || `<span class="ac-muted">ما في شي معلّق هلأ ✓</span>`;
      const used = (s.tools || []).filter((t) => t.used);
      const ext = used.filter((t) => !["decision_log", "footfall_analyze"].includes(t.name));
      const ap = m.approvals || {};
      const gate = [
        [objs.length > 0, "هدف الوردية ← خطة بنفسه", `قسّم هدف الوردية لـ ${objs.length} هدف فرعي وبيختار الخطوات حسب الوضع`],
        [ext.length >= 2, "يستعمل أداتين خارجيتين أو أكثر", ext.length ? ext.map((t) => t.ar).join("، ") : "لسا ما استعمل أدوات"],
        [(m.tasks_sent || 0) + (m.reports || 0) > 0, "ينفّذ فعل حقيقي خارج المحادثة", `${m.tasks_sent || 0} مهمة للموظفين · ${m.reports || 0} ملف تقرير`],
        [(ap.pending || 0) + (ap.approved || 0) + (ap.rejected || 0) > 0, "يوقف لموافقة الإنسان قبل الحساس",
          `معلّق ${ap.pending || 0} · وافقت ${ap.approved || 0} · رفضت ${ap.rejected || 0}`],
      ];
      $(".ac-gate").innerHTML = gate.map(([ok, t, ev]) => `<div class="ac-g ${ok ? "" : "no"}"><b>${ok ? "✅" : "⏳"}</b><div>${t}<small>${esc(ev)}</small></div></div>`).join("");
      const k = [["⏱️ زمن الاستجابة", m.avg_response_s != null ? m.avg_response_s + " ث" : "-"], ["🧹 مهام أنجزت", `${m.tasks_done || 0}/${m.tasks_sent || 0}`],
        ["⌛ معدل إنجاز المهمة", m.avg_task_min != null ? m.avg_task_min + " د" : "-"], ["🎯 ضمن المهلة", m.within_sla_pct != null ? m.within_sla_pct + "%" : "-"],
        ["📣 تصعيدات", m.escalations || 0], ["☕ بريكات (موافقة/تأجيل)", m.breaks ? `${m.breaks.approved}/${m.breaks.deferred}` : "-"],
        ["📞 حجوزات أكدها", m.bookings ? m.bookings.confirmed : "-"], ["📟 انتظار (معدل)", m.waitlist && m.waitlist.avg_wait_min != null ? m.waitlist.avg_wait_min + " د" : "-"]];
      $(".ac-kpis").innerHTML = k.map(([l, v]) => `<div class="ac-k"><b>${esc(v)}</b><span>${l}</span></div>`).join("");
      const top = (s.runs || [])[0];
      $(".ac-runs").innerHTML = (s.runs || []).slice(0, 10).map((r, i) => `<div class="ac-run ${i === 0 && top && top.id !== lastRun ? "fresh" : ""}">
          <header><b>${esc(r.clock || "")}</b><span class="ac-pill">${esc(TRIG[r.trigger] || r.trigger)}</span>
          ${(r.event_names || []).map((e) => `<span class="ac-pill">${esc(EV[e] || e)}</span>`).join("")}
          ${r.think_ms != null ? `<span class="ac-muted">فكّر ${r.think_ms} ms</span>` : ""}</header>
          ${(r.steps || []).map((x) => `<div class="ac-st"><span class="ac-tool ${x.ok ? "" : "bad"}">${x.ok ? "✓" : "❌"} ${esc(((s.tools || []).find((t) => t.name === x.tool) || {}).ar || x.tool)}${x.input && x.input.table ? " " + esc(x.input.table) : ""}${x.input && x.input.staff_id ? " " + esc(x.input.staff_id) : ""}</span>
            <span>${esc(x.why)}${x.input && (x.input.reason_ar || x.input.text_ar) ? `<br><span class="ac-muted">${esc(x.input.reason_ar || x.input.text_ar)}</span>` : ""}</span></div>`).join("")}
          ${r.error ? `<span class="ac-pill bad">${esc(r.error)}</span>` : ""}</div>`).join("") || `<span class="ac-muted">لما يصير شي بالمقهى، قرارات الوكيل بتظهر هون</span>`;
      lastRun = top && top.id;
      $(".ac-tools").innerHTML = `<tr><th>الأداة</th><th>شو بتعمل</th><th>وين الفعل</th><th>مرات</th></tr>` + (s.tools || []).map((t) =>
        `<tr><td><b>${esc(t.ar)}</b></td><td>${esc(t.desc)}</td><td>${esc(t.target)}</td><td class="n">${t.used || "-"}</td></tr>`).join("");
      $(".ac-reports").innerHTML = (s.reports || []).slice(0, 6).map((r) => `<a href="/api/shift/reports/${encodeURIComponent(r)}" target="_blank">${r.includes("_week_") ? "📈" : "📄"} ${esc(r)}</a>`).join("<br>")
        || "التقرير بينكتب تلقائياً آخر اليوم، أو اضغط 📄 تقرير الآن";
    }

    async function load() { try { render(await api("/api/shift/state")); } catch { /* server down */ } }
    async function act(fn, ok) {
      $(".ac-msg").textContent = "…";
      try { const r = await fn(); $(".ac-msg").textContent = ok(r); } catch (e) { $(".ac-msg").textContent = "⚠️ " + e.message; }
      load();
    }
    $(".ac-set").onclick = () => act(() => api("/api/shift/goal", { goal: $(".ac-goal").value }), () => { typed = false; return "✓ الوكيل استلم الهدف وقسّمه (شوف الخطة)"; });
    $(".ac-def").onclick = () => act(() => api("/api/shift/goal", { goal: "" }), () => { typed = false; return "✓ هدف الوردية الكامل"; });
    $(".ac-wake").onclick = () => act(() => api("/api/shift/wake", {}), () => "✓ الوكيل بيراجع الوضع");
    $(".ac-rep").onclick = () => act(() => api("/api/shift/report", { period: "shift" }), (r) => { window.open(r.url, "_blank"); return "✓ " + r.file; });
    $(".ac-week").onclick = () => act(() => api("/api/shift/report", { period: "week" }), (r) => { window.open(r.url, "_blank"); return "✓ " + r.file; });
    $(".ac-auto").onchange = (e) => act(() => api("/api/judges/autopilot", { on: e.target.checked }), (r) => r.on ? "✓ المقهى بيشتغل يوم ورا يوم لحاله" : "التشغيل التلقائي طافي");
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-d]"); if (!b) return;
      const card = b.closest("[data-id]");
      act(() => api(`/api/shift/approvals/${encodeURIComponent(card.dataset.id)}`, { decision: b.dataset.d, note: card.querySelector("input").value }),
        () => (b.dataset.d === "approve" ? "✓ وافقت، الوكيل بيكمّل التنفيذ" : "✓ رفضت، الوكيل ما رح ينفذ"));
    });
    api("/api/judges/state").then((j) => { $(".ac-auto").checked = !!j.autopilot; }).catch(() => {});
    (function connect() {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`);
      ws.onmessage = (ev) => { let m; try { m = JSON.parse(ev.data); } catch { return; } if (m.type === "shift_agent") render(m); };
      ws.onopen = () => setInterval(() => ws.readyState === 1 && ws.send("ping"), 20000);
      ws.onclose = () => setTimeout(connect, 2500);
    })();
    load(); setInterval(load, 5000);
  }
  return { mount };
})();
