// Guest ordering from a table QR: /order?table=T3
// Menu -> cart -> confirm -> pickup number -> live status with an alert when it is almost ready.
{
  const POLL_MS = 3000;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const jod = (n) => (Number(n) || 0).toFixed(2) + " د.أ";
  const TABLE = (new URLSearchParams(location.search).get("table") || "").trim().toUpperCase();
  const KEY = `smartcafe_order_${TABLE}`;

  const STEPS = [
    ["new", "استلمنا طلبك"],
    ["preparing", "قيد التحضير"],
    ["almost_ready", "قرب يجهز"],
    ["ready", "جاهز للاستلام"],
    ["picked_up", "تم الاستلام"],
  ];
  const ALLERGEN_AR = { "Milk": "حليب", "Gluten": "جلوتين", "Eggs": "بيض", "Soy": "صويا", "Tree nuts": "مكسرات",
    "Peanuts": "فول سوداني", "Sesame": "سمسم", "Fish": "سمك", "Shellfish": "مأكولات بحرية", "Mustard": "خردل" };
  const arAllergen = (a) => ALLERGEN_AR[a] || a;

  let menu = [], cart = new Map(), current = null, pollTimer = null, lastStatus = null, audio = null;

  // ---------- small helpers ----------
  const store = {
    get() { try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch { return null; } },
    set(v) { try { v ? localStorage.setItem(KEY, JSON.stringify(v)) : localStorage.removeItem(KEY); } catch { /* private mode */ } },
  };
  function toast(msg, isError = false) {
    const t = $("toast"); t.textContent = msg; t.className = "toast show" + (isError ? " error" : "");
    clearTimeout(toast.h); toast.h = setTimeout(() => (t.className = "toast"), 3500);
  }
  function show(view) {
    for (const v of ["v-error", "v-menu", "v-track"]) $(v).hidden = v !== view;
    $("cartbar").hidden = view !== "v-menu" || !cart.size;
  }
  function beep(times = 2) {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      audio.resume();
      for (let i = 0; i < times; i++) {
        const o = audio.createOscillator(), g = audio.createGain(), t0 = audio.currentTime + i * 0.35;
        o.frequency.value = 880; o.type = "sine";
        g.gain.setValueAtTime(0.0001, t0); g.gain.exponentialRampToValueAtTime(0.35, t0 + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.28);
        o.connect(g).connect(audio.destination); o.start(t0); o.stop(t0 + 0.3);
      }
    } catch { /* no audio: the visual alert is enough */ }
  }

  // ---------- menu ----------
  function cartTotals() {
    let n = 0, total = 0;
    for (const [code, qty] of cart) { const m = menu.find((x) => x.item_code === code); n += qty; total += (m?.price_jod || 0) * qty; }
    return { n, total };
  }
  function renderCartBar() {
    const { n, total } = cartTotals();
    $("c-count").textContent = n === 1 ? "صنف واحد" : `${n} أصناف`;
    $("c-total").textContent = jod(total);
    $("cartbar").hidden = !n || !$("v-track").hidden || !$("v-error").hidden;
  }
  function stepper(code, qty) {
    return qty
      ? `<div class="stepper" role="group" aria-label="الكمية"><button type="button" data-dec="${esc(code)}" aria-label="أقل">−</button><span class="num">${qty}</span><button type="button" data-inc="${esc(code)}" aria-label="أكثر">+</button></div>`
      : `<button class="add" type="button" data-inc="${esc(code)}">أضف</button>`;
  }
  function renderMenu(filter = "") {
    const groups = new Map();
    for (const m of menu) {
      const cat = m.category_ar || m.category_en || "أخرى";
      if (filter && cat !== filter) continue;
      if (!groups.has(cat)) groups.set(cat, []);
      groups.get(cat).push(m);
    }
    $("items").innerHTML = [...groups].map(([cat, items]) => `<h2 class="catname">${esc(cat)}</h2>` + items.map((m) => {
      const out = m.stock_status === "OUT";
      const tags = [
        ...(m.allergens || []).map((a) => `<span class="tag al">${esc(arAllergen(a))}</span>`),
        m.caffeine === "Yes" ? `<span class="tag">فيه كافيين</span>` : "",
        out ? `<span class="tag out">نفد حالياً</span>` : "",
      ].join("");
      return `<div class="item"><div>
          <h3>${esc(m.name_ar || m.name_en)}</h3><div class="en">${esc(m.name_en)}${m.size && m.size !== "Std" ? " · " + esc(m.size) : ""}</div>
          <div class="price num">${jod(m.price_jod)}</div><div class="tags">${tags}</div></div>
        <div>${out ? "" : stepper(m.item_code, cart.get(m.item_code) || 0)}</div></div>`;
    }).join("")).join("") || `<p class="muted">ما في أصناف بهالقسم.</p>`;
  }
  function renderCats() {
    const cats = [...new Set(menu.map((m) => m.category_ar || m.category_en || "أخرى"))];
    $("cats").innerHTML = `<button type="button" class="on" data-cat="">الكل</button>` +
      cats.map((c) => `<button type="button" data-cat="${esc(c)}">${esc(c)}</button>`).join("");
  }
  function changeQty(code, delta) {
    const q = Math.max(0, Math.min(20, (cart.get(code) || 0) + delta));
    q ? cart.set(code, q) : cart.delete(code);
    const active = document.querySelector("#cats .on")?.dataset.cat || "";
    renderMenu(active); renderCartBar();
    if (!$("sheet").hidden) renderSheet();
  }

  // ---------- review + confirm ----------
  function renderSheet() {
    const lines = [...cart].map(([code, qty]) => ({ m: menu.find((x) => x.item_code === code), qty }));
    $("s-table").textContent = TABLE;
    $("s-lines").innerHTML = lines.map(({ m, qty }) => `<tr><td>${esc(m.name_ar || m.name_en)}</td>
      <td>${stepper(m.item_code, qty)}</td><td class="num">${jod(m.price_jod * qty)}</td></tr>`).join("");
    $("s-total").textContent = jod(cartTotals().total);
    if (!$("s-allergies").children.length) {
      const all = [...new Set(menu.flatMap((m) => m.allergens || []))].sort();
      $("s-allergies").innerHTML = all.map((a) => `<label><input type="checkbox" value="${esc(a)}">${esc(arAllergen(a))}</label>`).join("");
    }
    if (!cart.size) closeSheet();
  }
  function openSheet() { renderSheet(); $("s-err").innerHTML = ""; $("sheet").hidden = false; $("confirm").focus(); }
  function closeSheet() { $("sheet").hidden = true; }

  async function confirmOrder() {
    beep(0);   // unlock audio on this tap so the later alert can sound
    const body = {
      table_id: TABLE,
      items: [...cart].map(([item_code, qty]) => ({ item_code, qty })),
      allergies: [...$("s-allergies").querySelectorAll("input:checked")].map((i) => i.value),
      note: $("s-note").value.trim(),
    };
    $("confirm").disabled = true;
    try {
      const res = await Api.qrOrder(body);
      current = { order_id: res.order.order_id, token: res.token };
      store.set(current);
      cart.clear(); closeSheet();
      lastStatus = null;
      renderTrack(res.order);
      startPolling();
    } catch (e) {
      $("s-err").innerHTML = `<div class="err">ما قدرنا نبعت الطلب: ${esc(e.message)}</div>`;
    } finally { $("confirm").disabled = false; }
  }

  // ---------- tracking ----------
  function renderTrack(o) {
    show("v-track");
    $("title").textContent = "طلبك";
    $("t-no").textContent = "#" + o.pickup_no;
    $("t-meta").textContent = `${o.order_id} · طاولة ${o.table_id}`;
    $("t-lines").innerHTML = o.items.map((l) => `<tr><td>${esc(l.name_ar || l.name_en)}</td><td class="num">× ${l.qty}</td><td class="num">${jod(l.line_total_jod)}</td></tr>`).join("");
    $("t-total").textContent = jod(o.total_jod);

    const idx = STEPS.findIndex(([k]) => k === o.prep_status);
    $("t-steps").innerHTML = STEPS.map(([, label], i) => `<li class="${i < idx ? "done" : i === idx ? "now" : ""}">${label}</li>`).join("");

    let notice = "";
    if (o.status === "pending") notice = `<div class="notice">طلبك بانتظار تأكيد الكاشير (بسبب الحساسية أو المبلغ أو المخزون). رح يبلّش التحضير أول ما يتأكد.</div>`;
    else if (o.status === "rejected") notice = `<div class="notice bad">نعتذر، الطلب ما انقبل. تفضّل راجع الكاشير.</div>`;
    else if (o.prep_status === "picked_up") notice = `<div class="notice ok">تم استلام الطلب. صحتين وعافية!</div>`;
    $("t-notice").innerHTML = notice;

    if (lastStatus !== null && o.prep_status !== lastStatus && (o.prep_status === "almost_ready" || o.prep_status === "ready")) showAlert(o);
    else if (lastStatus === null && (o.prep_status === "almost_ready" || o.prep_status === "ready") && current?.alerted !== o.prep_status) showAlert(o);
    lastStatus = o.prep_status;
    if (o.prep_status === "picked_up" || o.status === "rejected") stopPolling();
  }
  function showAlert(o) {
    const ready = o.prep_status === "ready";
    $("alert").className = "alert" + (ready ? " ready" : "");
    $("a-big").textContent = ready ? "طلبك جاهز!" : "طلبك قرب يجهز";
    $("a-sub").textContent = ready ? "تفضّل استلمه من عند الكاشير." : "تقدر تتوجه للكاشير هلأ عشان تستلمه.";
    $("a-no").textContent = "#" + o.pickup_no;
    $("alert").hidden = false; $("a-ok").focus();
    if (navigator.vibrate) navigator.vibrate(ready ? [300, 120, 300, 120, 500] : [250, 120, 250]);
    beep(ready ? 3 : 2);
    flashTitle(ready ? "طلبك جاهز!" : "طلبك قرب يجهز");
    if (current) { current.alerted = o.prep_status; store.set(current); }
  }
  function flashTitle(text) {
    clearInterval(flashTitle.h);
    const base = document.title; let on = false;
    flashTitle.h = setInterval(() => { document.title = (on = !on) ? `(!) ${text}` : base; }, 900);
    flashTitle.stop = () => { clearInterval(flashTitle.h); document.title = base; };
  }
  async function poll() {
    if (!current) return;
    try { renderTrack(await Api.qrStatus(current.order_id, current.token)); }
    catch (e) {
      if (/not found/i.test(e.message)) { store.set(null); current = null; stopPolling(); toast("الطلب القديم ما عاد موجود. اطلب من جديد."); startMenu(); }
    }
  }
  function startPolling() { stopPolling(); pollTimer = setInterval(poll, POLL_MS); }
  function stopPolling() { clearInterval(pollTimer); pollTimer = null; }

  // ---------- start ----------
  function startMenu() {
    $("title").textContent = "اطلب من طاولتك";
    show("v-menu"); renderMenu(); renderCartBar();
  }
  async function boot() {
    let data;
    try { data = await Api.qrMenu(); }
    catch (e) { $("err-text").textContent = "ما قدرنا نوصل للمقهى. تأكد من الإنترنت وحاول مرة ثانية."; show("v-error"); return; }
    $("demo-tables").innerHTML = data.tables.map((t) => `<a class="ghost" style="display:inline-flex;align-items:center;text-decoration:none" href="/order?table=${t}">${t}</a>`).join("");
    if (!data.tables.includes(TABLE)) { show("v-error"); return; }
    $("tname").textContent = TABLE; $("tbadge").hidden = false;
    menu = data.items; renderCats();

    current = store.get();
    if (current) {
      try {
        const o = await Api.qrStatus(current.order_id, current.token);
        if (o.prep_status !== "picked_up" && o.status !== "rejected") { renderTrack(o); startPolling(); return; }
      } catch { /* old or reset order */ }
      store.set(null); current = null;
    }
    startMenu();
  }

  // ---------- events ----------
  document.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.inc) changeQty(b.dataset.inc, 1);
    else if (b.dataset.dec) changeQty(b.dataset.dec, -1);
    else if (b.dataset.cat !== undefined) {
      document.querySelectorAll("#cats button").forEach((x) => x.classList.toggle("on", x === b));
      renderMenu(b.dataset.cat);
    }
  });
  $("review").addEventListener("click", openSheet);
  $("close-sheet").addEventListener("click", closeSheet);
  $("sheet").addEventListener("click", (e) => { if (e.target === $("sheet")) closeSheet(); });
  $("confirm").addEventListener("click", confirmOrder);
  $("a-ok").addEventListener("click", () => { $("alert").hidden = true; flashTitle.stop?.(); });
  $("new-order").addEventListener("click", () => {
    stopPolling(); store.set(null); current = null; lastStatus = null; startMenu();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeSheet(); if (!$("alert").hidden) $("a-ok").click(); } });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && current) poll(); });

  boot();
}
