// Cashier pickup board: orders grouped by table, prep-status buttons, inline approval, table QR codes.
{
  const POLL_MS = 3000;
  const KEY = new URLSearchParams(location.search).get("key") || "";
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const jod = (n) => (Number(n) || 0).toFixed(2) + " د.أ";
  const hhmm = (iso) => String(iso || "").slice(11, 16);

  const PREP = { new: "طلب جديد", preparing: "قيد التحضير", almost_ready: "قرب يجهز", ready: "جاهز للاستلام", picked_up: "تم الاستلام" };
  const BUTTONS = ["preparing", "almost_ready", "ready", "picked_up"];
  const SOURCE = { qr: "طاولة (NFC)", agent: "الوكيل الذكي", cashier: "الكاشير" };

  let orders = [], tables = [], seen = null, busy = false, audio = null, holds = {};

  function toast(msg, isError = false) {
    const t = $("toast"); t.textContent = msg; t.className = "toast show" + (isError ? " error" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => (t.className = "toast"), 3200);
  }
  function ding() {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const o = audio.createOscillator(), g = audio.createGain(), t0 = audio.currentTime;
      o.frequency.value = 660; g.gain.setValueAtTime(0.0001, t0);
      g.gain.exponentialRampToValueAtTime(0.25, t0 + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.4);
      o.connect(g).connect(audio.destination); o.start(t0); o.stop(t0 + 0.45);
    } catch { /* sound is a bonus */ }
  }

  function renderCounts() {
    const c = { new: 0, preparing: 0, almost_ready: 0, ready: 0 }, pending = orders.filter((o) => o.status === "pending").length;
    for (const o of orders) if (o.status === "approved" && o.prep_status in c) c[o.prep_status]++;
    $("counts").innerHTML = [[pending, "بانتظار الموافقة"], [c.new, "جديد"], [c.preparing, "قيد التحضير"],
      [c.almost_ready, "قرب يجهز"], [c.ready, "جاهز للاستلام"]].map(([v, l]) => `<div><b>${v}</b><span>${l}</span></div>`).join("");
  }

  function card(o, fresh) {
    const approved = o.status === "approved";
    let state = `<span class="ostat">${PREP[o.prep_status] || o.prep_status}</span>`;
    if (o.status === "pending") state = `<span class="ostat" style="color:var(--warn)">بانتظار الموافقة</span>`;
    if (o.status === "rejected") state = `<span class="ostat" style="color:var(--bad)">مرفوض</span>`;
    const approve = o.status === "pending" && o.approval_id
      ? `<div class="abtns"><button type="button" data-ok="${esc(o.approval_id)}">موافقة</button><button type="button" class="rej" data-no="${esc(o.approval_id)}">رفض</button></div>` : "";
    const btns = o.status === "rejected" ? "" : `<div class="pbtns">${BUTTONS.map((s) =>
      `<button type="button" class="b-${s}" data-prep="${s}" data-id="${esc(o.order_id)}" aria-pressed="${o.prep_status === s}" ${approved ? "" : "disabled title='وافق على الطلب أولاً'"}>${PREP[s]}</button>`).join("")}</div>`;
    return `<article class="ocard s-${esc(o.prep_status)} ${fresh ? "fresh" : ""}">
      <div class="ohead"><span class="no num">#${esc(o.pickup_no)}</span>
        <span><span class="src ${o.source === "qr" ? "qr" : ""}">${SOURCE[o.source] || esc(o.source)}</span> <span class="muted num">${hhmm(o.created_at)}</span></span></div>
      <div class="muted" style="font-size:13px">${esc(o.order_id)} · ${state}</div>
      <ul class="olines">${o.items.map((l) => `<li><span>${esc(l.name_ar || l.name_en)}</span><span class="num">× ${l.qty}</span></li>`).join("")}</ul>
      ${o.note ? `<div class="muted" style="font-size:13px">ملاحظة: ${esc(o.note)}</div>` : ""}
      ${holds[o.order_id] ? `<div class="notice" style="font-size:13px;margin:8px 0">${esc(holds[o.order_id])}</div>` : ""}<div class="row" style="justify-content:space-between"><b class="num">${jod(o.total_jod)}</b>
        ${approved && o.prep_status !== "picked_up" ? `<button type="button" class="ghost" data-buzz="${esc(o.order_id)}">📳 رنّ البيجر</button>` : ""}</div>
      ${approve}${btns}</article>`;
  }

  function render() {
    renderCounts();
    const only = $("f-table").value;
    const ids = (only ? [only] : tables);
    const fresh = new Set(seen ? orders.filter((o) => !seen.has(o.order_id)).map((o) => o.order_id) : []);
    $("board").innerHTML = ids.map((t) => {
      const list = orders.filter((o) => o.table_id === t);
      if (!list.length && !only) return "";
      return `<section class="tcol"><h2>${esc(t)} <small>${list.length ? list.length + " طلب" : ""}</small></h2>
        ${list.map((o) => card(o, fresh.has(o.order_id))).join("") || `<p class="empty">ما في طلبات لهالطاولة.</p>`}</section>`;
    }).join("") || `<p class="muted">ما في طلبات مفتوحة هلأ. أول ما زبون يطلب من طاولته بيطلع هون.</p>`;
    if (fresh.size && [...fresh].some((id) => orders.find((o) => o.order_id === id)?.source === "qr")) { ding(); toast("وصل طلب جديد من طاولة"); }
    seen = new Set(orders.map((o) => o.order_id));
  }

  async function load() {
    if (busy) return;
    try {
      let pending;
      [orders, pending] = await Promise.all([Api.orders($("f-done").checked), Api.approvals("pending")]);
      holds = Object.fromEntries(pending.filter((a) => a.triggers.some((t) => t.type === "empty_table"))
        .map((a) => [a.order_id, "⚠️ الكاميرا ما بتشوف حدا على الطاولة. تأكد من وجود الزبون قبل الموافقة."]));
      render();
      $("updated").textContent = "آخر تحديث " + new Date().toTimeString().slice(0, 5);
    } catch (e) { $("updated").textContent = "ما في اتصال بالسيرفر"; }
  }

  async function act(fn, okMsg) {
    busy = true;
    try { await fn(); toast(okMsg); }
    catch (e) { toast(e.message, true); }
    finally { busy = false; await load(); }
  }

  // The links to write on the NFC tags (the QR under each is the same link, as a fallback).
  async function renderTags() {
    try {
      const r = await Api.nfcTags(KEY);
      const q = KEY ? `?key=${encodeURIComponent(KEY)}` : "";
      $("qrgrid").innerHTML = r.tags.map((t) => `<div class="qrcard"><b>${esc(t.table_id)}</b>
        <img src="/api/qr/${esc(t.table_id)}.svg${q}" alt="رمز QR احتياطي لطاولة ${esc(t.table_id)}">
        <a href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.url)}</a>
        <button type="button" class="ghost copy" data-copy="${esc(t.url)}">انسخ رابط البطاقة</button>
        ${r.demo ? `<a class="ghost copy" style="display:block;padding:10px" href="/nfc/demo/${esc(t.table_id)}" target="_blank" rel="noopener">📶 حاكي لمسة</a>` : ""}</div>`).join("");
    } catch (e) { $("qrgrid").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
  }

  async function boot() {
    try {
      const m = await Api.qrMenu();
      tables = m.tables;
      $("f-table").innerHTML += tables.map((t) => `<option>${esc(t)}</option>`).join("");
      await renderTags();
    } catch { tables = Array.from({ length: 14 }, (_, i) => "T" + (i + 1)); }
    const staff = [["cashier", "/cashier", "الكاشير"], ["board", "/board", "شاشة الطلبات"],
                   ["report", "/report", "تقرير اليوم"], ["dashboard", "/", "لوحة التحكم"]];
    $("staffgrid").innerHTML = staff.map(([k, path, label]) => {
      const url = location.origin + path;
      return `<div class="qrcard"><b style="font-family:inherit;font-size:20px">${label}</b><img src="/api/qr/page/${k}.svg" alt="رمز QR لصفحة ${label}"><a href="${url}" target="_blank" rel="noopener">${esc(url)}</a></div>`;
    }).join("");
    await load();
    setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
  }

  document.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.prep) act(() => Api.setPrep(b.dataset.id, b.dataset.prep), `${b.dataset.id}: ${PREP[b.dataset.prep]}`);
    else if (b.dataset.buzz) act(() => Api.buzz(b.dataset.buzz), "رنّ البيجر 📳");
    else if (b.dataset.copy) navigator.clipboard?.writeText(b.dataset.copy).then(() => toast("انتسخ الرابط"), () => toast("ما زبط النسخ", true));
    else if (b.dataset.ok) act(() => Api.approve(b.dataset.ok), "تمت الموافقة");
    else if (b.dataset.no) act(() => Api.reject(b.dataset.no), "تم الرفض");
    else if (b.id === "toggle-qr") $("qr-section").hidden = !$("qr-section").hidden;
    else if (b.id === "print-qr") { document.body.classList.add("print-qr"); window.print(); document.body.classList.remove("print-qr"); }
  });
  $("f-table").addEventListener("change", render);
  $("f-done").addEventListener("change", load);
  boot();
}
