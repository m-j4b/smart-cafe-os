// Judges Control Panel: pick a persona + table, run a scenario, watch the reaction live.
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STATE_AR = { "Clean": "نظيفة", "Occupied": "مشغولة", "Needs Cleaning": "تحتاج تنظيف",
                   "Spill Alert": "إنذار انسكاب", "Left Behind": "غرض منسي" };
const ALERTS = new Set(["Needs Cleaning", "Spill Alert", "Left Behind"]);
const S = { scenarios: [], personas: [], persona: "regular", table: "", tables: [], menu: [], approvals: [],
            running: new Map(), restocked: [], flash: new Set(), status: null };

function toast(msg, isError = false) {
  const t = $("toast");
  t.textContent = msg; t.className = "jtoast show" + (isError ? " error" : "");
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = "jtoast"), 3500);
}
const hhmmss = (ts) => (ts || new Date().toISOString()).slice(11, 19);

// ---------------- status ----------------
function setStatus(s) {
  S.status = s;
  const el = $("sim-status");
  if (!s) { el.dataset.mode = "off"; el.lastElementChild.textContent = "الاتصال المباشر مقطوع… إعادة المحاولة"; return; }
  el.dataset.mode = s.unity_connected ? "unity" : "demo";
  el.lastElementChild.textContent = s.unity_connected
    ? `Unity متصل (${s.unity_clients})` : "Unity غير متصل: الكافيه بيستنى Unity (ما في زباين مخترعة)";
}

// ---------------- pickers ----------------
function renderPersonas() {
  $("personas").innerHTML = S.personas.map((p) => `
    <button type="button" class="persona" role="radio" aria-checked="${p.id === S.persona}" data-persona="${esc(p.id)}">
      <span class="em">${esc(p.emoji)}</span><b>${esc(p.name_ar)}</b><small>${esc(p.description_ar)}</small>
    </button>`).join("");
}

function renderTablePick() {
  const byId = Object.fromEntries(S.tables.map((t) => [t.table_id, t]));
  $("table-pick").innerHTML =
    `<button type="button" class="tpick auto" role="radio" aria-checked="${!S.table}" data-tpick="">تلقائي حسب السيناريو</button>` +
    S.tables.map((t) => `
      <button type="button" class="tpick" role="radio" aria-checked="${t.table_id === S.table}" data-tpick="${esc(t.table_id)}"
              style="--led:${esc(byId[t.table_id]?.led?.hex || "#9ca3af")}" title="${esc(STATE_AR[t.state] || t.state)}">
        <i></i>${esc(t.table_id)}</button>`).join("");
}

function renderScenarios() {
  $("scenarios").innerHTML = S.scenarios.map((s) => {
    const running = [...S.running.values()].includes(s.id);
    const where = s.default_table ? `الطاولة: ${S.table || s.default_table}` : "المخزن / المخزون";
    return `
    <article class="scard ${running ? "running" : ""}">
      <div class="icon" aria-hidden="true">${esc(s.icon)}</div>
      <h3>${esc(s.title_ar)}<small>${esc(s.title_en)}</small></h3>
      <p>${esc(s.description_ar)}</p>
      <div class="where">${esc(where)}</div>
      <button class="jbtn" type="button" data-run="${esc(s.id)}" ${running ? "disabled" : ""}>
        ${running ? '<span class="dots">يعمل</span>' : "▶ تشغيل"}</button>
    </article>`;
  }).join("");
}

// ---------------- live feed ----------------
function addFeed(html, cls) {
  const feed = $("feed");
  feed.querySelector(".empty")?.remove();
  const li = document.createElement("li");
  li.className = "ev " + (cls || "");
  li.innerHTML = html;
  feed.prepend(li);
  while (feed.children.length > 60) feed.lastElementChild.remove();
  return li;
}

function reactionHtml(r) {
  const src = { unity: '<span class="tag unity">Unity</span>', agent: `<span class="tag agent">الوكيل${r.clock ? " · " + esc(r.clock) : ""}</span>`,
                day: '<span class="tag day">اليوم</span>', guest: '<span class="tag unity">📱 زبون</span>',
                camera: '<span class="tag unity">📷 الكاميرا</span>', host: '<span class="tag day">🛎️ الاستقبال</span>',
                staff: '<span class="tag day">👥 الموظفين</span>', supplier: '<span class="tag day">🚚 المورّد</span>',
                judge: '<span class="tag demo">🎬 سيناريو</span>' }[r.source] || (r.source === "demo"
                ? '<span class="tag demo">🧪 تجربة</span>' : `<span class="tag day">${esc(r.source || "")}</span>`);
  return `<header><b>${esc(r.title_ar)}${src}</b><time>${esc(hhmmss(r.ts))}</time></header>
    <ul>${(r.lines || []).map((l) => `<li dir="auto">${esc(l)}</li>`).join("")}</ul>`;
}

const thinking = new Map();   // command_id -> feed item while the agent works

Live.on((m) => {
  if (m.type === "status") setStatus(m);
  else if (m.type === "socket" && !m.open) setStatus(null);
  else if (m.type === "scenario_started") {
    S.running.set(m.command.id, m.command.scenario);
    renderScenarios();
    const p = m.command.persona || {};
    addFeed(`<header><b>${esc(m.icon)} أمر إلى ${m.mode === "unity" ? "Unity" : "المحاكي (وضع التجربة)"}: ${esc(m.title_ar)}</b>
      <time>${esc(hhmmss(m.ts))}</time></header>
      <ul><li>🎯 ${m.command.table ? "الطاولة " + esc(m.command.table) : "المخزون"} · 🧑 ${esc(p.name_ar || "")}</li>
      <li class="muted">${esc(m.command.id)}</li></ul>`, "cmd");
  } else if (m.type === "unity_ack") {
    addFeed(`<header><b>✔ Unity استلم الأمر وبدأ المشهد</b><time>${esc(hhmmss(m.ts))}</time></header>`, "cmd");
  } else if (m.type === "agent_thinking") {
    thinking.set(m.command_id, addFeed(`<header><b class="dots">🤖 الوكيل يقرأ طلب الزبون</b>
      <time>${esc(hhmmss(m.ts))}</time></header><ul><li dir="auto">«${esc(m.text)}»</li></ul>`, "think"));
  } else if (m.type === "reaction") {
    thinking.get(m.command_id)?.remove(); thinking.delete(m.command_id);
    addFeed(reactionHtml(m), m.kind);
    if (m.inventory) S.restocked = m.inventory;
    if (m.table) flash(m.table);
  } else if (m.type === "notice") {
    addFeed(`<header><b>⚠️ ${esc(m.text_ar)}</b><time>${esc(hhmmss(m.ts))}</time></header>`, "warn");
  } else if (m.type === "scenario_done") {
    S.running.delete(m.command_id); renderScenarios();
  } else if (m.type === "refresh") refreshSoon();
  else if (m.type === "day_status") setDay(m);
});

// ---------------- normal day ----------------
const DAY_STATE_AR = { idle: "لم يبدأ بعد", running: "يعمل", paused: "متوقف مؤقتاً", stopped: "أُنهي", finished: "انتهى اليوم" };
function setDay(d) {
  if (!d) return;
  S.day = d;
  const on = ["running", "paused"].includes(d.status);
  $("day-clock").textContent = d.clock;
  $("day-state").textContent = `${DAY_STATE_AR[d.status] || d.status}${on ? ` · ${({ unity: "Unity", fast: "تخطي سريع", server: "زباين الخادم" })[d.world] || "بانتظار Unity"} · ×${d.speed}` : ""}`;
  $("day-bar").style.width = `${Math.max(0, Math.min(100, d.progress || 0))}%`;
  $("day-start").textContent = on ? "↺ إعادة اليوم من الافتتاح" : "▶ بدء يوم طبيعي";
  $("day-pause").disabled = !on;
  $("day-pause").textContent = d.status === "paused" ? "▶ متابعة" : "⏸ إيقاف مؤقت";
  $("day-stop").disabled = !on;
  if (document.activeElement !== $("day-speed") && on) $("day-speed").value = String(d.speed);
  document.querySelector(".daybar").dataset.status = d.status;
  const s = d.stats || {};
  $("day-stats").innerHTML = d.status === "idle" ? "" : [
    ["👥", s.groups, "مجموعات"], ["🧾", s.orders, "طلبات"], ["🙋", s.calls, "استدعاء"], ["💳", s.bills, "فواتير"],
    ["🧹", s.cleanings, "تنظيف"], ["🚚", s.deliveries, "توريد"], ["🔔", s.reminders, "تذكير موافقة"], ["👜", s.left_behind, "أغراض منسية"],
  ].map(([i, v, l]) => `<span class="dstat">${i} <b>${v ?? 0}</b> ${l}</span>`).join("");
}

async function dayAction(action) {
  const speed = Number($("day-speed").value);
  try {
    const r = await Api.day({ action, speed, use_agent: $("use-agent").checked });
    setDay(r.day);
    if (action === "start") toast(r.mode === "unity" ? "أُرسل «بدء يوم طبيعي» إلى Unity" : "فتح الكافيه: بانتظار Unity");
  } catch (e) { toast(e.message, true); }
}
$("day-start").addEventListener("click", () => dayAction("start"));
$("day-pause").addEventListener("click", () => dayAction(S.day?.status === "paused" ? "resume" : "pause"));
$("day-stop").addEventListener("click", () => dayAction("stop"));
$("day-speed").addEventListener("change", () => { if (["running", "paused"].includes(S.day?.status)) dayAction("speed"); });

function flash(id) {
  S.flash.add(id); renderFloor();
  setTimeout(() => { S.flash.delete(id); renderFloor(); }, 3500);
}

// ---------------- snapshot of the café ----------------
function renderMap() {
  const alerts = S.alerts || [];
  $("floormap").innerHTML = FloorMap.html(S.tables, alerts, { selected: S.table, flash: S.flash });
  $("floor-banner").innerHTML = FloorMap.banner(S.tables, alerts);
  $("floor-legend").innerHTML = FloorMap.legend();
}

function renderFloor() {
  renderMap();
  $("floor").innerHTML = S.tables.map((t) => {
    const led = t.led || {};
    const o = t.active_order;
    return `<div class="tile ${S.flash.has(t.table_id) ? "flash" : ""}" style="--led:${esc(led.hex || "#9ca3af")}">
      <div class="tid">${esc(t.table_id)} <i class="${led.blink ? "blink" : ""}"></i></div>
      <div class="st">${esc(STATE_AR[t.state] || t.state)}</div>
      <div class="sm">${t.guests || 0} / ${t.seats} مقاعد</div>
      ${t.left_behind ? `<div class="sm">👜 ${esc(t.left_behind.object)}</div>` : ""}
      ${(t.guest_needs || []).length ? `<div class="sm">♿ ${esc(t.guest_needs.join(", "))}</div>` : ""}
      ${o ? `<div class="sm">🧾 ${esc(o.order_id)} · ${esc(o.status)}</div>` : ""}
    </div>`;
  }).join("");
  const low = S.menu.filter((m) => m.stock_status === "LOW").length;
  const out = S.menu.filter((m) => m.stock_status === "OUT").length;
  $("k-occ").textContent = `${S.tables.filter((t) => t.occupied).length} / ${S.tables.length}`;
  $("k-alerts").textContent = S.tables.filter((t) => ALERTS.has(t.state)).length;
  $("k-approvals").textContent = S.approvals.filter((a) => a.status === "pending").length;
  $("k-stock").textContent = `${low} / ${out}`;
  const icon = { loyalty_reward: "🎁", call_staff: "🙋", bill_requested: "🧾", assist_door: "♿", approval_wait: "⏳", need: "🧸" };
  $("j-alerts").innerHTML = (S.alerts || []).length
    ? `<span class="muted">تنبيهات الموظفين المفتوحة:</span>` + S.alerts.map((a) =>
      `<span class="chip alert">${icon[a.kind] || "🔔"} ${esc(a.table_id || "الباب")} · ${esc(a.kind_ar)}</span>`).join("")
    : `<span class="muted">لا توجد تنبيهات موظفين مفتوحة.</span>`;
  $("inv").innerHTML = S.restocked.length
    ? `<span class="muted">آخر شحنة:</span>` + S.restocked.map((c) =>
      `<span class="chip up">📦 ${esc(c.name_ar || c.name_en)}: ${c.old} → <b>${c.new}</b></span>`).join("")
    : `<span class="muted">المخزون: ${out} صنف نافد، ${low} منخفض. شغّلوا «وصول شحنة المورّد» لرؤية التحديث.</span>`;
}

async function refresh() {
  const [tables, menu, approvals, alerts] = await Promise.allSettled([Api.tables(), Api.menu(), Api.approvals(),
                                                                      Api.staffAlerts("open")]);
  if (alerts.status === "fulfilled") S.alerts = alerts.value;
  if (tables.status === "fulfilled") S.tables = tables.value;
  if (menu.status === "fulfilled") S.menu = menu.value;
  if (approvals.status === "fulfilled") S.approvals = approvals.value;
  renderFloor(); renderTablePick();
  $("snap-time").textContent = "آخر تحديث " + new Date().toLocaleTimeString("ar-JO");
}
let rt = null;
function refreshSoon() { clearTimeout(rt); rt = setTimeout(refresh, 150); }

// ---------------- actions ----------------
async function run(id) {
  try {
    const res = await Api.runScenario({ scenario: id, persona: S.persona, table: S.table || null,
                                        use_agent: $("use-agent").checked });
    if (!Live.connected) {          // no live channel: still show what happened by polling
      toast(`تم الإرسال (${res.mode}). التحديث سيظهر خلال ثوانٍ`);
      [2500, 5000, 9000].forEach((ms) => setTimeout(refresh, ms));
    }
  } catch (e) { toast(e.message, true); }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.pick) { S.table = S.table === b.dataset.pick ? "" : b.dataset.pick; renderMap(); renderTablePick(); renderScenarios(); }
  else if (b.dataset.alertDone) Api.alertDone(b.dataset.alertDone).then(refresh).catch((err) => toast(err.message, true));
  else if (b.dataset.persona) { S.persona = b.dataset.persona; renderPersonas(); }
  else if (b.dataset.tpick !== undefined) { S.table = b.dataset.tpick; renderMap(); renderTablePick(); renderScenarios(); }
  else if (b.dataset.run) run(b.dataset.run);
  else if (b.id === "clear-feed") $("feed").innerHTML = "";
});

// ---------------- start ----------------
Api.judgesState().then((s) => {
  S.scenarios = s.scenarios; S.personas = s.personas;
  setStatus(s);
  const a = $("agent-status");
  a.dataset.mode = "ready";
  a.lastElementChild.textContent = "وكيل التشغيل جاهز";
  renderPersonas(); renderScenarios(); setDay(s.day);
  (s.reactions || []).slice().reverse().forEach((r) => addFeed(reactionHtml(r), r.kind));
}).catch((e) => toast("تعذّر الاتصال بالخادم: " + e.message, true));
refresh();
setInterval(() => { if (!document.hidden && !Live.connected) refresh(); }, 5000);

// NFC taps: real links, so the browser opens the guest page without a popup block.
Api.qrMenu().then((m) => {
  if (!m.nfc_demo) return;
  const draw = () => {
    $("nfc-taps").innerHTML = (m.tap_tables || m.tables).map((t) =>
      `<a class="jbtn ghost" target="_blank" rel="noopener" href="/nfc/demo/${esc(t)}?present=${$("nfc-present").checked ? 1 : 0}">📶 ${esc(t)}</a>`).join("");
  };
  $("nfc-present").addEventListener("change", draw);
  draw();
  $("nfc-panel").hidden = false;
}).catch(() => {});
