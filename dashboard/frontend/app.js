// Smart Café OS dashboard UI. All data goes through Api (api.js).
const REFRESH_MS = 5000;
const state = { tables: [], approvals: [], menu: [], vision: null, audit: [], tab: "pending",
                hiddenClasses: new Set(), busy: new Set(), flash: new Set(), selected: null };

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const jod = (n) => (Number(n) || 0).toFixed(2);
const pretty = (s) => String(s).replace(/_/g, " ");
const ALERT_STATES = new Set(["Needs Cleaning", "Spill Alert", "Left Behind"]);
const TABLE_STATES = ["Clean", "Occupied", "Needs Cleaning", "Spill Alert", "Left Behind"];
const CLASS_COLORS = { table: "#38bdf8", person: "#facc15", chair: "#a3e635", spill: "#f87171",
                       "cell phone": "#c084fc" };
const classColor = (c) => CLASS_COLORS[c] || "#e2e8f0";

function toast(msg, isError = false) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast show" + (isError ? " error" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = "toast"), 3200);
}

// ---------------- loading ----------------
let lastLoad = 0;                     // a full reload is 11 requests: at most one every LOAD_GAP_MS
const LOAD_GAP_MS = 4000;
async function loadAll() {
  lastLoad = Date.now();
  const results = await Promise.allSettled([
    Api.tables(), Api.approvals(), Api.menu(), Api.vision(), Api.audit(), Api.kpis(), Api.staffAlerts("open"),
    Api.inventory(), Api.purchaseOrders(), Api.lostItems(), Api.decisions(),
  ]);
  const [tables, approvals, menu, vision, audit, kpis, alerts, inv, pos, lost, decs] = results;
  if (inv.status === "fulfilled") state.inventory = inv.value;
  if (pos.status === "fulfilled") state.pos = pos.value;
  if (lost.status === "fulfilled") state.lost = lost.value;
  if (decs.status === "fulfilled") state.decisions = decs.value;
  if (alerts.status === "fulfilled") state.alerts = alerts.value;
  if (kpis.status === "fulfilled") state.kpis = kpis.value;
  if (tables.status === "fulfilled") state.tables = tables.value;
  if (approvals.status === "fulfilled") state.approvals = approvals.value;
  if (menu.status === "fulfilled") state.menu = menu.value;
  state.vision = vision.status === "fulfilled" ? vision.value : null;
  if (audit.status === "fulfilled") state.audit = audit.value;
  const failed = results.filter((r) => r.status === "rejected" && !/501/.test(r.reason?.message));
  if (failed.length) toast("Some data failed to load: " + failed[0].reason.message, true);
  render();
  $("last-refresh").textContent = "Updated " + new Date().toLocaleTimeString();
}

function render() {
  // each panel draws on its own: a panel that is not on this page never stops the others
  for (const f of [renderStats, renderAlerts, renderTables, renderQueue, renderVision, renderLog, renderMenu,
                   renderInventory, renderPOs, renderLost, renderDecisions]) {
    try { f(); } catch { /* panel not on this page */ }
  }
}

// ---------------- inventory: coverage + supplier ETA ----------------
function renderInventory() {
  const inv = state.inventory;
  if (!inv || !$("inv-meta") || !$("inv-body")) return;   // old inventory table is not on the unified page
  const s = inv.summary || {};
  $("inv-meta").textContent = `${s.out} out · ${s.low} low · ${s.ok} ok · ${s.on_order} on order`;
  $("inv-basis").textContent = `Per day = sales ${inv.basis} scaled to a ${inv.open_hours_per_day}-hour day (no sales yet: 2× reorder level)`;
  const short = $("inv-filter").value === "short";
  const rows = inv.items.filter((i) => !short || i.stock_status !== "OK" || i.incoming_qty);
  $("inv-body").innerHTML = rows.map((i) => {
    const days = i.coverage_days;
    const pct = days === null ? 0 : Math.min(100, (days / 3) * 100);
    const sb = i.stock_status === "OUT" ? "var(--bad)" : days !== null && days < 1 ? "var(--warn)" : "var(--ok)";
    const po = (state.pos || []).find((p) => p.po_id === i.incoming_po);
    return `<tr>
      <td><b>${esc(i.name_en)}</b><span class="ar" lang="ar">${esc(i.name_ar)}</span></td>
      <td class="num">${esc(i.stock_qty)} <span class="badge ${esc(i.stock_status)}">${esc(i.stock_status)}</span>
        <div class="muted small">reorder ${esc(i.reorder_level)}</div></td>
      <td class="num">${esc(i.sold_today)}${i.received_today ? `<div class="muted small">+${esc(i.received_today)} in</div>` : ""}</td>
      <td class="num">${esc(i.per_day)}${i.demand_basis === "estimate" ? '<div class="muted small">est.</div>' : ""}</td>
      <td><span lang="ar">${esc(i.coverage_ar)}</span><div class="muted small">${esc(i.coverage_en)}</div>
        <div class="stockbar" style="--sb:${sb}"><i style="width:${pct}%"></i></div></td>
      <td>${i.incoming_qty ? `+${esc(i.incoming_qty)} · <b>${esc(i.incoming_po)}</b>
        <div class="muted small">${esc(po ? po.status_ar : i.incoming_status)}${i.eta_label ? ` · ETA ${esc(i.eta_label)}` : ""}</div>` : '<span class="muted">—</span>'}</td>
    </tr>`;
  }).join("") || `<tr><td colspan="6" class="empty">Nothing low ✓</td></tr>`;
}

// ---------------- purchase orders: draft -> manager -> supplier -> received ----------------
state.poEdit = {};      // po_id -> {item_code: qty} while the manager edits a draft
function renderPOs() {
  const list = (state.pos || []).slice(0, 12);
  $("pos").innerHTML = list.map((p) => {
    const edit = state.poEdit[p.po_id];
    const busy = state.busy.has(p.po_id);
    const lines = p.items.map((i) => edit ? `
        <li><label>${esc(i.name_en)} <span class="muted">(stock ${esc(i.stock_at_draft)})</span>
          <input type="number" min="0" max="500" value="${esc(edit[i.item_code] ?? i.qty)}" data-po-qty="${esc(p.po_id)}"
                 data-code="${esc(i.item_code)}" aria-label="Quantity of ${esc(i.name_en)}"></label></li>`
      : `<li>${esc(i.name_en)} × <b>${esc(i.qty)}</b></li>`).join("");
    const eta = ["ordered", "delayed"].includes(p.status) && p.eta_label ? `<div class="tline">🚚 ETA <b>${esc(p.eta_label)}</b>${p.delays ? ` · late ×${esc(p.delays)}` : ""}</div>` : "";
    const actions = p.status === "draft" ? (edit ? `
        <button class="btn approve small" data-po-save="${esc(p.po_id)}" ${busy ? "disabled" : ""}>Save</button>
        <button class="btn ghost small" data-po-cancel="${esc(p.po_id)}">Cancel</button>` : `
        <button class="btn approve small" data-po-approve="${esc(p.po_id)}" ${busy ? "disabled" : ""}>Approve</button>
        <button class="btn ghost small" data-po-edit="${esc(p.po_id)}" ${busy ? "disabled" : ""}>Edit</button>
        <button class="btn reject small" data-po-reject="${esc(p.po_id)}" ${busy ? "disabled" : ""}>Reject</button>`)
      : ["ordered", "delayed"].includes(p.status) ? `<button class="btn ghost small" data-po-receive="${esc(p.po_id)}" ${busy ? "disabled" : ""}>Mark received</button>` : "";
    return `<article class="pocard s-${esc(p.status)}">
      <div class="qhead"><span class="qtitle">${esc(p.po_id)} · <span class="badge po-${esc(p.status)}">${esc(p.status)}</span></span>
        <span class="qtotal">${jod(p.total_cost_jod)} JOD</span></div>
      <div class="tline"><span lang="ar">${esc(p.status_ar)}</span> · ${esc(p.supplier)} · by ${esc(p.created_by)} · ${esc((p.created_at || "").slice(11, 16))}</div>
      ${eta}
      <details ${edit ? "open" : ""}><summary class="muted">${p.items.length} items</summary><ul class="polines">${lines}</ul></details>
      ${actions ? `<div class="qactions">${actions}</div>` : ""}
    </article>`;
  }).join("") || `<div class="empty">No purchase orders yet.</div>`;
}

async function poAction(id, fn, msg) {
  state.busy.add(id); renderPOs();
  try { await fn(); toast(msg); delete state.poEdit[id]; await loadAll(); }
  catch (e) { toast(e.message, true); }
  finally { state.busy.delete(id); renderPOs(); }
}

// ---------------- lost & found ----------------
function renderLost() {
  const list = state.lost || [];
  const open = list.filter((e) => e.status !== "returned").length;
  $("lost-count").textContent = list.length ? `${open} waiting for owner · ${list.length} total` : "";
  $("lost-body").innerHTML = list.slice(0, 30).map((e) => `<tr>
      <td>${esc((e.detected_at || "").slice(11, 16))}</td><td><b>${esc(e.table_id)}</b></td>
      <td>👜 ${esc(e.object)}</td>
      <td><span class="badge lost-${esc(e.status)}">${esc(e.status_ar)}</span>
        ${e.stored_at ? `<div class="muted small">stored ${esc(e.stored_at.slice(11, 16))}</div>` : ""}
        ${e.returned_at ? `<div class="muted small">returned ${esc(e.returned_at.slice(11, 16))}</div>` : ""}</td>
      <td>${e.status !== "returned" ? `<button class="btn ghost small" data-lost-return="${esc(e.lost_id)}">Returned to owner</button>` : ""}</td>
    </tr>`).join("") || `<tr><td colspan="5" class="empty">Nothing forgotten ✓</td></tr>`;
}

// ---------------- agent decision log ----------------
const DEC_ICON = { claude: "🤖", rules: "⚖️", day: "🧑‍🍳", purchasing: "📦" };
function renderDecisions() {
  const f = $("dec-filter").value;
  const list = (state.decisions || []).filter((d) =>
    !f || (f.startsWith("risk:") ? d.risk === f.slice(5) : d.source === f)).slice(0, 60);
  $("decisions").innerHTML = list.map((d) => `<li class="risk-${esc(d.risk)}">
      <time>${esc((d.ts || "").slice(11, 19))}${d.clock ? `<small> · ${esc(d.clock)}</small>` : ""}</time>
      <div><span class="dsrc">${DEC_ICON[d.source] || "•"} ${esc(d.source)}</span>
        <span class="badge risk ${esc(d.risk)}">${esc(d.risk)} risk</span>
        ${d.table_id ? `<b>${esc(d.table_id)}</b>` : ""} <span dir="auto">${esc(d.title)}</span>
        <div class="dtools">${(d.tools || []).map((t) => `<code class="${t.ok ? "" : "err"}" title="${esc(t.note)}">${esc(t.tool)}${t.ok ? "" : " ✗"}</code>`).join(" ")}
          ${d.result ? `<span class="muted" dir="auto">→ ${esc(d.result)}</span>` : ""}</div></div>
    </li>`).join("") || `<li class="empty">No decisions yet.</li>`;
}

// ---------------- stats ----------------
function renderStats() {
  $("stat-occupied").textContent = `${state.tables.filter((t) => t.occupied).length} / ${state.tables.length}`;
  $("stat-pending").textContent = state.approvals.filter((a) => a.status === "pending").length;
  $("stat-alerts").textContent = state.tables.filter((t) => ALERT_STATES.has(t.state)).length;
  const low = state.menu.filter((m) => m.stock_status === "LOW").length;
  const out = state.menu.filter((m) => m.stock_status === "OUT").length;
  $("stat-stock").textContent = `${low} / ${out}`;
  renderKpis();
}

// KPI numbers from GET /api/kpis, also pushed live as {"type":"kpis"} after every change.
function renderKpis() {
  const k = state.kpis;
  if (!k) return;
  const dash = (v, f = (x) => x) => (v === null || v === undefined ? "–" : f(v));
  $("stat-entrants").textContent = dash(k.entrants);
  $("stat-orders").innerHTML = `${esc(k.orders)}<small class="stat-sub"> · ${esc(k.orders_open)} open</small>`;
  $("stat-wait").innerHTML = dash(k.avg_wait_min, (v) => `${esc(v)}<small class="stat-sub"> min</small>`);
  $("stat-wait").parentElement.title = k.avg_wait_basis === "open"
    ? "Average age of open orders (none finished yet)" : "Average minutes from order to ready";
  $("stat-milk").innerHTML = `${esc(k.milk_liters)}<small class="stat-sub"> L</small>`;
  $("stat-conv").textContent = dash(k.conversion_pct, (v) => `${v}%`);
}

// ---------------- staff alert cards (call waiter, bill, door assist, approval reminders) ----------------
const ALERT_ICON = { loyalty_reward: "🎁", call_staff: "🙋", bill_requested: "🧾", assist_door: "♿", approval_wait: "⏳", need: "🧸" };
function renderAlerts() {
  const list = state.alerts || [];
  $("alerts-count").textContent = list.length ? `${list.length} open` : "";
  $("alerts").innerHTML = list.map((a) => `
    <article class="acard k-${esc(a.kind)}">
      <div class="ahead"><span class="aicon" aria-hidden="true">${ALERT_ICON[a.kind] || "🔔"}</span>
        <b>${esc(a.table_id || "Door")}</b> · <span lang="ar">${esc(a.kind_ar)}</span>${a.reason_ar ? ` · <span lang="ar">${esc(a.reason_ar)}</span>` : ""}
        ${a.repeats ? `<span class="chip warn">×${a.repeats + 1}</span>` : ""}</div>
      ${a.tab ? `<div class="tline">Open bill: <b>${jod(a.tab.total_jod)} JOD</b>${a.tab.pending_jod ? ` (+${jod(a.tab.pending_jod)} pending)` : ""}</div>` : ""}
      ${a.reserved_table ? `<div class="tline">Reserved table: <b>${esc(a.reserved_table)}</b></div>` : ""}
      ${a.order_id ? `<div class="tline">Order ${esc(a.order_id)} is waiting in the approval queue</div>` : ""}
      <div class="afoot"><span class="ttimer" data-since="${esc(a.created_at)}" data-warn="3">⏱ <b>–</b></span>
        <button class="btn approve small" data-alert-done="${esc(a.alert_id)}" type="button"
                aria-label="Mark ${esc(a.kind)} at ${esc(a.table_id || "door")} done">Done · تم</button></div>
    </article>`).join("") || `<div class="empty">No open alerts ✓</div>`;
  renderFloor();
  tickTimers();
}

async function alertDone(id) {
  try {
    await Api.alertDone(id);
    state.alerts = (state.alerts || []).filter((a) => a.alert_id !== id);
    renderAlerts();
  } catch (e) { toast(e.message, true); }
}

// ---------------- live table timers ----------------
const TIMER_WARN_MIN = { "Spill Alert": 2, "Left Behind": 5, "Needs Cleaning": 5, "Occupied": 60 };
const ORDER_WARN_MIN = 10;
const STATE_UI = { Occupied: "مشغولة", "Needs Cleaning": "بانتظار التنظيف", "Spill Alert": "انسكاب", "Left Behind": "غرض منسي", Clean: "فاضية" };
function fmtElapsed(sec) {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}:${String(s).padStart(2, "0")}`;
}
// every duration is in CAFÉ minutes, on the one sim clock the server and Unity share (not the wall clock)
function fmtSim(min) {
  min = Math.max(0, Math.round(min));
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h} س ${m} د` : `${m} د`;
}
function tickTimers() {
  const now = Date.now(), sim = state.simMin;
  document.querySelectorAll("[data-since]").forEach((el) => {
    const sm = el.dataset.sinceMin;
    if (sm !== undefined && sm !== "") {
      if (sim == null) { el.hidden = true; return; }        // café closed: no table timers
      el.hidden = false;
      const min = sim - Number(sm);
      el.querySelector("b").textContent = fmtSim(min);
      el.classList.toggle("late", !!el.dataset.warn && min >= Number(el.dataset.warn));
      return;
    }
    if (el.dataset.sim === "1") { el.hidden = true; return; }   // a timer from before the day started
    const t = Date.parse(el.dataset.since);
    if (Number.isNaN(t)) return;
    const sec = (now - t) / 1000;
    el.querySelector("b").textContent = fmtElapsed(sec);
    el.classList.toggle("late", el.dataset.warn && sec / 60 >= Number(el.dataset.warn));
  });
}
setInterval(tickTimers, 1000);

// ---------------- live floor map + selected-table ticket ----------------
function renderFloor() {
  const alerts = state.alerts || [], tables = state.tables;
  const rank = (t) => FloorMap.status(t, alerts).rank;
  // show the table the manager picked, otherwise the most urgent one
  const sel = tables.find((t) => t.table_id === state.selected) || [...tables].sort((a, b) => rank(b) - rank(a))[0];
  const focused = document.activeElement?.closest?.("#floormap [data-pick]")?.dataset.pick;
  $("floormap").innerHTML = FloorMap.html(tables, alerts, { selected: sel?.table_id, flash: state.flash, closed: state.closed });
  if (focused) $("floormap").querySelector(`[data-pick="${CSS.escape(focused)}"]`)?.focus();
  $("floor-banner").innerHTML = state.closed
    ? `<div class="fm-banner st-off" role="status"><span aria-hidden="true">🌙</span><b>الكافيه مسكّر هلأ: كل الطاولات فاضية واللمبات طافية</b></div>`
    : FloorMap.banner(tables, alerts);
  $("floor-legend").innerHTML = FloorMap.legend();
  // the lamp strip draws from this same answer, at the same moment: map and lamps can never show different states
  document.dispatchEvent(new CustomEvent("tables:update", { detail: { tables, closed: state.closed } }));
  renderTicket(sel, alerts);
}

function renderTicket(t, alerts) {
  const box = $("table-ticket");
  if (!t) { box.innerHTML = `<div class="empty">No tables.</div>`; return; }
  const s = FloorMap.status(t, alerts);
  const o = t.active_order && t.active_order.status !== "rejected" ? t.active_order : null;
  const mine = alerts.filter((a) => a.table_id === t.table_id);
  const badge = s.why === "bill" ? "Bill requested" : o ? (o.status === "pending" ? "Awaiting approval" : "Tab open") : "No open tab";
  box.className = `panel span-4 ticket st-${s.key}`;
  box.innerHTML = `
    <div class="tk-head"><span class="tk-name">★ TABLE ${esc(t.table_id)}</span><span class="tk-badge">● ${badge}</span></div>
    <div class="tk-total">${jod(o?.total_jod)}<small>JOD</small></div>
    <div><bdi lang="ar"><b>${s.icon} ${esc(s.ar)}</b></bdi> <span class="muted">· ${t.guests || 0} of ${esc(t.seats)} seats</span></div>
    ${t.state_since && t.state !== "Clean" ? `<div><span class="ttimer" data-sim="1" data-since-min="${t.state_since_min ?? ""}" data-since="${esc(t.state_since)}" data-warn="${TIMER_WARN_MIN[t.state] || ""}">⏱ ${esc(STATE_UI[t.state] || t.state)} من <b>–</b></span></div>` : ""}
    ${(t.declared_allergies || []).length ? `<div class="notice">Allergies: ${t.declared_allergies.map(esc).join(", ")}</div>` : ""}
    ${t.left_behind ? `<div class="notice">👜 Left behind: ${esc(t.left_behind.object)}</div>` : ""}
    ${o ? `<ul class="tk-lines">${o.items.map((i) => `<li><span>${esc(i.name_en)}</span><b>× ${esc(i.qty)}</b></li>`).join("")}</ul>
      <div class="muted small">${esc(o.order_id)} · ${esc(pretty(o.prep_status || o.status))}</div>` : `<div class="muted">No order on this table.</div>`}
    <div class="tk-actions">
      ${mine.map((a) => `<button type="button" class="btn approve" data-alert-done="${esc(a.alert_id)}">Done · <span lang="ar">${esc(a.kind_ar)}</span></button>`).join("")}
      ${ALERT_STATES.has(t.state) ? `<button type="button" class="btn ghost" data-clean="${esc(t.table_id)}">Mark clean</button>` : ""}
    </div>`;
  tickTimers();
}

// ---------------- tables ----------------
function renderTables() {
  renderFloor();
  const legend = new Map();
  state.tables.forEach((t) => legend.set(t.state, t.led));
  $("led-legend").innerHTML = TABLE_STATES.filter((s) => legend.has(s)).map((s) =>
    `<span><i class="led" style="--led:${esc(legend.get(s).hex)}"></i>${esc(s)}</span>`).join("");

  $("tables").innerHTML = state.tables.map((t) => {
    const led = t.led || {};
    const o = t.active_order;
    const conflicts = new Set(t.allergen_conflicts || []);
    const allergenChips = (t.order_allergens || []).map((a) =>
      `<span class="chip ${conflicts.has(a) ? "conflict" : "allergen"}">${conflicts.has(a) ? "⚠ " : ""}${esc(a)}</span>`).join("");
    const access = [...(t.accessibility || []), ...(t.guest_needs || [])].map((a) =>
      `<span class="chip access">${a.includes("wheelchair") ? "♿ " : ""}${esc(pretty(a))}</span>`).join("");
    const orderHtml = o ? `
      <div class="order">
        <div class="ohead"><b>${esc(o.order_id)}</b>
          <span><span class="badge ${esc(o.status)}">${esc(o.status)}</span> · ${jod(o.total_jod)} JOD</span></div>
        <ul>${o.items.map((i) => `<li>${esc(i.name_en)} × ${esc(i.qty)}</li>`).join("")}</ul>
      </div>` : `<div class="tline">No active order</div>`;
    const notices = [];
    if (conflicts.size) notices.push(`Allergen conflict: ${[...conflicts].map(esc).join(", ")}`);
    if (t.left_behind) notices.push(`Left behind: ${esc(t.left_behind.object)}`);
    if (t.pending_approvals?.length) notices.push(`<button type="button" class="linkish" data-goto-pending="1">✋ بانتظار موافقتك (${t.pending_approvals.length}): افتحها بقائمة "بانتظار"</button>`);
    const options = TABLE_STATES.map((s) => `<option ${s === t.state ? "selected" : ""}>${esc(s)}</option>`).join("");
    return `
      <article class="tcard ${ALERT_STATES.has(t.state) ? "alert" : ""} ${state.flash.has(t.table_id) ? "flash" : ""}"
               data-tid="${esc(t.table_id)}" style="--led:${esc(led.hex || "#9ca3af")}"
               aria-label="Table ${esc(t.table_id)}, ${esc(t.state)}">
        <div class="thead">
          <span class="tid">${esc(t.table_id)}</span>
          <span class="tstate"><i class="led ${led.blink ? "blink" : ""}" title="LED ${esc(led.color)}"></i>
            ${esc(t.state)}</span>
        </div>
        <div class="tline">${t.occupied ? "🟢 Occupied" : "⚪ Empty"} · <b>${t.guests ?? "?"}</b> guests · <b>${esc(t.seats)}</b> seats · LED <b>${esc(led.color || "off")}</b></div>
        <div class="ttimers">
          ${t.state_since && t.state !== "Clean" ? `<span class="ttimer" data-sim="1" data-since-min="${t.state_since_min ?? ""}" data-since="${esc(t.state_since)}" data-warn="${TIMER_WARN_MIN[t.state] || ""}"
               title="Time in state ${esc(t.state)}">⏱ ${esc(STATE_UI[t.state] || t.state)} من <b>–</b></span>` : ""}
          ${o && o.status !== "rejected" && !["ready", "picked_up"].includes(o.prep_status) ? `<span class="ttimer" data-sim="1" data-since-min="${o.created_min ?? ""}" data-since="${esc(o.created_at)}"
               data-warn="${ORDER_WARN_MIN}" title="Since the order was placed">⏳ بانتظار الطلب <b>–</b></span>` : ""}
        </div>
        ${access ? `<div>${access}</div>` : ""}
        ${(t.declared_allergies || []).length ? `<div class="tline">Declared allergies: <b>${t.declared_allergies.map(esc).join(", ")}</b></div>` : ""}
        ${allergenChips ? `<div>${allergenChips}</div>` : ""}
        ${orderHtml}
        ${notices.map((n) => `<div class="notice">${n}</div>`).join("")}
        <div class="tactions">
          <label class="muted" for="st-${esc(t.table_id)}">State</label>
          <select id="st-${esc(t.table_id)}" data-table="${esc(t.table_id)}">${options}</select>
          ${ALERT_STATES.has(t.state) ? `<button class="btn ghost small" data-clean="${esc(t.table_id)}">Mark clean</button>` : ""}
        </div>
      </article>`;
  }).join("") || `<div class="empty">No tables.</div>`;
  tickTimers();
}

async function changeTableState(id, newState) {
  try {
    const updated = await Api.setTableState(id, newState);
    state.tables = state.tables.map((t) => (t.table_id === id ? updated : t));
    renderTables(); renderStats();
    toast(`${id} → ${newState}`);
    Api.audit().then((a) => { state.audit = a; renderLog(); }).catch(() => {});
  } catch (e) { toast(e.message, true); renderTables(); }
}

// ---------------- approvals ----------------
function renderQueue() {
  const list = state.approvals.filter((a) => (state.tab === "pending" ? a.status === "pending" : a.status !== "pending"));
  $("queue").innerHTML = list.map((a) => {
    const o = a.order || {};
    const busy = state.busy.has(a.approval_id);
    const chips = [...new Set((a.triggers || []).map((t) => t.type))].map((t) =>
      `<span class="chip t-${esc(t)}">${esc(pretty(t))}</span>`).join("");
    return `
      <article class="qcard ${a.status !== "pending" ? "done" : ""}">
        <div class="qhead">
          <span class="qtitle">${esc(a.table_id)} · ${esc(a.order_id)}</span>
          <span class="qtotal">${jod(o.total_jod)} JOD</span>
        </div>
        <div>${chips} ${a.status !== "pending" ? `<span class="badge ${esc(a.status)}">${esc(a.status)}</span>` : ""}</div>
        ${(a.triggers || []).length ? `<ul class="qreasons">${a.triggers.map((t) => `<li>${esc(t.message)}</li>`).join("")}</ul>` : ""}
        <div class="qitems">${(o.items || []).map((i) => `${esc(i.name_en)} × ${esc(i.qty)}`).join(" · ")}
          ${o.discount_pct ? ` · discount ${Math.round(o.discount_pct * 100)}%` : ""}
          ${a.edits ? `<span class="chip">edited ×${esc(a.edits)}</span>` : ""}</div>
        ${a.status === "pending" && state.apEdit[a.approval_id] ? approvalEditor(a) : a.status === "pending" ? `
          <div class="qactions">
            <button class="btn approve" data-approve="${esc(a.approval_id)}" ${busy ? "disabled" : ""}
                    aria-label="Approve ${esc(a.order_id)}">Approve</button>
            <button class="btn ghost" data-ap-edit="${esc(a.approval_id)}" ${busy ? "disabled" : ""}
                    aria-label="Edit ${esc(a.order_id)}">Edit</button>
            <button class="btn reject" data-reject="${esc(a.approval_id)}" ${busy ? "disabled" : ""}
                    aria-label="Reject ${esc(a.order_id)}">Reject</button>
          </div>` : `<div class="tline">Decided ${esc(a.decided_at || "")}</div>`}
      </article>`;
  }).join("") || `<div class="empty">${state.tab === "pending" ? "ما في شي بانتظار موافقتك ✓" : "لسا ما في قرارات بالسجل"}</div>`;
}

// Manager edits a pending order: change quantities (0 removes), add an in-stock item, then Save.
state.apEdit = {};      // approval_id -> [{item_code, qty}]
function approvalEditor(a) {
  const lines = state.apEdit[a.approval_id];
  const byCode = Object.fromEntries(state.menu.map((m) => [m.item_code, m]));
  const used = new Set(lines.map((l) => l.item_code));
  const addable = state.menu.filter((m) => m.stock_qty > 0 && !used.has(m.item_code));
  return `<div class="apedit">
    ${lines.map((l, idx) => {
      const m = byCode[l.item_code] || {};
      return `<label class="apline">${esc(m.name_en || l.item_code)} <span class="muted">(${jod(m.price_jod)} · stock ${esc(m.stock_qty)})</span>
        <input type="number" min="0" max="50" value="${esc(l.qty)}" data-ap-qty="${esc(a.approval_id)}" data-idx="${idx}"
               aria-label="Quantity of ${esc(m.name_en || l.item_code)}"></label>`;
    }).join("")}
    <select data-ap-add="${esc(a.approval_id)}" aria-label="Add an item"><option value="">+ Add item…</option>
      ${addable.map((m) => `<option value="${esc(m.item_code)}">${esc(m.name_en)} · ${jod(m.price_jod)} (${esc(m.stock_qty)} left)</option>`).join("")}</select>
    <div class="qactions">
      <button class="btn approve small" data-ap-save="${esc(a.approval_id)}">Save changes</button>
      <button class="btn ghost small" data-ap-cancel="${esc(a.approval_id)}">Cancel</button>
    </div></div>`;
}

async function saveApprovalEdit(id) {
  state.busy.add(id);
  try {
    const updated = await Api.editApproval(id, state.apEdit[id], "edited from the dashboard");
    delete state.apEdit[id];
    state.approvals = state.approvals.map((a) => (a.approval_id === id ? updated : a));
    toast(`${updated.order_id} updated · ${jod(updated.order.total_jod)} JOD`);
    await loadAll();
  } catch (e) { toast(e.message, true); }
  finally { state.busy.delete(id); renderQueue(); }
}

async function decide(id, decision) {
  state.busy.add(id);
  renderQueue();
  try {
    const updated = await (decision === "approve" ? Api.approve(id) : Api.reject(id));
    state.approvals = state.approvals.map((a) => (a.approval_id === id ? updated : a));
    renderQueue(); renderStats();               // immediate UI update
    toast(`${updated.order_id} ${updated.status}`);
    await loadAll();                             // stock, tables and log change too
  } catch (e) {
    toast(e.message, true);
  } finally {
    state.busy.delete(id);
    renderQueue();
  }
}

// ---------------- vision ----------------
function renderVision() {
  const v = state.vision;
  if (!$("feed-label")) return;            // the old camera preview panel is not on this page
  if (!v) {
    $("feed-label").textContent = "VISION FEED UNAVAILABLE";
    $("feed-boxes").innerHTML = ""; $("vision-legend").innerHTML = "";
    $("feed-meta").textContent = ""; $("vision-json").textContent = "";
    return;
  }
  $("feed-label").textContent = `${(v.source || "live").toUpperCase()} · ${v.camera || "camera"}`;
  // Real camera frame behind the boxes, when the bridge sent one. Box coordinates are 0-1, so the
  // panel takes the frame's aspect ratio and the boxes line up with the picture.
  const img = $("feed-img");
  if (v.has_image) {
    const src = `/api/vision/frame.jpg?t=${encodeURIComponent(v.timestamp || "")}`;
    if (img.dataset.src !== src) { img.src = src; img.dataset.src = src; }
    img.hidden = false;
  } else { img.hidden = true; }
  if (v.frame?.width && v.frame?.height) $("feed").style.aspectRatio = `${v.frame.width} / ${v.frame.height}`;
  const dets = v.detections || [];
  const classes = [...new Set(dets.map((d) => d.class))];
  $("vision-legend").innerHTML = classes.map((c) => `
    <label><input type="checkbox" data-cls="${esc(c)}" ${state.hiddenClasses.has(c) ? "" : "checked"}>
      <i class="swatch" style="--c:${classColor(c)}"></i>${esc(c)} (${dets.filter((d) => d.class === c).length})</label>`).join("");
  $("feed-boxes").innerHTML = dets.filter((d) => !state.hiddenClasses.has(d.class)).map((d) => {
    const [x1, y1, x2, y2] = d.bbox;
    return `<div class="det" style="--c:${classColor(d.class)};left:${x1 * 100}%;top:${y1 * 100}%;
                width:${(x2 - x1) * 100}%;height:${(y2 - y1) * 100}%"
                title="${esc(d.class)} ${Math.round((d.conf || 0) * 100)}%">
              <span>${d.class === "table" && d.table_id ? esc(d.table_id) : esc(d.class)} ${Math.round((d.conf || 0) * 100)}%</span></div>`;
  }).join("");
  $("feed-meta").innerHTML = `<span>⏱ ${esc(v.timestamp || "—")}</span><span>🧠 ${esc(v.model || "—")}</span>
    <span>📐 ${esc(v.frame?.width || "?")}×${esc(v.frame?.height || "?")}</span><span>${dets.length} detections</span>`;
  $("vision-json").textContent = JSON.stringify(v, null, 2);
}

// ---------------- log ----------------
function renderLog() {
  $("log").innerHTML = state.audit.slice(0, 60).map((e) => {
    const { ts, event, ...rest } = e;
    const details = Object.entries(rest).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : v}`).join(" · ");
    return `<li><time>${esc((ts || "").slice(11, 19))}</time><div><code>${esc(event)}</code> ${esc(details)}</div></li>`;
  }).join("") || `<li class="empty">No activity yet.</li>`;
}

// ---------------- menu ----------------
function fillMenuFilters() {
  const cats = [...new Set(state.menu.map((m) => m.category_en).filter(Boolean))].sort();
  const allergens = [...new Set(state.menu.flatMap((m) => m.allergens || []))].sort();
  const keep = (sel, opts) => {
    const cur = sel.value;
    sel.innerHTML = sel.options[0].outerHTML + opts.map((o) => `<option>${esc(o)}</option>`).join("");
    sel.value = cur;
  };
  keep($("f-category"), cats);
  keep($("f-allergen"), allergens);
}

function renderMenu() {
  fillMenuFilters();
  const q = $("f-search").value.trim().toLowerCase();
  const cat = $("f-category").value, st = $("f-stock").value, noAll = $("f-allergen").value;
  const rows = state.menu.filter((m) =>
    (!q || `${m.item_code} ${m.name_en} ${m.name_ar}`.toLowerCase().includes(q)) &&
    (!cat || m.category_en === cat) && (!st || m.stock_status === st) &&
    (!noAll || !(m.allergens || []).includes(noAll)));
  $("menu-count").textContent = `${rows.length} of ${state.menu.length} items`;
  $("menu-body").innerHTML = rows.map((m) => {
    const ref = Math.max(m.reorder_level * 2, m.stock_qty, 1);
    const sb = { OK: "var(--ok)", LOW: "var(--warn)", OUT: "var(--bad)" }[m.stock_status];
    return `<tr>
      <td class="code">${esc(m.item_code)}</td>
      <td><b>${esc(m.name_en)}</b><span class="ar" lang="ar">${esc(m.name_ar)}</span></td>
      <td>${esc(m.category_en)}</td>
      <td>${esc(m.size)} · ${esc(m.temp)}</td>
      <td class="num">${jod(m.price_jod)}</td>
      <td>${esc(m.stock_qty)} <span class="muted">/ reorder ${esc(m.reorder_level)}</span>
        <div class="stockbar" style="--sb:${sb}"><i style="width:${Math.min(100, (m.stock_qty / ref) * 100)}%"></i></div></td>
      <td><span class="badge ${esc(m.stock_status)}">${esc(m.stock_status)}</span></td>
      <td>${(m.allergens || []).map((a) => `<span class="chip allergen">${esc(a)}</span>`).join("") || '<span class="muted">—</span>'}</td>
      <td>${(m.dietary_tags || []).map((a) => `<span class="chip diet">${esc(a)}</span>`).join("")}</td>
      <td>${esc(m.caffeine)}</td>
      <td>${esc(m.age_group)}</td>
    </tr>`;
  }).join("") || `<tr><td colspan="11" class="empty">No items match.</td></tr>`;
}

// ---------------- events ----------------
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const d = b.dataset;
  if (d.pick) { state.selected = d.pick; return renderFloor(); }
  if (d.apEdit) {
    const a = state.approvals.find((x) => x.approval_id === d.apEdit);
    state.apEdit[d.apEdit] = (a?.order?.items || []).map((i) => ({ item_code: i.item_code, qty: i.qty }));
    return renderQueue();
  }
  if (d.apCancel) { delete state.apEdit[d.apCancel]; return renderQueue(); }
  if (d.apSave) return saveApprovalEdit(d.apSave);
  if (d.poEdit) {
    const p = (state.pos || []).find((x) => x.po_id === d.poEdit);
    state.poEdit[d.poEdit] = Object.fromEntries((p?.items || []).map((i) => [i.item_code, i.qty]));
    return renderPOs();
  }
  if (d.poCancel) { delete state.poEdit[d.poCancel]; return renderPOs(); }
  if (d.poSave) {
    const items = Object.entries(state.poEdit[d.poSave] || {}).map(([item_code, qty]) => ({ item_code, qty: Number(qty) || 0 }));
    return poAction(d.poSave, () => Api.poEdit(d.poSave, items, "edited by the manager"), `${d.poSave} updated`);
  }
  if (d.poApprove) return poAction(d.poApprove, () => Api.poApprove(d.poApprove), `${d.poApprove} sent to the supplier`);
  if (d.poReject) return poAction(d.poReject, () => Api.poReject(d.poReject), `${d.poReject} rejected`);
  if (d.poReceive) return poAction(d.poReceive, () => Api.poReceive(d.poReceive), `${d.poReceive} received · stock updated`);
  if (b.id === "po-draft-btn") return poAction("draft", () => Api.poDraft(), "Draft created for the low items");
  if (d.lostReturn) {
    return Api.lostReturned(d.lostReturn).then(() => { toast("Marked as returned"); loadAll(); })
      .catch((e) => toast(e.message, true));
  }
  if (b.dataset.alertDone) alertDone(b.dataset.alertDone);
  else if (b.dataset.approve) decide(b.dataset.approve, "approve");
  else if (b.dataset.reject) decide(b.dataset.reject, "reject");
  else if (b.dataset.clean) changeTableState(b.dataset.clean, "Clean");
  else if (b.dataset.gotoPending) {
    document.querySelector('.tab[data-tab="pending"]')?.click();
    $("queue")?.scrollIntoView({ behavior: "smooth", block: "center" });
  } else if (b.dataset.tab) {
    state.tab = b.dataset.tab;
    document.querySelectorAll(".tab").forEach((t) => {
      t.classList.toggle("active", t === b); t.setAttribute("aria-selected", t === b);
    });
    renderQueue();
  } else if (b.id === "refresh-btn") loadAll();
});
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.dataset.apQty) {
    state.apEdit[el.dataset.apQty][Number(el.dataset.idx)].qty = Math.max(0, Number(el.value) || 0);
    return;
  }
  if (el.dataset.apAdd) {
    if (el.value) state.apEdit[el.dataset.apAdd].push({ item_code: el.value, qty: 1 });
    return renderQueue();
  }
  if (el.dataset.poQty) {
    state.poEdit[el.dataset.poQty][el.dataset.code] = Math.max(0, Number(el.value) || 0);
    return;
  }
  if (el.id === "inv-filter") return renderInventory();
  if (el.id === "dec-filter") return renderDecisions();
  if (el.dataset.table) changeTableState(el.dataset.table, el.value);
  else if (el.dataset.cls) {
    el.checked ? state.hiddenClasses.delete(el.dataset.cls) : state.hiddenClasses.add(el.dataset.cls);
    renderVision();
  } else if (["f-category", "f-stock", "f-allergen"].includes(el.id)) renderMenu();
});
$("f-search").addEventListener("input", renderMenu);
document.addEventListener("input", (e) => {      // keep typed quantities if a live refresh redraws the editor
  const el = e.target;
  if (el.dataset.apQty) state.apEdit[el.dataset.apQty][Number(el.dataset.idx)].qty = Math.max(0, Number(el.value) || 0);
  else if (el.dataset.poQty) state.poEdit[el.dataset.poQty][el.dataset.code] = Math.max(0, Number(el.value) || 0);
});

// ---------------- cashier agent ----------------
function traceLine(t) {
  const args = Object.entries(t.input || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  let out = "";
  if (!t.ok) out = ` → ${t.output}`;
  else if (t.tool === "submit_order") out = ` → ${t.output.order.order_id} · ${pretty(t.output.status)}`;
  return `<li class="${t.ok ? "" : "err"}"><code>${esc(t.tool)}</code>(${esc(args)})${esc(out)}</li>`;
}

function renderAgentResult(r) {
  const s = r.submitted;
  let badge = `<span class="chip">no order submitted</span>`;
  if (s) {
    const pending = s.status === "pending_approval";
    badge = `<span class="chip ${pending ? "warn" : "ok"}">${esc(s.order.order_id)} · ${s.order.table_id} · ` +
      `${jod(s.order.total)} JOD · ${pending ? "waiting for human approval" : "auto-approved"}</span>` +
      (s.triggers || []).map((t) => `<span class="chip t-${esc(t.type)}" title="${esc(t.message)}">${esc(pretty(t.type))}</span>`).join("");
  }
  const u = r.usage || {};
  $("agent-result").innerHTML = `
    <div class="agent-reply" dir="auto">${esc(r.reply || "(no reply)")}</div>
    <div class="agent-meta">${badge}</div>
    <details open><summary class="muted">Agent steps (${r.trace.length} tool calls)</summary>
      <ol class="trace">${r.trace.map(traceLine).join("") || "<li class='muted'>no tools used</li>"}</ol></details>
    <div class="agent-meta">model: ${esc(r.model)} · tokens in ${u.input_tokens + u.cache_read_input_tokens + u.cache_creation_input_tokens}
      / out ${u.output_tokens} · est. cost $${Number(r.estimated_cost_usd).toFixed(4)}</div>`;
}

async function sendToAgent(e) {
  e.preventDefault();
  const text = $("agent-text").value.trim();
  if (!text) return toast("Type an order first", true);
  $("agent-send").disabled = true; $("agent-busy").hidden = false;
  try {
    renderAgentResult(await Api.agentOrder(text));
    await loadAll();
  } catch (err) {
    $("agent-result").innerHTML = `<div class="agent-error">${esc(err.message)}</div>`;
  } finally {
    $("agent-send").disabled = false; $("agent-busy").hidden = true;
  }
}

$("agent-form").addEventListener("submit", sendToAgent);
document.querySelectorAll(".example").forEach((b) =>
  b.addEventListener("click", () => { $("agent-text").value = b.dataset.example; $("agent-text").focus(); }));
Api.agentStatus().then((s) => {
  $("agent-pill").textContent = `${s.model} · ${s.credentials ? "ready" : "no API credentials"}`;
  $("agent-pill").classList.toggle("bad", !s.credentials);
}).catch(() => ($("agent-pill").textContent = "agent offline"));

// ---------------- live channel (Judges panel / Unity simulation) ----------------
function setSimPill(s) {
  const p = $("sim-pill");
  if (!s) { p.textContent = "sim: live link down"; p.dataset.mode = "off"; return; }
  p.textContent = s.unity_connected ? `● Unity connected (${s.unity_clients})` : "● Demo mode (no Unity)";
  p.dataset.mode = s.unity_connected ? "unity" : "demo";
}

function setDayPill(d) {
  const p = $("day-pill");
  const on = d && ["running", "paused"].includes(d.status);
  if (d && d.clock && on) { const [hh, mm] = String(d.clock).split(":").map(Number); state.simMin = hh * 60 + mm; }
  else if (d) state.simMin = null;
  const was = state.closed;
  state.closed = !!d && !on;                 // the floor map goes dark with the lamps when the café is closed
  if (was !== state.closed && state.tables) { try { renderFloor(); } catch { /* panel not on page */ } }
  p.hidden = !on && d?.status !== "finished";
  if (p.hidden) return;
  p.textContent = d.status === "finished" ? `🌙 الكافيه مسكّر` :
    `${d.status === "paused" ? "⏸" : "🕐"} ${d.weekday_ar || ""} ${d.clock}`;
}

let liveTimer = null;
function liveRefresh() {
  // live events can arrive every second on a busy floor: gather them into one reload, at most every LOAD_GAP_MS
  if (liveTimer) return;
  liveTimer = setTimeout(function run() {
    if (state.busy.size) { liveTimer = setTimeout(run, 500); return; }
    liveTimer = null;
    loadAll();
  }, Math.max(400, lastLoad + LOAD_GAP_MS - Date.now()));
}

function flashTable(id) {
  if (!id) return;
  state.flash.add(id);
  renderFloor();
  document.querySelector(`.tcard[data-tid="${CSS.escape(id)}"]`)?.classList.add("flash");
  setTimeout(() => {
    state.flash.delete(id);
    renderFloor();
    document.querySelector(`.tcard[data-tid="${CSS.escape(id)}"]`)?.classList.remove("flash");
  }, 4000);
}

Live.on((m) => {
  if (m.type === "status") setSimPill(m);
  else if (m.type === "socket" && !m.open) setSimPill(null);
  else if (m.type === "refresh") liveRefresh();
  else if (m.type === "kpis") { state.kpis = m; renderKpis(); }
  else if (m.type === "table_state") flashTable(m.table_id);
  else if (m.type === "inventory_low") toast(`Stock ${m.status}: ${m.name} (${m.stock_qty} left)`, m.status === "OUT");
  else if (m.type === "item_unattended") toast(`Left behind on ${m.table_id}: ${m.object}`);
  else if (m.type === "call_staff") { toast(`🙋 ${m.table_id} is calling the waiter`); flashTable(m.table_id); }
  else if (m.type === "bill_requested") { toast(`🧾 ${m.table_id} asked for the bill`); flashTable(m.table_id); }
  else if (m.type === "day_status") setDayPill(m);
  else if (m.type === "approval_update") { toast(m.what === "released" ? `✅ ${m.table}: قعد زبون، الوكيل مشّى الطلب` : `⌛ ${m.table}: الطلب المعلّق انتهى (الطاولة فاضية)`); liveRefresh(); }
  else if (m.type === "supplier_delay") toast(`🚚 ${m.po_id}: supplier is late (${m.late_by || ""}) · new ETA ${m.eta}`, true);
  else if (m.type === "purchase_order" && m.action === "drafted") toast(`📦 ${m.po_id} drafted by the ${m.by}: waiting for your approval`);
  else if (m.type === "purchase_order" && m.action === "delivered") toast(`🚚 ${m.po_id} delivered · stock updated`);
  else if (m.type === "item_event" && m.status === "stored") toast(`👜 ${m.object} from ${m.table_id} moved to lost & found`);
  else if (m.type === "agent_decision") {
    state.decisions = [m, ...(state.decisions || [])].slice(0, 200);
    renderDecisions();
  }
  else if (m.type === "scenario_started") toast(`${m.icon || "🎬"} Scenario: ${m.title_ar}${m.command.table ? " · " + m.command.table : ""} (${m.mode})`);
  else if (m.type === "reaction") {
    toast(`${SOURCE_AR[m.source] || "🎮 Unity"} · ${m.title_ar}`, m.kind === "error");
    flashTable(m.table);
  }
});

// where an event came from (never "Demo" for a real camera / agent / Unity event)
const SOURCE_AR = { unity: "🎮 Unity", guest: "📱 زبون", agent: "🤖 الوكيل", camera: "📷 الكاميرا", day: "☀️ اليوم", host: "🛎️ الاستقبال",
  staff: "👥 الموظفين", judge: "🎬 سيناريو", supplier: "🚚 المورّد", door: "🚪 الباب", demo: "🧪 تجربة" };

// ---------------- start ----------------
Api.health().then((h) => ($("source-pill").textContent = `source: ${h.source}`)).catch(() =>
  ($("source-pill").textContent = "API offline"));
loadAll();
setInterval(() => {
  // skip background refresh while the user is mid-action or the tab is hidden
  if (!document.hidden && !state.busy.size && !document.activeElement?.matches("select, input")
      && Date.now() - lastLoad >= LOAD_GAP_MS) loadAll();
}, REFRESH_MS);
