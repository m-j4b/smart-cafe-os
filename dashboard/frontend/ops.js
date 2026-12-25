// Live operations: KPI counters, the judge's live control (guest -> order / call / bill / leave), front of house
// (reservations, waiting list with table pagers) and staff breaks decided by the agent.
// LiveOps.mountKpis(el) · LiveOps.mountJudge(el) · LiveOps.mountHost(el)
window.LiveOps = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  };
  let css = false;
  function style() {
    if (css) return; css = true;
    const s = document.createElement("style");
    s.textContent = `
.lo-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.lo-k{border-radius:14px;padding:12px 14px;background:rgba(127,127,127,.12);display:grid;gap:2px}
.lo-k b{font:800 28px/1.1 var(--f-head,inherit);letter-spacing:.5px}
.lo-k small{opacity:.75}.lo-k .lbl{font-size:12.5px;opacity:.8;font-weight:700}
.lo-k.up b{animation:loup .9s}
@keyframes loup{0%{color:#22c55e;transform:scale(1.12)}100%{transform:none}}
.lo-two{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:12px;margin-top:12px}
@media(max-width:900px){.lo-two{grid-template-columns:1fr}}
.lo-feed{display:grid;gap:6px;max-height:300px;overflow:auto}
.lo-o{display:grid;grid-template-columns:48px 44px minmax(0,1fr) auto;gap:8px;align-items:center;padding:6px 8px;border-radius:10px;background:rgba(127,127,127,.08);font-size:13px}
.lo-o.new{animation:lonew 1.2s}
@keyframes lonew{0%{background:rgba(34,197,94,.35)}}
.lo-bar{display:grid;grid-template-columns:110px 1fr 30px;gap:6px;align-items:center;font-size:12.5px;margin:3px 0}
.lo-bar i{display:block;height:10px;border-radius:5px;background:linear-gradient(90deg,#2f6bff,#e9b44c)}
.lo-tag{border-radius:999px;padding:2px 8px;font-size:11.5px;font-weight:700;background:rgba(127,127,127,.18)}
.lo-tag.ok{background:#16a34a33}.lo-tag.warn{background:#f59e0b33}.lo-tag.bad{background:#dc262633}.lo-tag.blue{background:#3b82f633}
.lo-j{display:grid;gap:10px}
.lo-row{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.lo-j button,.lo-h button{border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit;border-radius:999px;padding:7px 12px;font:600 13px/1 inherit;cursor:pointer}
.lo-j button.on{background:#2f6bff;border-color:#2f6bff;color:#fff}
.lo-j button.act{background:#e9b44c22;border-color:#e9b44c}
.lo-tables{display:grid;grid-template-columns:repeat(auto-fill,minmax(74px,1fr));gap:6px}
.lo-t{border-radius:10px!important;padding:8px 4px!important;display:grid!important;gap:2px;text-align:center;line-height:1.15!important}
.lo-t small{font-size:10.5px;opacity:.8}
.lo-t.Clean{border-color:#16a34a!important}.lo-t.Occupied{border-color:#3b82f6!important}.lo-t.Needs{border-color:#f59e0b!important}
.lo-t.Spill{border-color:#dc2626!important}.lo-t.held{outline:2px dashed #3b82f6}
.lo-t.on{background:#2f6bff!important;color:#fff}
.lo-res{font-size:12.5px;opacity:.9}
.lo-h{display:grid;gap:12px}
.lo-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}
.lo-box{border:1px solid rgba(127,127,127,.3);border-radius:12px;padding:10px;display:grid;gap:6px;align-content:start}
.lo-box h4{margin:0;font-size:14px}
.lo-it{border-radius:10px;padding:6px 8px;background:rgba(127,127,127,.08);font-size:13px;display:grid;gap:2px}
.lo-it small{opacity:.75}
.lo-staff{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.lo-in{border-radius:8px;border:1px solid rgba(127,127,127,.4);padding:6px 8px;background:transparent;color:inherit;width:70px;font:inherit}
.lo-msg{font-size:12.5px;opacity:.85;min-height:18px}`;
    document.head.appendChild(s);
  }
  const PREP = { new: "جديد", preparing: "بالتحضير", almost_ready: "قرب", ready: "جاهز", picked_up: "سُلّم" };
  const RES = { requested: ["بانتظار الوكيل", "warn"], confirmed: ["مؤكد", "ok"], holding: ["الطاولة محجوزة", "blue"], seated: ["وصلوا", "ok"],
    no_show: ["ما حضروا", "bad"], declined: ["اعتذار", "bad"], alternative: ["وقت بديل", "warn"], awaiting_manager: ["بانتظار المدير", "warn"] };
  const WAIT = { waiting: ["ينتظر", "warn"], called: ["البيجر رنّ", "blue"], seated: ["قعدوا", "ok"], gave_up: ["مشيوا", "bad"] };
  const STAFF = { working: ["شغّال", "ok"], requested: ["طالب بريك", "warn"], on_break: ["بالبريك", "blue"] };
  const tag = (m, k) => { const [t, c] = m[k] || [k, ""]; return `<span class="lo-tag ${c}">${esc(t)}</span>`; };

  // ---------------- KPIs ----------------
  function mountKpis(el) {
    style();
    el.innerHTML = `<div class="lo-day lo-res" style="margin-bottom:8px;font-size:14px"></div><div class="lo-kpis"></div><div class="lo-two"><div><b>🧾 آخر الطلبات (مباشر)</b><div class="lo-feed"></div></div>
      <div><b>🔥 الأكثر طلباً اليوم</b><div class="lo-top"></div></div></div>`;
    const prev = {}, seen = new Set();
    let first = true;
    async function tick() {
      let k; try { k = await api("/api/live/kpis"); } catch { return; }
      const m = k.money, o = k.orders, g = k.guests, d = k.day || {};
      el.querySelector(".lo-day").innerHTML = d.status === "running" || d.status === "paused"
        ? `📅 <b>${esc(d.weekday_ar || "")} ${esc(d.date || "")}</b> · 🕐 <b>${esc(d.clock)}</b> · ${d.status === "paused" ? "⏸ موقوف مؤقتاً" : "🟢 مفتوح"}${d.world === "waiting" ? " · ⏳ بانتظار Unity: الزباين بيجوا من المحاكاة ثلاثية الأبعاد" : d.world === "fast" ? " · ⏩ تخطي سريع" : ""}`
        : "⏹ الكافيه مسكّر حالياً: افتح يوم جديد من زر «▶️ ابدأ اليوم» فوق";
      const tiles = [
        ["orders", "🧾 الطلبات اليوم", o.today, `بالمطبخ ${o.in_kitchen} · جاهز ${o.ready} · سُلّم ${o.delivered}`],
        ["guests", "👥 الزبائن الآن", g.now, `اليوم ${g.today} · طاولات ${g.tables_busy}/${g.tables}`],
        ["rev", "💰 الإيراد (JOD)", m.revenue_jod.toFixed(2), `متوسط الفاتورة ${m.avg_ticket_jod ?? "-"}`],
        ["profit", "📈 الربح (JOD)", m.profit_jod.toFixed(2), `هامش ${m.margin_pct ?? "-"}% · تكلفة ${m.cost_jod.toFixed(2)}`],
        ["wait", "📟 بانتظار طاولة", k.host.waiting, `حجوزات اليوم ${k.host.bookings_today}`],
        ["ups", "✨ ترشيحات انقبلت", k.upsell ? k.upsell.accepted : 0, k.upsell ? `من ${k.upsell.offered} · +${(k.upsell.jod || 0).toFixed(2)} JOD` : ""],
        ["stock", "📦 مواد بدها انتباه", k.stock ? k.stock.summary.OUT + k.stock.summary.CRITICAL + k.stock.summary.LOW : "-",
          k.stock ? (k.stock.attention.join("، ") || "كل المواد متوفرة") + (k.stock.emergencies ? ` · 🚨 ${k.stock.emergencies} طوارئ` : "") : ""],
        ["break", "☕ بالبريك", k.host.on_break.length, k.host.break_requests.length ? `طلبات: ${k.host.break_requests.join("، ")}` : (k.host.on_break.join("، ") || "الكل شغّال")],
      ];
      el.querySelector(".lo-kpis").innerHTML = tiles.map(([id, l, v, sub]) =>
        `<div class="lo-k ${!first && String(prev[id]) !== String(v) ? "up" : ""}"><span class="lbl">${l}</span><b>${esc(v)}</b><small>${esc(sub)}</small></div>`).join("");
      tiles.forEach(([id, , v]) => (prev[id] = v));
      el.querySelector(".lo-feed").innerHTML = k.recent.map((r) => {
        const isNew = !first && !seen.has(r.order_id); seen.add(r.order_id);
        return `<div class="lo-o ${isNew ? "new" : ""}"><b>${esc(r.table)}</b><small>${esc(r.time)}</small><span>${esc(r.items)}</span>
          <span><b>${r.total_jod.toFixed(2)}</b> ${r.status === "pending" ? '<span class="lo-tag warn">موافقة</span>' : `<span class="lo-tag">${esc(PREP[r.prep] || r.prep || "")}</span>`}</span></div>`;
      }).join("") || `<span class="lo-res">لسا ما في طلبات اليوم</span>`;
      const max = Math.max(1, ...k.top_items.map((x) => x.qty));
      el.querySelector(".lo-top").innerHTML = k.top_items.map((x) => `<div class="lo-bar"><span>${esc(x.name)}</span><i style="width:${100 * x.qty / max}%"></i><b>${x.qty}</b></div>`).join("") || `<span class="lo-res">-</span>`;
      first = false;
    }
    tick(); setInterval(tick, 2000);
  }

  // ---------------- judge live control ----------------
  function mountJudge(el) {
    style();
    const S = { persona: "regular", table: null, personas: [], host: null };
    el.innerHTML = `<div class="lo-j">
      <div><b>1) نوع الزبون</b><div class="lo-row lo-personas"></div></div>
      <div><b>2) الطاولة</b> <span class="lo-res">(أخضر فاضية · أزرق مشغولة · برتقالي بدها تنظيف · منقّط = محجوزة)</span><div class="lo-tables"></div></div>
      <div><b>3) الحدث</b><div class="lo-row">
        <button class="act" data-sc="guest_arrive">🚶 أدخل الزبون للطاولة</button>
        <button class="act" data-sc="guest_order">🧾 يطلب أوردر</button>
        <button class="act" data-sc="call_waiter">🙋 ينادي الموظف</button>
        <button class="act" data-sc="bill_request">💳 يطلب الفاتورة</button>
        <button class="act" data-sc="guest_leave">👋 يغادر</button>
        <button data-sc="drink_spill">🫗 انسكاب</button>
        <button data-sc="lost_bag">👜 ينسى غرض</button>
        <button data-sc="customer_seated">⚡ يدخل ويطلب فوراً</button></div></div>
      <div class="lo-row"><button data-sc="waitlist_group">📟 مجموعة بدون طاولة (انتظار)</button>
        <button data-sc="wheelchair_door">♿ زبون على كرسي متحرك</button>
        <button data-sc="supplier_delivery">🚚 وصول المورّد</button></div>
      <div class="lo-row"><b>📦 مشكلة مخزون:</b>
        <button data-spoil="milk_full_fat" data-pct="75" data-why="عطل بثلاجة الحليب: خرب 75%">🥛 عطل بثلاجة الحليب</button>
        <button data-spoil="espresso_beans" data-pct="85" data-why="كيس بن انفتح ورطب: انرمى">☕ البن خرب</button>
        <button data-spoil="croissant_zaatar" data-pct="100" data-why="صينية الكرواسون وقعت">🥐 الكرواسون وقع</button>
        <button data-x="bakery_extra">🥐 المخبز بعت زيادة</button></div>
      <div class="lo-row"><b>↩️ خطأ بالخدمة:</b>
        <button data-x="wrong_order">☕ الزبون وصله طلب غلط</button>
        <button data-x="spill">🫗 انسكاب عشوائي</button></div>
      <div class="lo-row"><b>📞 حجز:</b> <input class="lo-in lo-g" type="number" min="1" max="12" value="4" title="عدد الأشخاص"> أشخاص الساعة
        <input class="lo-in lo-time" type="time" value="19:00" style="width:110px"><button class="lo-book">احجز</button>
        <span class="lo-arr"></span></div>
      <div class="lo-row"><b>☕ موظف يطلب بريك:</b> <span class="lo-brk"></span></div>
      <div class="lo-row"><b>📅 اليوم:</b><button data-day="start">▶️ ابدأ يوم</button><button data-day="pause">⏸</button><button data-day="resume">⏯</button>
        <button data-day="stop">⏹ سكّر</button>
        <button data-speed="1">×1</button><button data-speed="5">×5</button><button data-speed="20">×20</button><span class="lo-res lo-clock"></span></div>
      <div class="lo-row"><b>⏩ إثبات الوكيل:</b><button class="act" data-skip="10">⏩ تخطي 10 أيام عمل</button>
        <span class="lo-res lo-skip">الوكيل بيشغّل الكافيه 10 أيام كاملة بسرعة (قرارات، طلبات، مخزون، حسابات) وكلها بتنحفظ بالتقارير</span></div>
      <div class="lo-row"><b>🎥 المشهد:</b><button data-scene="morning">🌅 صباح</button><button data-scene="evening">🌙 مسا</button>
        <button data-scene="normal">👥 زحمة عادية</button><button data-scene="peak">🔥 وقت ذروة</button></div>
      <div class="lo-row"><b>🦺 مخالفة زي (60 ث):</b><button data-viol="K1:no_hairnet">K1 بدون شبكة</button><button data-viol="K2:no_gloves">K2 بدون كفوف</button>
        <button data-viol="H1:no_gloves">H1 بدون كفوف</button><button data-viol="H2:no_uniform">H2 بدون زي</button></div>
      <div class="lo-msg"></div></div>`;
    const $ = (s) => el.querySelector(s);
    const msg = (t) => ($(".lo-msg").textContent = t);
    async function load() {
      try {
        const [j, h] = await Promise.all([api("/api/judges/state"), api("/api/host/state")]);
        S.personas = j.personas; S.host = h;
        $(".lo-personas").innerHTML = S.personas.map((p) => `<button data-p="${esc(p.id)}" class="${p.id === S.persona ? "on" : ""}" title="${esc(p.description_ar || "")}">${esc(p.emoji || "")} ${esc(p.name_ar)} · ${p.guests}</button>`).join("");
        const held = h.held || {};
        $(".lo-tables").innerHTML = h.tables.map((t) => `<button class="lo-t ${esc(t.state.split(" ")[0])} ${held[t.table_id] ? "held" : ""} ${t.table_id === S.table ? "on" : ""}" data-t="${esc(t.table_id)}">
          <b>${esc(t.table_id)}</b><small>${t.seats || 2} كراسي${t.accessible ? " ♿" : ""}</small><small>${t.guests ? "👥 " + t.guests : held[t.table_id] ? "🔖 " + held[t.table_id] : "فاضية"}</small></button>`).join("");
        const arr = h.reservations.filter((r) => ["confirmed", "holding"].includes(r.status));
        $(".lo-arr").innerHTML = arr.length ? "وصلوا: " + arr.map((r) => `<button data-arrive="${esc(r.id)}">🔖 ${esc(r.id)} (${r.guests}) ${esc(r.at)}</button>`).join("") : "";
        $(".lo-brk").innerHTML = h.staff.map((s) => `<button data-brk="${esc(s.id)}" ${s.status !== "working" ? "disabled" : ""} title="${esc(s.label_ar)}">${esc(s.id)} ${s.status === "on_break" ? "☕" : s.status === "requested" ? "⏳" : ""}</button>`).join("");
        $(".lo-clock").textContent = h.running ? `الساعة ${h.clock}` : "اليوم متوقف";
      } catch { /* server down */ }
    }
    el.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      try {
        if (b.dataset.p) { S.persona = b.dataset.p; load(); return; }
        if (b.dataset.t) { S.table = b.dataset.t; load(); return; }
        if (b.dataset.sc) {
          const needsTable = !["waitlist_group", "wheelchair_door", "supplier_delivery"].includes(b.dataset.sc);
          if (needsTable && !S.table) { msg("⚠️ اختار طاولة أول"); return; }
          const r = await api("/api/judges/scenario", { scenario: b.dataset.sc, persona: S.persona, table: needsTable ? S.table : null });
          msg(`✓ ${b.textContent.trim()} ${needsTable ? "· " + S.table : ""}`);
        } else if (b.dataset.spoil) {
          const r = await api("/api/stock/spoil", { code: b.dataset.spoil, pct: +b.dataset.pct, reason: b.dataset.why });
          msg(`✓ ${b.dataset.why} · ضاع ${r.lost} وضل ${r.left}: شوف الوكيل كيف بيتصرف بالمخزون`);
        } else if (b.dataset.x === "wrong_order") {
          const r = await api("/api/judges/wrong_order", { table: S.table || null });
          msg(`✓ ${r.table}: ${r.kind_ar} · شوف الوكيل كيف بيعيد التحضير وبيعوّض`);
        } else if (b.dataset.x === "spill") {
          const r = await api("/api/judges/spill", { table: S.table || null });
          msg(`✓ ${r.spill.table}: انسكاب ${r.spill.size_ar} ${r.spill.spot_ar} · شوف الكاميرا والوكيل كيف بيتصرفوا`);
        } else if (b.dataset.x === "bakery_extra") {
          const r = await api("/api/judges/bakery_extra", {});
          msg(`✓ زيادة من المخبز (${r.added.join("، ")}) · بعد 6 المسا الوكيل بيرشحها وبيعمل عرض بدون خسارة`);
        } else if (b.classList.contains("lo-book")) {
          const r = await api("/api/host/reservations", { guests: +$(".lo-g").value, time: $(".lo-time").value });
          msg(`✓ طلب حجز ${r.reservation.id}: الوكيل بيقرر هلأ`);
        } else if (b.dataset.arrive) {
          const r = await api(`/api/host/reservations/${b.dataset.arrive}/arrive`, {}); msg("✓ " + (r.note || "صاحب الحجز وصل"));
        } else if (b.dataset.brk) {
          await api(`/api/staff/${b.dataset.brk}/break_request`, { reason: "طلب من الحكم" }); msg(`✓ ${b.dataset.brk} طلب بريك: الوكيل بيقيّم`);
        } else if (b.dataset.skip) {
          b.disabled = true;
          await api("/api/judges/skip", { days: +b.dataset.skip });
          const poll = setInterval(async () => {
            const k = await api("/api/judges/skip");
            $(".lo-skip").textContent = k.running ? `⏳ يوم ${k.done + 1} من ${k.total}…` :
              `✓ خلص ${k.done} أيام: ${k.days.reduce((a, d) => a + (d.guests || 0), 0)} زبون · صافي ${k.days.reduce((a, d) => a + (d.net_profit_jod || 0), 0).toFixed(0)} د.أ · شوف تبويب التقارير`;
            if (!k.running) { clearInterval(poll); b.disabled = false; }
          }, 1500);
          msg("⏩ بدأ التخطي: الوكيل شغال");
        } else if (b.dataset.scene) {
          const r = await api("/api/judges/scene", { action: b.dataset.scene });
          msg(r.ok ? `✓ ${r.ar}` : `⚠️ ${r.error}`);
        } else if (b.dataset.viol) {
          const [staff_id, violation] = b.dataset.viol.split(":");
          const r = await api("/api/judges/scene", { action: "uniform_violation", staff_id, violation });
          msg(r.ok ? `✓ ${r.ar}: شوف الكاميرا والوكيل` : `⚠️ ${r.error}`);
        } else if (b.dataset.day) {
          await api("/api/judges/day", { action: b.dataset.day, speed: 2 }); msg("✓ " + b.textContent);
        } else if (b.dataset.speed) {
          await api("/api/judges/day", { action: "speed", speed: +b.dataset.speed }); msg("✓ السرعة ×" + b.dataset.speed);
        }
      } catch (err) { msg("⚠️ " + err.message); }
      setTimeout(load, 600);
    });
    load(); setInterval(load, 3000);
  }

  // ---------------- front of house + staff ----------------
  function mountHost(el) {
    style();
    el.innerHTML = `<div class="lo-h"><div class="lo-res lo-stats"></div><div class="lo-cols">
      <div class="lo-box"><h4>📞 الحجوزات (قرار الوكيل)</h4><div class="lo-resv"></div></div>
      <div class="lo-box"><h4>📟 قائمة الانتظار (بيجر الطاولة)</h4><div class="lo-wait"></div></div></div>
      <div class="lo-box"><h4>👔 الموظفين: شغل اليوم والبريكات</h4><div class="lo-staff"></div></div></div>`;
    const $ = (s) => el.querySelector(s);
    async function load() {
      let h; try { h = await api("/api/host/state"); } catch { return; }
      const st = h.stats;
      $(".lo-stats").textContent = `حجوزات ${st.bookings} · مؤكدة ${st.confirmed} · ما حضروا ${st.no_show} · انتظروا ${st.waited} · قعدوا من الانتظار ${st.seated_from_wait} · مشيوا ${st.gave_up}` +
        (h.avg_wait_min != null ? ` · متوسط الانتظار ${h.avg_wait_min} د` : "") + ` · طلبات بريك ${st.break_requests} (موافقة ${st.breaks_approved}، تأجيل ${st.breaks_deferred})`;
      $(".lo-resv").innerHTML = h.reservations.map((r) => `<div class="lo-it"><div><b>${esc(r.id)}</b> · ${r.guests} أشخاص · ${esc(r.at)} ${r.table ? "· " + esc(r.table) : ""} ${tag(RES, r.status)}</div>
        <small>${esc(r.decision_ar || "")}${r.alt ? " · البديل " + esc(r.alt) : ""}</small></div>`).join("") || `<span class="lo-res">ما في حجوزات</span>`;
      $(".lo-wait").innerHTML = h.waitlist.map((w) => `<div class="lo-it"><div><b>📟 ${esc(w.pager)}</b> · ${w.guests} أشخاص · من ${esc(w.joined)} ${tag(WAIT, w.status)} ${w.table ? "→ " + esc(w.table) : ""}</div>
        <small>${w.status === "waiting" ? `الانتظار المتوقع ~${w.eta_min} د` : w.buzzed_at ? "رنّ الساعة " + esc(w.buzzed_at) : ""} · <a href="/static/pager.html?id=${esc(w.id)}" target="_blank">شاشة البيجر</a></small></div>`).join("") || `<span class="lo-res">ما في حدا بينتظر</span>`;
      const B = Object.fromEntries((h.board || []).map((b) => [b.id, b]));
      $(".lo-staff").innerHTML = h.staff.map((s) => { const b = B[s.id] || {}; return `<div class="lo-it"><div><b>${esc(s.id)}</b> ${esc(s.label_ar)} ${tag(STAFF, s.status)}</div>
        <div style="font:800 20px/1.3 inherit">${esc(b.head_ar || "")}</div>
        <small>📷 ${s.role === "hall" ? `أخذ ${b.orders_taken || 0} طلب · نزّل ${b.delivered || 0} · نظّف ${b.cleanings || 0} · نداءات ${(b.calls || 0) + (b.bills || 0)}`
          : s.role === "kitchen" ? `حضّر ${b.prepared || 0} صنف · إعادات ${b.remakes || 0}` : `حسابات ${b.bills || 0}`}</small>
        <small style="opacity:.6">سجل النظام: ${s.role === "hall" ? `نزّل ${(b.system || {}).delivered || 0}` : s.role === "kitchen" ? `حضّر ${(b.system || {}).prepared || 0}` : `حسابات ${(b.system || {}).bills || 0}`} · مهام ${(b.system || {}).duties || 0}</small>
        <small>بريكات ${s.breaks}${s.break_until ? " · يرجع " + String(Math.floor(s.break_until / 60)).padStart(2, "0") + ":" + String(Math.floor(s.break_until % 60)).padStart(2, "0") : ""}</small>
        ${s.request && s.request.decision_ar ? `<small>⏳ ${esc(s.request.decision_ar)}</small>` : ""}
        ${s.history.length ? `<small>✅ ${esc(s.history[s.history.length - 1].decision_ar)}</small>` : ""}</div>`; }).join("");
    }
    load(); setInterval(load, 2500);
  }

  return { mountKpis, mountJudge, mountHost };
})();
