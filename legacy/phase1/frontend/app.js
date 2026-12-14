// Smart Café OS dashboard UI. All data goes through Api (api.js).
const REFRESH_MS = 5000;
const state = { tables: [], approvals: [], menu: [], vision: null, audit: [], tab: "pending",
                hiddenClasses: new Set(), busy: new Set() };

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
async function loadAll() {
  const results = await Promise.allSettled([
    Api.tables(), Api.approvals(), Api.menu(), Api.vision(), Api.audit(),
  ]);
  const [tables, approvals, menu, vision, audit] = results;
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
  renderStats();
  renderTables();
  renderQueue();
  renderVision();
  renderLog();
  renderMenu();
}

// ---------------- stats ----------------
function renderStats() {
  $("stat-occupied").textContent = `${state.tables.filter((t) => t.occupied).length} / ${state.tables.length}`;
  $("stat-pending").textContent = state.approvals.filter((a) => a.status === "pending").length;
  $("stat-alerts").textContent = state.tables.filter((t) => ALERT_STATES.has(t.state)).length;
  const low = state.menu.filter((m) => m.stock_status === "LOW").length;
  const out = state.menu.filter((m) => m.stock_status === "OUT").length;
  $("stat-stock").textContent = `${low} / ${out}`;
}

// ---------------- tables ----------------
function renderTables() {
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
    if (t.pending_approvals?.length) notices.push(`Awaiting approval (${t.pending_approvals.length})`);
    const options = TABLE_STATES.map((s) => `<option ${s === t.state ? "selected" : ""}>${esc(s)}</option>`).join("");
    return `
      <article class="tcard ${ALERT_STATES.has(t.state) ? "alert" : ""}" style="--led:${esc(led.hex || "#9ca3af")}"
               aria-label="Table ${esc(t.table_id)}, ${esc(t.state)}">
        <div class="thead">
          <span class="tid">${esc(t.table_id)}</span>
          <span class="tstate"><i class="led ${led.blink ? "blink" : ""}" title="LED ${esc(led.color)}"></i>
            ${esc(t.state)}</span>
        </div>
        <div class="tline">${t.occupied ? "🟢 Occupied" : "⚪ Empty"} · <b>${t.guests ?? "?"}</b> guests · <b>${esc(t.seats)}</b> seats · LED <b>${esc(led.color || "off")}</b></div>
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
          ${o.discount_pct ? ` · discount ${Math.round(o.discount_pct * 100)}%` : ""}</div>
        ${a.status === "pending" ? `
          <div class="qactions">
            <button class="btn approve" data-approve="${esc(a.approval_id)}" ${busy ? "disabled" : ""}
                    aria-label="Approve ${esc(a.order_id)}">Approve</button>
            <button class="btn reject" data-reject="${esc(a.approval_id)}" ${busy ? "disabled" : ""}
                    aria-label="Reject ${esc(a.order_id)}">Reject</button>
          </div>` : `<div class="tline">Decided ${esc(a.decided_at || "")}</div>`}
      </article>`;
  }).join("") || `<div class="empty">${state.tab === "pending" ? "Nothing waiting for approval ✓" : "No decisions yet."}</div>`;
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
  if (!v) {
    $("feed-label").textContent = "VISION FEED UNAVAILABLE";
    $("feed-boxes").innerHTML = ""; $("vision-legend").innerHTML = "";
    $("feed-meta").textContent = ""; $("vision-json").textContent = "";
    return;
  }
  $("feed-label").textContent = `${(v.source || "live").toUpperCase()} · ${v.camera || "camera"}`;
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
  if (b.dataset.approve) decide(b.dataset.approve, "approve");
  else if (b.dataset.reject) decide(b.dataset.reject, "reject");
  else if (b.dataset.clean) changeTableState(b.dataset.clean, "Clean");
  else if (b.dataset.tab) {
    state.tab = b.dataset.tab;
    document.querySelectorAll(".tab").forEach((t) => {
      t.classList.toggle("active", t === b); t.setAttribute("aria-selected", t === b);
    });
    renderQueue();
  } else if (b.id === "refresh-btn") loadAll();
});
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.dataset.table) changeTableState(el.dataset.table, el.value);
  else if (el.dataset.cls) {
    el.checked ? state.hiddenClasses.delete(el.dataset.cls) : state.hiddenClasses.add(el.dataset.cls);
    renderVision();
  } else if (["f-category", "f-stock", "f-allergen"].includes(el.id)) renderMenu();
});
$("f-search").addEventListener("input", renderMenu);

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

// ---------------- start ----------------
Api.health().then((h) => ($("source-pill").textContent = `source: ${h.source}`)).catch(() =>
  ($("source-pill").textContent = "API offline"));
loadAll();
setInterval(() => {
  // skip background refresh while the user is mid-action or the tab is hidden
  if (!document.hidden && !state.busy.size && !document.activeElement?.matches("select, input")) loadAll();
}, REFRESH_MS);
