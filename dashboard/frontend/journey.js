// "Try it yourself" as a guest journey: pick a character, walk in, sit, tap NFC, order on the real guest page,
// watch the pager, get the order with the agent's suggestions, leave (maybe forgetting a bag), then watch the agent.
window.Journey = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  async function api(path, body) {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  }
  const STEPS = [["enter", "🚪", "الدخول"], ["sit", "🪑", "الطاولة"], ["nfc", "📱", "NFC"], ["order", "📟", "البيجر"],
    ["served", "🍽️", "وصل الطلب"], ["after", "🧠", "الوكيل بعد ما طلعت"]];
  const ORDER = ["pick", "enter", "sit", "nfc", "order", "served", "after"];
  const PREP = { new: "استلمنا طلبك", preparing: "بتحضّر هلأ", almost_ready: "قرّب يجهز", ready: "جاهز، النادل جاي", picked_up: "وصل لطاولتك" };
  const FORGET = [["شنطة", "👜 شنطة"], ["موبايل", "📱 موبايل"], ["شمسية", "☂️ شمسية"], ["لابتوب", "💻 لابتوب"], ["مفاتيح", "🔑 مفاتيح"]];

  function style() {
    if (document.getElementById("jr-style")) return;
    const s = document.createElement("style");
    s.id = "jr-style";
    s.textContent = `
.jr{display:grid;gap:14px}
.jr-steps{display:flex;gap:6px;flex-wrap:wrap}
.jr-step{flex:1;min-width:100px;text-align:center;padding:8px 6px;border-radius:12px;background:rgba(127,127,127,.12);font:600 12.5px/1.3 inherit;opacity:.55}
.jr-step b{display:block;font-size:20px}
.jr-step.on{opacity:1;background:#2563eb;color:#fff}.jr-step.done{opacity:1;background:rgba(22,163,74,.18)}
.jr-grid{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:14px}
@media(max-width:900px){.jr-grid{grid-template-columns:1fr}}
.jr-card{border:1px solid rgba(127,127,127,.25);border-radius:16px;padding:14px;background:rgba(127,127,127,.06)}
.jr-card h4{margin:0 0 10px;font-size:15px}
.jr-people{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}
.jr-p{cursor:pointer;border:2px solid transparent;border-radius:14px;padding:12px;background:rgba(127,127,127,.1);text-align:center;font:inherit;color:inherit}
.jr-p:hover{border-color:#2563eb}.jr-p .e{font-size:38px;display:block}.jr-p small{display:block;opacity:.75;margin-top:4px}
.jr-big{font:700 15px/1 inherit;padding:12px 18px;border-radius:999px;border:0;background:#2563eb;color:#fff;cursor:pointer}
.jr-big.alt{background:rgba(127,127,127,.2);color:inherit}
.jr-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.jr-t{min-width:56px;padding:10px;border-radius:12px;border:1px solid rgba(127,127,127,.3);background:rgba(22,163,74,.12);cursor:pointer;font:700 14px inherit;color:inherit}
.jr-t[disabled]{background:rgba(127,127,127,.12);opacity:.45;cursor:not-allowed}
.jr-phone{width:100%;max-width:390px;height:640px;border:10px solid #111;border-radius:34px;overflow:hidden;background:#fff;margin:auto;display:block}
.jr-pager{display:flex;gap:14px;align-items:center;padding:12px;border-radius:14px;background:#111;color:#fde68a}
.jr-pager b{font:800 34px/1 inherit}.jr-pager small{color:#fff;opacity:.8}
.jr-feed{display:grid;gap:6px;max-height:330px;overflow:auto}
.jr-f{padding:8px 10px;border-radius:10px;background:rgba(127,127,127,.1);font-size:13px}
.jr-f.agent{border-inline-start:4px solid #2563eb}.jr-f small{display:block;opacity:.75}
.jr-sug{display:grid;gap:6px}.jr-sug div{padding:8px 10px;border-radius:10px;background:rgba(250,204,21,.15)}
.jr-view{display:flex;gap:6px}.jr-view button{flex:1}
.jr-who{display:flex;gap:10px;align-items:center;font-size:14px}.jr-who .e{font-size:34px}
.jr-hint{opacity:.75;font-size:13px;margin:6px 0 0}
.jr-pick{display:grid;grid-template-columns:64px minmax(0,1fr) 64px;align-items:center;gap:10px;
  background:radial-gradient(ellipse at 50% 85%,rgba(37,99,235,.35),transparent 60%),linear-gradient(180deg,#0b1430,#111c3f);
  border-radius:20px;padding:18px;color:#fff;min-height:520px}
.jr-arrow{width:58px;height:58px;border-radius:50%;border:2px solid rgba(255,255,255,.35);background:rgba(255,255,255,.08);
  color:#fff;font-size:30px;font-weight:800;line-height:1;font-family:inherit;cursor:pointer}.jr-arrow:hover{background:#2563eb;border-color:#2563eb}
.jr-hero{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px;align-items:center}
@media(max-width:900px){.jr-hero{grid-template-columns:1fr}}
.jr-hero img{width:100%;max-height:470px;object-fit:contain;filter:drop-shadow(0 18px 18px rgba(0,0,0,.45));animation:jrIn .35s ease}
@keyframes jrIn{from{opacity:0;transform:translateY(10px) scale(.97)}}
.jr-hero h3{margin:0;font:800 34px/1.2 inherit;color:#fde68a}.jr-hero p{opacity:.9;line-height:1.7}
.jr-traits{display:flex;gap:6px;flex-wrap:wrap;margin:10px 0}.jr-traits span{border:1px solid rgba(253,230,138,.5);border-radius:999px;padding:3px 10px;font-size:13px}
.jr-dots{display:flex;gap:6px;justify-content:center;margin-top:10px}.jr-dots i{width:9px;height:9px;border-radius:50%;background:rgba(255,255,255,.3)}.jr-dots i.on{background:#fde68a}
.jr-live{border-radius:16px;overflow:hidden}
.jr-cam{max-width:620px;margin:auto}
.jr-live[hidden]{display:none}
.jr-chat{display:grid;gap:8px;margin:10px 0}
.jr-msg{max-width:85%;padding:9px 12px;border-radius:14px;font-size:14px;line-height:1.6}
.jr-msg.waiter{background:#1e3a8a;color:#fff;justify-self:start;border-end-start-radius:4px}
.jr-msg.guest{background:#fde68a;color:#111;justify-self:end;border-end-end-radius:4px}
.jr-msg small{display:block;opacity:.7;font-size:11px}`;
    document.head.appendChild(s);
  }

  function mount(el) {
    if (!el) return;
    style();
    const S = { personas: [], j: null, tables: [], phoneOpen: false, forget: "", idx: 0, cam: null };
    el.innerHTML = `<div class="jr"><div class="jr-steps"></div>
      <div class="jr-card jr-live" hidden><h4>🎥 البث المباشر من يونيتي <small class="jr-live-mode" style="opacity:.7"></small></h4><div class="jr-cam"></div></div>
      <div class="jr-body"></div></div>`;
    const $ = (q) => el.querySelector(q);
    if (window.CamView) S.cam = CamView.mount($(".jr-cam"), { compact: true,
      empty: "بانتظار المحاكاة ثلاثية الأبعاد… بتشتغل لحالها لما تبدأ بشخصية (أو اضغط ▶ بالمربع تحت). أول تحميل بياخذ دقيقة تقريباً." });
    function liveView(mode) {
      $(".jr-live").hidden = !S.j;
      $(".jr-live-mode").textContent = mode === "cctv" ? "· كاميرا المراقبة اللي شايفتك" : "· بعيون الشخصية";
      if (S.cam && mode === "pov") S.cam.pick("journey_pov");   // cctv: Unity itself picks the camera that sees the guest
    }

    async function boot() {
      try { S.personas = (await api("/api/journey/personas")).personas || []; } catch { S.personas = []; }
      let id = new URLSearchParams(location.search).get("journey");
      try { id = id || localStorage.getItem("jr-id"); } catch { /* private mode */ }
      if (id) { try { S.j = await api(`/api/journey/${id}`); if (["nfc", "order"].includes(S.j.step)) S.phoneOpen = true; } catch { S.j = null; } }
      render();
    }
    function stepIdx() { return S.j ? ORDER.indexOf(S.j.step) : 0; }
    function renderSteps() {
      const i = stepIdx(), now = i >= ORDER.indexOf("nfc") ? i : i + 1;   // before the NFC tap the lit step is the next one to do
      $(".jr-steps").innerHTML = STEPS.map(([k, ic, ar]) => {
        const n = ORDER.indexOf(k);
        return `<div class="jr-step ${n === now ? "on" : n <= i ? "done" : ""}"><b>${ic}</b>${ar}</div>`;
      }).join("");
    }

    function who() {
      const p = S.j.persona;
      return `<div class="jr-who">${p.img ? `<img src="${esc(p.img)}" alt="" style="width:54px;height:72px;object-fit:contain">` : `<span class="e">${esc(p.emoji || "🧑")}</span>`}<div><b>${esc(p.name_ar)}</b><br>
        <small>${p.guests === 1 ? "شخص واحد" : p.guests + " أشخاص"}${(p.allergies || []).length ? " · حساسية " + esc(p.allergies.map((a) => ({ "Tree nuts": "مكسرات", Milk: "حليب", Gluten: "جلوتين" }[a] || a)).join("، ")) : ""}${S.j.table ? " · طاولة " + esc(S.j.table) : ""}</small></div></div>`;
    }
    function water() {
      return S.j.water ? `<p class="jr-hint">💧 ${S.j.water === "served" ? "النادل جابلك المي عالطاولة." : "النادل جاي ومعه المي."}</p>` : "";
    }
    function viewBox() {
      return `<div class="jr-card"><h4>👁️ المنظور بيونيتي</h4><div class="jr-view">
        <button class="jr-big ${S.j.view === "pov" ? "" : "alt"}" data-view="pov">🎮 بعيون الشخصية</button>
        <button class="jr-big ${S.j.view === "cctv" ? "" : "alt"}" data-view="cctv">📹 الكاميرا اللي شايفته</button></div>
        <p class="jr-hint">البث فوق. بدون يونيتي الرحلة بتشتغل عالنظام كامل وبتشوف كل خطوة هون.</p></div>`;
    }
    function feedBox() {
      const f = (S.j && S.j.feed) || [];
      return `<div class="jr-card"><h4>📡 شو صار مع طاولتك (الكافيه والوكيل)</h4><div class="jr-feed">${f.map((x) =>
        `<div class="jr-f ${x.source === "agent" || x.source === "shift_agent" ? "agent" : ""}"><b>${esc(x.clock || x.ts)} · ${esc(x.title)}</b>${x.lines.map((l) => `<small>${esc(l)}</small>`).join("")}</div>`).join("")
        || `<span class="jr-hint">لسا ما صار إشي. كل حدث (كاميرا، طلب، مهمة موظف) بيطلع هون.</span>`}</div></div>`;
    }

    function chat(c) {
      return `<div class="jr-chat">${c.messages.map((m) => `<div class="jr-msg ${m.who}"><small>${m.who === "waiter" ? "🧑‍🍳 النادل " + esc(c.staff || "") : "🙋 إنت"} · ${esc(m.clock || "")}</small>${esc(m.text)}</div>`).join("")}</div>`;
    }

    function stage() {
      const j = S.j, st = j.step;
      if (st === "pick") return `<div class="jr-card"><h4>الخطوة 1: ادخل الكافيه</h4>${who()}<p class="jr-hint">كاميرا الباب بتشوفك، بس ما بتنحسب زبون لحد ما تقعد.</p>
        <button class="jr-big" data-act="enter">🚪 ادخل الكافيه</button></div>`;
      if (st === "enter") return `<div class="jr-card"><h4>الخطوة 2: اختار طاولة واقعد</h4>${who()}
        <div class="jr-row" style="margin-top:10px">${S.tables.map((t) => `<button class="jr-t" data-sit="${esc(t.table_id)}" ${t.free ? "" : "disabled"} title="${esc(t.state)}">${esc(t.table_id)}<br><small>${t.seats || ""} كراسي</small></button>`).join("")}</div>
        <p class="jr-hint">الرمادي: عليها زباين أو بدها تنظيف أو محجوزة.</p></div>`;
      const talk = j.talk;
      if (st === "sit" && talk && talk.status === "open") return `<div class="jr-card"><h4>💬 النادل ${esc(talk.staff || "")} إجا لعندك</h4>${who()}
        <p class="jr-hint">🧠 الوكيل شاف ${talk.guests === 1 ? "شخص واحد" : talk.guests + " أشخاص"} على ${esc(talk.table)} (${talk.seats} كراسي) و${esc(talk.suggest)} فاضية، فبعت النادل يسأل. جاوب إنت كأنك الضيف:</p>
        ${chat(talk)}<div class="jr-row">${talk.options.map((o) => `<button class="jr-big" data-talk="${esc(talk.id)}" data-key="${esc(o.key)}">${esc(o.label)}</button>`).join("")}</div></div>`;
      if (st === "sit") return `<div class="jr-card"><h4>الخطوة 3: امسح ملصق NFC عالطاولة</h4>${who()}${water()}${talk ? `<details open><summary>💬 المحادثة مع النادل</summary>${chat(talk)}</details>` : ""}
        <p class="jr-hint">الجلسة بتنفتح لطاولتك بس، وبتتغير أول ما تفضى الطاولة: ما حدا بيقدر يطلب من برا الكافيه.</p>
        <button class="jr-big" data-act="nfc">📱 امسح NFC</button></div>`;
      if (st === "nfc" || st === "order" || st === "served") {
        const os = j.orders || [];
        const pager = os.map((o) => `<div class="jr-pager"><div><small>رقم الاستلام</small><br><b>#${esc(o.pickup_no)}</b></div>
          <div><b style="font-size:16px">${esc(PREP[o.prep_status] || o.prep_status)}</b><br>
          <small>${o.items.map((i) => `${i.qty}× ${esc(i.name_ar)}`).join("، ")}${o.eta_min != null && o.prep_status !== "picked_up" ? ` · الجاهزية المتوقعة ~${o.eta_min} د` : ""}</small></div></div>`).join("");
        const sug = (j.suggestions || []).map((s) => `<div>✨ <b>${esc(s.name_ar)}</b> · ${Number(s.price_jod).toFixed(2)} د.أ<br><small>${esc(s.reason_ar)}</small></div>`).join("");
        return `<div class="jr-card"><h4>${st === "served" ? "الخطوة 5: وصل طلبك 🍽️" : st === "order" ? "الخطوة 4: البيجر والوقت المتوقع" : "الخطوة 3: اطلب من المنيو"}</h4>${who()}${water()}
          ${pager ? `<div style="display:grid;gap:8px;margin:10px 0">${pager}</div>` : `<p class="jr-hint">اختار من المنيو جوّا الموبايل واضغط «أرسل الطلب».</p>`}
          ${st === "served" ? `<h4>✨ الوكيل بيرشح معه</h4><div class="jr-sug">${sug || "<span class='jr-hint'>ما في ترشيح مناسب هلأ (ما بيرشح إشي ناقص بالمخزون).</span>"}</div>
            <div class="jr-row" style="margin-top:12px"><select class="jr-forget"><option value="">ما نسيت إشي</option>${FORGET.map(([v, a]) => `<option value="${v}" ${S.forget === v ? "selected" : ""}>انسى ${a}</option>`).join("")}</select>
            <button class="jr-big" data-act="leave">👋 خلصت، بدي أطلع</button></div>` : ""}
          ${S.phoneOpen ? `<iframe class="jr-phone" src="${esc(j.order_url || "/nfc/demo/" + j.table)}" title="منيو الطاولة"></iframe>` : ""}</div>`;
      }
      return `<div class="jr-card"><h4>الخطوة 6: شو عمل الوكيل بعد ما طلعت</h4>${who()}
        <p>حالة الطاولة: <b>${esc(j.table_state || "-")}</b> </p>${j.led ? `<p>💡 لمبة طاولتك: <span style="display:inline-block;width:14px;height:14px;border-radius:50%;background:${esc(j.led.hex)};vertical-align:middle;box-shadow:0 0 8px ${esc(j.led.hex)}"></span> <b>${esc(j.led.ar || "")}</b> <small style="opacity:.7">(نفس لمبة الطاولة باللعبة)</small></p>` : ""}
        <p class="jr-hint">الكاميرا بتشوف الطاولة فضيت، والوكيل بيبعت موظف ينظفها${j.forget ? "، وبيسجّل الغرض المنسي بالأمانات" : ""}. شوف التفاصيل تحت.</p>
        <div class="jr-row"><button class="jr-big" data-view="cctv">📹 شوف كاميرا الطاولة</button><button class="jr-big alt" data-act="again">🔁 رحلة جديدة</button></div></div>`;
    }

    function render() {
      renderSteps();
      $(".jr-live").hidden = !S.j;
      if (!S.j) {
        const ps = S.personas, p = ps[S.idx] || {};
        $(".jr-body").innerHTML = !ps.length ? `<div class="jr-card">بحمّل الشخصيات…</div>` : `<div class="jr-pick">
          <button class="jr-arrow" data-nav="-1" aria-label="الشخصية السابقة">❯</button>
          <div><div class="jr-hero"><img src="${esc(p.img)}" alt="${esc(p.name_ar)}">
            <div><small style="opacity:.7">اختار شخصيتك 🎮 · ${S.idx + 1}/${ps.length}</small><h3>${esc(p.emoji || "")} ${esc(p.name_ar)}</h3>
              <div class="jr-traits">${(p.traits_ar || []).map((t) => `<span>${esc(t)}</span>`).join("")}</div>
              <p>${esc(p.description_ar)}</p>
              <button class="jr-big" data-p="${esc(p.id)}" style="font-size:18px;padding:14px 26px">▶ ابدأ بهالشخصية</button>
              <p class="jr-hint" style="color:#fff">بتمشي كزبون حقيقي خطوة بخطوة، وكل إشي بيمر عالنظام الحقيقي: الكاميرات، الطلب، البار، والوكيل.</p></div></div>
            <div class="jr-dots">${ps.map((_, i) => `<i class="${i === S.idx ? "on" : ""}"></i>`).join("")}</div></div>
          <button class="jr-arrow" data-nav="1" aria-label="الشخصية التالية">❮</button></div>`;
        return;
      }
      const keepPhone = el.querySelector(".jr-phone");
      $(".jr-body").innerHTML = `<div class="jr-grid"><div>${stage()}</div><div style="display:grid;gap:14px">${viewBox()}${feedBox()}</div></div>`;
      if (keepPhone && S.phoneOpen) {                 // keep the guest page as it is (cart, session) across refreshes
        const fresh = el.querySelector(".jr-phone");
        if (fresh) fresh.replaceWith(keepPhone);
      }
    }

    async function refresh() {
      try { S.j ? localStorage.setItem("jr-id", S.j.id) : localStorage.removeItem("jr-id"); } catch { /* private mode */ }
      if (!S.j) return;
      try {
        const j = await api(`/api/journey/${S.j.id}`);
        S.j = { ...S.j, ...j };
        if (S.j.step === "enter") {
          const h = await api("/api/host/state");
          const held = h.held || {};
          S.tables = h.tables.map((t) => ({ ...t, free: t.state === "Clean" && !t.guests && !held[t.table_id] }));
        }
        const phone = el.querySelector(".jr-phone");
        if (phone && (S.j.step === "nfc" || S.j.step === "order" || S.j.step === "served")) {
          // only the dynamic parts change: avoid reloading the guest page
          const body = document.createElement("div");
          body.innerHTML = stage();
          const card = el.querySelector(".jr-body .jr-card");
          if (card) {
            [...card.children].forEach((c) => { if (!c.classList.contains("jr-phone")) c.remove(); });
            [...body.firstElementChild.children].forEach((c) => { if (!c.classList.contains("jr-phone")) card.insertBefore(c, phone); });
          }
          renderSteps();
          const fb = el.querySelectorAll(".jr-grid > div:last-child .jr-card")[1];
          if (fb) { const t = document.createElement("div"); t.innerHTML = feedBox(); fb.replaceWith(t.firstElementChild); }
        } else render();
      } catch { /* server restarting */ }
    }

    el.addEventListener("change", (e) => { if (e.target.classList.contains("jr-forget")) S.forget = e.target.value; });
    el.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b || b.disabled) return;
      try {
        if (b.dataset.nav) { const n = S.personas.length; S.idx = (S.idx + Number(b.dataset.nav) + n) % n; render(); return; }
        if (b.dataset.p) { window.SimDock?.start(); S.j = await api("/api/journey/start", { persona: b.dataset.p }); S.phoneOpen = false; S.forget = ""; liveView("pov"); }
        else if (b.dataset.view) { await api(`/api/journey/${S.j.id}/view`, { mode: b.dataset.view }); S.j.view = b.dataset.view; liveView(b.dataset.view); }
        else if (b.dataset.talk) { await api(`/api/seating/${b.dataset.talk}/answer`, { key: b.dataset.key }); }
        else if (b.dataset.sit) { S.j = { ...S.j, ...(await api(`/api/journey/${S.j.id}/step`, { step: "sit", table: b.dataset.sit })) }; }
        else if (b.dataset.act === "enter") { S.j = { ...S.j, ...(await api(`/api/journey/${S.j.id}/step`, { step: "enter" })) }; }
        else if (b.dataset.act === "nfc") { S.j = { ...S.j, ...(await api(`/api/journey/${S.j.id}/step`, { step: "nfc" })) }; S.phoneOpen = true; render(); return; }
        else if (b.dataset.act === "leave") { S.phoneOpen = false; S.j = { ...S.j, ...(await api(`/api/journey/${S.j.id}/step`, { step: "leave", forget: S.forget || null })) }; }
        else if (b.dataset.act === "again") { S.j = null; S.phoneOpen = false; $(".jr-live").hidden = true; }
        await refresh(); render();
      } catch (err) { alert(err.message); }
    });
    boot();
    setInterval(refresh, 1500);
  }
  return { mount };
})();
