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
.ac-muted{opacity:.7;font-size:12.5px}
.ac-loop{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
@media(max-width:900px){.ac-loop{grid-template-columns:repeat(2,1fr)}}
.ac-lp{border-radius:14px;padding:10px 12px;background:rgba(127,127,127,.1);position:relative;transition:.3s}
.ac-lp b{font:800 15px/1.3 var(--f-head,inherit)}.ac-lp .n{float:left;font:800 20px/1 var(--f-head,inherit);opacity:.85}
.ac-lp small{display:block;opacity:.75;font-size:12px;margin-top:3px}
.ac-lp.on{background:#2f6bff;color:#fff;box-shadow:0 0 0 3px #2f6bff55}
.ac-lp:not(:last-child)::after{content:"←";position:absolute;left:-10px;top:50%;transform:translateY(-50%);opacity:.6;font-weight:800}
.ac-sens{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:8px}
.ac-sen{display:grid;grid-template-columns:30px 1fr;gap:2px 8px;padding:8px 10px;border-radius:12px;background:rgba(22,163,74,.10);border-inline-start:4px solid #16a34a}
.ac-sen.warn{background:rgba(245,158,11,.12);border-color:#f59e0b}.ac-sen.bad{background:rgba(220,38,38,.12);border-color:#dc2626}
.ac-sen i{font-style:normal;font-size:20px;grid-row:span 2}.ac-sen span{font-size:12.5px;opacity:.85}
.ac-feed{display:grid;gap:7px;max-height:560px;overflow:auto}
.ac-d{display:grid;grid-template-columns:52px 1fr;gap:4px 10px;padding:8px 10px;border-radius:12px;background:rgba(127,127,127,.07)}
.ac-d.warn{background:rgba(245,158,11,.10)}.ac-d.fresh{animation:acnew 1.4s}
.ac-d .t{font-weight:800;opacity:.75;font-size:12.5px;grid-row:span 3}
.ac-d .why{font-size:12.5px;opacity:.85}
.ac-d .res{display:flex;flex-wrap:wrap;gap:6px;align-items:center;font-size:12px}
.ac-ctl{display:grid;gap:6px}
.ac-c{display:grid;grid-template-columns:28px 1fr auto;gap:2px 8px;align-items:center;padding:7px 9px;border-radius:10px;background:rgba(127,127,127,.07)}
.ac-c small{grid-column:2;opacity:.75;font-size:12px}
.ac-c .who{grid-row:span 2;border-radius:999px;padding:3px 9px;font-size:11.5px;font-weight:700;background:#16a34a33}
.ac-c .who.ask{background:#f59e0b55}
.ac-rule{display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:12.5px}
.ac-rule div{border-radius:10px;padding:7px 9px;background:rgba(127,127,127,.08);line-height:1.6}
.ac details.ac-more{border:1px solid rgba(127,127,127,.3);border-radius:14px;padding:8px 12px}
.ac details.ac-more>summary{margin:0}`;
    document.head.appendChild(s);
  }

  function mount(el) {
    style();
    el.innerHTML = `<div class="ac">
      <div class="ac-intro">الوكيل هو <b>مدير وردية</b> خاص بالمشروع (بدون ذكاء اصطناعي خارجي). بيشتغل لحاله طول الوقت بهالدورة:
        <b>يراقب</b> المقهى ← <b>يقرر</b> شو الأهم وليش ← <b>ينفّذ</b> بإيده (ساعات الموظفين، اللمبات، المهام، البيجر) ← <b>يتأكد</b> إنه الشي صار.
        الأشياء الحساسة بس (فلوس، شراء، خصم كبير) <b>بتستنى موافقتك</b>.</div>
      <div class="ac-loop"></div>
      <div class="ac-cols">
        <div class="ac-box"><h4>👁️ شو بيراقب هلأ</h4><div class="sub">الأخضر تمام، الأصفر بده انتباه، الأحمر الوكيل شغّال عليه</div><div class="ac-sens"></div>
          <h4 style="margin-top:4px">📡 تقييمه للمخاطر وشو ناوي يعمل</h4><div class="ac-risks"></div></div>
        <div style="display:grid;gap:14px;align-content:start">
          <div class="ac-box"><h4>✋ بانتظار موافقتك <span class="ac-pill ac-apn">0</span>
            <button class="ac-bell" style="float:left">🔔 فعّل التنبيه بالصوت والإشعار</button></h4><div class="ac-aps"></div>
            <details class="ac-more"><summary>📥 رسائل الوكيل للمدير <span class="ac-pill ac-mgn">0</span></summary><div class="ac-mgr" style="display:grid;gap:5px;margin-top:6px"></div></details>
            <div class="ac-rule"><div>✅ <b>بيعملها لحاله:</b><br>توزيع المهام، تنبيهات الساعات، لمبات الطاولات، ترتيب البار، الوقت المتوقع والبيجر، مي الطاولة، الإغلاق، تعويض صغير، التقارير</div>
              <div>✋ <b>ما بيعملها إلا بموافقتك:</b><br>طلبيات الشراء، الخصم الكبير، التعويض الكبير، الحجوزات الكبيرة، شراء طارئ من برّا</div></div></div>
          <div class="ac-box"><h4>🎛️ شو بيتحكم فيه</h4><div class="ac-ctl"></div></div>
        </div>
      </div>
      <div class="ac-box"><h4>🎯 أعطِ الوكيل هدف</h4>
        <div class="sub">اكتب أي هدف بكلامك (عربي، لهجة، أو إنجليزي)، مثلاً: "بدي المطبخ ما يتأخر أكثر من 10 دقائق وانتبه للحليب لا يخلص". الوكيل بيقسّمه لخطوات بنفسه وبيبلّش ينفّذ.</div>
        <textarea class="ac-goal" rows="2" style="width:100%"></textarea>
        <div class="ac-row"><button class="pri ac-set">🎯 أعطِ الهدف للوكيل</button><button class="ac-def">رجّع الهدف الافتراضي</button></div>
        <div class="ac-psrc ac-muted" style="margin:6px 0"></div><div class="ac-myplan" style="display:grid;gap:6px"></div></div>
      <div class="ac-box"><h4>🎲 موقف جديد: الوكيل يقرر ويحلل</h4>
        <div class="sub">النظام يولّد موقفاً عشوائياً حقيقياً بالكافيه (انسكاب، نداء، كرسي متحرك، مجموعة بلا طاولة، شحنة…)، الوكيل يتصرف لحاله، وGemini يحلل الموقف وقرار الوكيل.</div>
        <div class="ac-row"><button class="pri ac-sim">🎲 ولّد موقف جديد وخلّي الوكيل يحلله</button></div>
        <div class="ac-simout" style="display:grid;gap:8px;margin-top:8px"></div></div>
      <div class="ac-box"><h4>⚡ قراراته لحظة بلحظة</h4><div class="sub">كل قرار: الساعة · شو عمل · ليش · الأداة اللي استعملها · وهل تأكد إنه صار</div><div class="ac-feed"></div></div>
      <details class="ac-more"><summary>🏁 شروط المسابقة للوكيل (مع الدليل الحي) · 📏 أداؤه</summary>
        <div class="ac-gate" style="margin-top:8px"></div><div class="ac-kpis" style="margin-top:8px"></div></details>
      <details class="ac-more"><summary>🧰 كل أدوات الوكيل · 🗺️ أهدافه الدائمة</summary>
        <div class="ac-cols" style="margin-top:8px"><table class="ac-tools"></table><div class="ac-plan"></div></div></details>
      <details class="ac-more"><summary>📄 التقارير · 🔁 التشغيل التلقائي</summary>
        <div class="ac-row" style="margin-top:8px"><button class="ac-wake">راجع الوضع هلأ</button><button class="ac-rep">📄 تقرير الآن</button><button class="ac-week">📈 تقرير أسبوعي</button>
          <label class="ac-row ac-muted"><input type="checkbox" class="ac-auto"> 🔁 أيام متتالية تلقائياً</label></div>
        <div class="ac-reports ac-muted"></div></details>
      <div class="ac-msg ac-muted"></div></div>`;
    const $ = (s) => el.querySelector(s);
    let typed = false, lastTop = null;
    $(".ac-goal").addEventListener("input", () => (typed = true));

    // ---- manager alerts (replace Telegram): beep + browser notification when something needs the manager ----
    let bell = localStorage.getItem("ac-bell") === "1", seenAps = null, seenMgr = null, actx = null;
    const bellBtn = () => { $(".ac-bell").textContent = bell ? "🔔 التنبيه شغّال" : "🔕 فعّل التنبيه بالصوت والإشعار"; };
    bellBtn();
    $(".ac-bell").onclick = async () => {
      bell = !bell; localStorage.setItem("ac-bell", bell ? "1" : "0");
      if (bell && "Notification" in window && Notification.permission === "default") { try { await Notification.requestPermission(); } catch { /* */ } }
      if (bell) beep(); bellBtn();
    };
    function beep() {
      try {
        actx = actx || new (window.AudioContext || window.webkitAudioContext)();
        [0, 0.22].forEach((t) => { const o = actx.createOscillator(), g = actx.createGain(); o.frequency.value = 880; o.connect(g); g.connect(actx.destination);
          g.gain.setValueAtTime(0.15, actx.currentTime + t); g.gain.exponentialRampToValueAtTime(0.001, actx.currentTime + t + 0.18); o.start(actx.currentTime + t); o.stop(actx.currentTime + t + 0.2); });
      } catch { /* no audio */ }
    }
    function alertManager(title, body) {
      if (!bell) return;
      beep();
      try { if ("Notification" in window && Notification.permission === "granted") new Notification(title, { body, tag: "cafe-mgr" }); } catch { /* */ }
    }
    function watchNew(aps, mgr) {
      const ids = new Set(aps.map((a) => a.id)), mids = new Set(mgr.map((m) => m.id));
      if (seenAps) { const n = aps.find((a) => !seenAps.has(a.id)); if (n) alertManager("✋ قرار بانتظار موافقتك", n.what || ""); }
      if (seenMgr) { const n = mgr.find((m) => !seenMgr.has(m.id)); if (n) alertManager("🧠 رسالة من الوكيل", n.text_ar || ""); }
      seenAps = ids; seenMgr = mids;
    }

    function renderView(v) {
      $(".ac-loop").innerHTML = (v.loop || []).map((l) => `<div class="ac-lp ${l.key === v.phase ? "on" : ""}"><span class="n">${esc(l.n)}</span>
        <b>${l.icon} ${esc(l.name)}</b><small>${esc(l.text)}</small></div>`).join("");
      $(".ac-sens").innerHTML = (v.sensors || []).map((x) => `<div class="ac-sen ${x.level}"><i>${x.icon}</i><b>${esc(x.name)}</b><span>${esc(x.text)}</span></div>`).join("");
      $(".ac-ctl").innerHTML = (v.controls || []).map((c) => `<div class="ac-c"><span>${c.icon}</span><b>${esc(c.name)}</b>
        <span class="who ${c.who === "لحاله" ? "" : "ask"}">${esc(c.who)}</span><small>${esc(c.text)}</small></div>`).join("");
      const aps = v.approvals || [];
      $(".ac-apn").textContent = aps.length;
      watchNew(aps, lastMgr);
      if (!el.querySelector(".ac-aps input:focus")) {
        $(".ac-aps").innerHTML = aps.map((a) => `<div class="ac-ap" data-id="${esc(a.id)}" data-body="${esc(a.body)}" data-url="${esc(a.url)}"><b>${esc(a.what)}</b>
          ${a.why ? `<span class="ac-muted">ليش: ${esc(a.why)}</span>` : ""}${(a.details || []).length ? `<span class="ac-muted">${a.details.map(esc).join(" · ")}</span>` : ""}
          <input placeholder="ملاحظة (اختياري)"><div class="ac-row"><button class="ok" data-d="approve">موافقة</button><button class="no" data-d="reject">رفض</button></div></div>`).join("")
          || `<span class="ac-muted">ما في شي بستنى موافقتك هلأ ✓</span>`;
      }
      const feed = v.feed || [], top = feed[0], key = top ? top.ts + top.title : null;
      $(".ac-feed").innerHTML = feed.map((d, i) => `<div class="ac-d ${d.kind === "warn" ? "warn" : ""} ${i === 0 && key !== lastTop ? "fresh" : ""}">
          <span class="t">${esc(d.clock)}</span><b>${esc(d.title)}</b>
          <span class="why">${d.why ? "ليش: " + esc(d.why) : ""}${(d.more || []).length ? " · " + d.more.map(esc).join(" · ") : ""}</span>
          <span class="res"><span class="ac-tool ${d.ok ? "" : "bad"}">🔧 ${esc(d.tool)}${d.target ? " · " + esc(d.target) : ""}</span>
          ${d.verify ? `<span class="ac-pill ${/✓/.test(d.verify) ? "done" : /👀/.test(d.verify) ? "doing" : ""}">${esc(d.verify)}</span>` : ""}</span></div>`).join("")
        || `<span class="ac-muted">أول ما يفتح الكافيه، قرارات الوكيل بتظهر هون مع السبب والنتيجة</span>`;
      lastTop = key;
    }

    let lastMgr = [];
    function render(s) {
      const m = s.metrics || {};
      lastMgr = s.manager_inbox || [];
      $(".ac-mgn").textContent = lastMgr.length;
      $(".ac-mgr").innerHTML = lastMgr.map((x) => `<div class="ac-muted"><b>${esc(x.clock || "")}</b> ${esc(x.text_ar)}</div>`).join("") || `<span class="ac-muted">ما في رسائل</span>`;
      if (!typed) $(".ac-goal").value = s.goal || "";
      $(".ac-risks").innerHTML = (s.risks || []).map((r) => `<div class="ac-risk ${r.level}"><b>${esc(r.area)}</b><span>${esc(r.text)}</span>
        <small>${r.level === "ok" ? "✓ " : "⚡ الوكيل: "}${esc(r.action)}</small></div>`).join("") || `<span class="ac-muted">بيبلش يقيس أول ما يفتح الكافيه</span>`;
      const objs = s.objectives || [];
      $(".ac-plan").innerHTML = (s.plan || []).map((p) => {
        const o = objs.find((x) => x.key === p.key) || {}, [ic, lab] = ST[p.status] || ["", p.status];
        return `<div class="ac-obj"><b>${ic}</b><div>${esc(p.step)}<small>${esc(o.why || "")}</small></div><span class="ac-pill ${p.status}">${lab}</span></div>`;
      }).join("");
      // the goal's own steps (what Gemini took from the goal + what no tool covers), shown under the goal box
      const pl = s.planner || {};
      $(".ac-psrc").innerHTML = s.plan_source === "gemini"
        ? `🧠 الخطة من <b>Gemini</b> (${esc(pl.model || "")}): قسّم الهدف لخطوات من أدوات الوكيل الحقيقية`
        : pl.llm ? `⏳ الخطة الحالية بالكلمات المفتاحية${pl.error ? " (Gemini ما رد: " + esc(pl.error) + ")" : "، Gemini بيخطط…"}`
        : "📝 الخطة بالكلمات المفتاحية (ما في مفتاح Gemini على هالجهاز)";
      const mine = (s.plan || []).filter((p) => p.key === "not_covered" || /^🧠|^من كلمات الهدف/.test(p.why || ""));
      $(".ac-myplan").innerHTML = mine.map((p, i) => {
        const [ic, lab] = p.key === "not_covered" ? ["⚠️", "للمدير"] : ST[p.status] || ["", p.status];
        return `<div class="ac-obj"><b>${p.key === "not_covered" ? ic : i + 1}</b><div>${esc(p.step)}<small>${esc(p.why || "")}</small></div><span class="ac-pill ${p.status}">${lab}</span></div>`;
      }).join("") + `<small class="ac-muted">+ ${Math.max(0, (s.plan || []).length - mine.length)} مهمة دائمة بيضل يراقبها (انسكاب، مخزون، حجوزات…)</small>`;
      const ext = (s.tools || []).filter((t) => t.used && !["decision_log", "footfall_analyze"].includes(t.name));
      const ap = m.approvals || {};
      const gate = [
        [objs.length > 0, "هدف ← خطة بنفسه", `قسّم شغل الوردية لـ ${objs.length} هدف وبيختار الخطوات حسب الوضع`],
        [ext.length >= 2, "يستعمل أداتين خارجيتين أو أكثر", ext.length ? ext.map((t) => t.ar).join("، ") : "لسا ما استعمل أدوات"],
        [(m.tasks_sent || 0) + (m.reports || 0) > 0, "ينفّذ فعل حقيقي خارج المحادثة", `${m.tasks_sent || 0} مهمة للموظفين · ${m.reports || 0} ملف تقرير`],
        [(ap.pending || 0) + (ap.approved || 0) + (ap.rejected || 0) > 0, "يوقف لموافقة الإنسان قبل الحساس",
          `معلّق ${ap.pending || 0} · وافقت ${ap.approved || 0} · رفضت ${ap.rejected || 0}`],
      ];
      $(".ac-gate").innerHTML = gate.map(([ok, t, ev]) => `<div class="ac-g ${ok ? "" : "no"}"><b>${ok ? "✅" : "⏳"}</b><div>${t}<small>${esc(ev)}</small></div></div>`).join("");
      const k = [["⏱️ سرعة الرد", m.avg_response_s != null ? m.avg_response_s + " ث" : "-"], ["🧹 مهام أنجزت", `${m.tasks_done || 0}/${m.tasks_sent || 0}`],
        ["⌛ معدل إنجاز المهمة", m.avg_task_min != null ? m.avg_task_min + " د" : "-"], ["🎯 ضمن المهلة", m.within_sla_pct != null ? m.within_sla_pct + "%" : "-"],
        ["📣 تصعيدات", m.escalations || 0], ["☕ بريكات (موافقة/تأجيل)", m.breaks ? `${m.breaks.approved}/${m.breaks.deferred}` : "-"]];
      $(".ac-kpis").innerHTML = k.map(([l, v]) => `<div class="ac-k"><b>${esc(v)}</b><span>${l}</span></div>`).join("");
      $(".ac-tools").innerHTML = `<tr><th>الأداة</th><th>شو بتعمل</th><th>وين الفعل</th><th>مرات</th></tr>` + (s.tools || []).map((t) =>
        `<tr><td><b>${esc(t.ar)}</b></td><td>${esc(t.desc)}</td><td>${esc(t.target)}</td><td class="n">${t.used || "-"}</td></tr>`).join("");
      $(".ac-reports").innerHTML = (s.reports || []).slice(0, 6).map((r) => `<a href="/api/shift/reports/${encodeURIComponent(r)}" target="_blank">${r.includes("_week_") ? "📈" : "📄"} ${esc(r)}</a>`).join("<br>")
        || "التقرير بينكتب تلقائياً آخر اليوم، أو اضغط 📄 تقرير الآن";
    }

    async function loadView() { try { renderView(await api("/api/agent/overview")); } catch { /* server down */ } }
    async function load() { try { render(await api("/api/shift/state")); } catch { /* server down */ } loadView(); }
    async function act(fn, ok) {
      $(".ac-msg").textContent = "…";
      try { const r = await fn(); $(".ac-msg").textContent = ok(r); } catch (e) { $(".ac-msg").textContent = "⚠️ " + e.message; }
      load();
    }
    $(".ac-set").onclick = () => { $(".ac-psrc").textContent = "⏳ الوكيل بيخطط…"; act(() => api("/api/shift/goal", { goal: $(".ac-goal").value }), (r) => { typed = false;
      return r.plan_source === "gemini" ? "✓ Gemini قسّم الهدف لخطوات، والوكيل بلّش ينفّذ" : "✓ الوكيل استلم الهدف (خطة بالكلمات المفتاحية)"; }); };
    $(".ac-sim").onclick = async () => {
      const out = $(".ac-simout"), btn = $(".ac-sim");
      btn.disabled = true;
      out.innerHTML = `<div class="ac-obj"><b>⏳</b><div>بولّد موقف جديد، والوكيل بيتصرف وبيحلل…</div></div>`;
      try {
        const r = await api("/api/agent/simulate", {});
        const s = r.scene || {}, a = r.analysis || {};
        const RISK = { high: "🔴 عالي", medium: "🟠 متوسط", low: "🟢 منخفض" };
        out.innerHTML = `<div class="ac-obj"><b>🎲</b><div><b>الموقف:</b> ${esc(s.title_ar || s.event)}${s.table ? " · " + esc(s.table) : ""}<small>الساعة ${esc(s.clock || "")} · حدث حقيقي دخل نظام الكافيه</small></div></div>
          <div class="ac-obj"><b>⚡</b><div><b>شو عمل الوكيل (من سجل القرارات الحقيقي):</b>${(r.actions || []).map((x) =>
            `<small>• ${esc(x.title || "")}${x.tools && x.tools.length ? " · 🔧 " + esc(x.tools.join("، ")) : ""}${x.result ? " ← " + esc(x.result) : ""}</small>`).join("") || "<small>لسا ما في إجراء مسجّل</small>"}</div></div>
          ${a.error || !r.analysis ? `<div class="ac-obj"><b>🧠</b><div>التحليل غير متاح${a.error ? ": " + esc(a.error) : " (ما في مفتاح Gemini على هالجهاز)"}</div></div>` :
          `<div class="ac-obj"><b>🧠</b><div><b>تحليل الوكيل (Gemini · ${esc(a.model || "")})</b>
            <small><b>الموقف:</b> ${esc(a.situation_ar)}</small><small><b>الخطورة:</b> ${RISK[a.risk] || esc(a.risk)} · <b>الأولوية:</b> ${esc(a.priority_ar)}</small>
            <small><b>القرار:</b> ${esc(a.decision_ar)}</small><small><b>ليش:</b> ${esc(a.why_ar)}</small>
            <small><b>بده إنسان؟</b> ${esc(a.needs_human_ar)}</small></div></div>`}`;
      } catch (e) { out.innerHTML = `<div class="ac-obj"><b>⚠️</b><div>${esc(e.message)}</div></div>`; }
      btn.disabled = false;
      load();
    };
    $(".ac-def").onclick = () => act(() => api("/api/shift/goal", { goal: "" }), () => { typed = false; return "✓ رجع لشغل الوردية الكامل"; });
    $(".ac-wake").onclick = () => act(() => api("/api/shift/wake", {}), () => "✓ الوكيل بيراجع الوضع");
    $(".ac-rep").onclick = () => act(() => api("/api/shift/report", { period: "shift" }), (r) => { window.open(r.url, "_blank"); return "✓ " + r.file; });
    $(".ac-week").onclick = () => act(() => api("/api/shift/report", { period: "week" }), (r) => { window.open(r.url, "_blank"); return "✓ " + r.file; });
    $(".ac-auto").onchange = (e) => act(() => api("/api/judges/autopilot", { on: e.target.checked }), (r) => r.on ? "✓ المقهى بيشتغل يوم ورا يوم لحاله" : "التشغيل التلقائي طافي");
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-d]"); if (!b) return;
      const card = b.closest("[data-id]"), note = card.querySelector("input").value, d = b.dataset.d;
      const call = card.dataset.body === "po" ? () => api(`${card.dataset.url}/${d}`, { note })
        : () => api(card.dataset.url, { decision: d, note });
      act(call, () => (d === "approve" ? "✓ وافقت، الوكيل بيكمّل التنفيذ" : "✓ رفضت، الوكيل ما رح ينفذ"));
    });
    api("/api/judges/state").then((j) => { $(".ac-auto").checked = !!j.autopilot; }).catch(() => {});
    (function connect() {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`);
      ws.onmessage = (ev) => { let m; try { m = JSON.parse(ev.data); } catch { return; } if (m.type === "shift_agent") render(m); };
      ws.onopen = () => setInterval(() => ws.readyState === 1 && ws.send("ping"), 20000);
      ws.onclose = () => setTimeout(connect, 2500);
    })();
    load(); setInterval(load, 5000); setInterval(loadView, 2500);
  }
  return { mount };
})();
