// Guest page after tapping the table's NFC tag (/t/<code> -> /order#s=<session>).
// Menu -> cart -> confirm -> pickup number -> virtual pager. Also: call staff, bill, loyalty, Google review.
{
  const POLL_MS = 3000;
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const jod = (n) => (Number(n) || 0).toFixed(2) + " د.أ";
  const price = (m) => (m && m.offer_pct ? m.offer_price_jod : m?.price_jod) || 0;
  const SKEY = "smartcafe_session";
  const CARD_KEY = "smartcafe_card";          // anonymous loyalty card id, kept across visits
  let TABLE = "", saved = null, live = false, info = {};   // live = the table session is still valid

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
  const orderKey = () => `smartcafe_order_${TABLE}`;
  const store = {
    get() { try { return JSON.parse(localStorage.getItem(orderKey()) || "null"); } catch { return null; } },
    set(v) { try { v ? localStorage.setItem(orderKey(), JSON.stringify(v)) : localStorage.removeItem(orderKey()); } catch { /* private mode */ } },
  };
  // The session is kept per tab first, so two tabs (two tables in a demo) do not swap tables.
  function loadSession() {
    for (const s of [() => sessionStorage, () => localStorage]) {
      try { const v = JSON.parse(s().getItem(SKEY) || "null"); if (v) return v; } catch { /* private mode */ }
    }
    return null;
  }
  function saveSession() {
    for (const s of [() => sessionStorage, () => localStorage]) {
      try { s().setItem(SKEY, JSON.stringify(saved)); } catch { /* private mode */ }
    }
  }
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
  // Illustrated tile per item (the menu has no photos).
  const THUMBS = [
    [/cheese ?cake|cake|brownie|tiramisu/i, "🍰", "sweet"], [/cookie|biscuit/i, "🍪", "sweet"], [/croissant/i, "🥐", "food"],
    [/kunafa|knafeh|dessert|pudding|waffle|pancake|crepe/i, "🍮", "sweet"], [/sandwich|club|toast|wrap/i, "🥪", "food"],
    [/burger/i, "🍔", "food"], [/pizza/i, "🍕", "food"], [/salad/i, "🥗", "food"], [/water/i, "💧", "cold"],
    [/juice|lemon|mojito|smoothie/i, "🍹", "cold"], [/iced|cold|frapp|shake/i, "🧋", "cold"], [/tea|chai|matcha/i, "🍵", ""],
  ];
  function thumb(m) {
    const name = `${m.name_en || ""} ${m.category_en || ""}`;
    const [, icon, kind] = THUMBS.find(([re]) => re.test(name)) || [null, "☕", ""];
    return `<div class="thumb ${kind}" aria-hidden="true">${icon}</div>`;
  }
  function cartTotals() {
    let n = 0, total = 0;
    for (const [code, qty] of cart) { const m = menu.find((x) => x.item_code === code); n += qty; total += price(m) * qty; }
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
      return `<div class="item">${thumb(m)}<div>
          <h3>${esc(m.name_ar || m.name_en)}</h3><div class="en">${esc(m.name_en)}${m.size && m.size !== "Std" ? " · " + esc(m.size) : ""}</div>
          <div class="price num">${m.offer_pct ? `<s style="opacity:.55">${jod(m.price_jod)}</s> ${jod(m.offer_price_jod)} <span class="tag" style="background:#fde68a;color:#78350f">🔥 ${esc(m.offer_label_ar || "عرض اليوم")}</span>` : jod(m.price_jod)}</div><div class="tags">${tags}</div></div>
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
      <td>${stepper(m.item_code, qty)}</td><td class="num">${jod(price(m) * qty)}</td></tr>`).join("");
    $("s-total").textContent = jod(cartTotals().total);
    if (!$("s-allergies").children.length) {
      const all = [...new Set(menu.flatMap((m) => m.allergens || []))].sort();
      $("s-allergies").innerHTML = all.map((a) => `<label><input type="checkbox" value="${esc(a)}">${esc(arAllergen(a))}</label>`).join("");
      $("s-allergies").addEventListener("change", () => loadUpsell());
    }
    if (!cart.size) closeSheet();
    loadUpsell();
  }
  // ---------- "goes well with" (upselling): only items in stock, never what the guest is allergic to ----------
  let upsellKey = "";
  async function loadUpsell() {
    const codes = [...cart.keys()];
    const allergies = [...document.querySelectorAll("#s-allergies input:checked")].map((x) => x.value);
    const key = codes.join(",") + "|" + allergies.join(",");
    if (key === upsellKey) return;
    upsellKey = key;
    const box = $("s-upsell");
    if (!codes.length) { box.hidden = true; return; }
    try {
      const r = await fetch(`/api/menu/recommend?items=${encodeURIComponent(codes.join(","))}&allergies=${encodeURIComponent(allergies.join(","))}`);
      const j = await r.json();
      const list = (j.suggestions || []).slice(0, 2);
      box.hidden = !list.length;
      box.innerHTML = `<b>✨ بيزبط مع طلبك</b>` + list.map((x) => `<div class="up-it"><div>${esc(x.name_ar || x.name_en)} · ${jod(x.price_jod)}
        <small>${esc(x.reason_ar)}</small></div><button type="button" data-up="${esc(x.item_code)}">+ أضف</button></div>`).join("");
      box.querySelectorAll("[data-up]").forEach((b) => b.onclick = () => { upsellKey = ""; changeQty(b.dataset.up, 1); });
    } catch { box.hidden = true; }
  }
  function openSheet() { renderSheet(); $("s-err").innerHTML = ""; $("sheet").hidden = false; $("confirm").focus(); }
  function closeSheet() { $("sheet").hidden = true; }

  async function confirmOrder() {
    beep(0);   // unlock audio on this tap so the later alert can sound
    const body = {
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
      enablePush(true);      // already allowed before: subscribe this new order quietly
    } catch (e) {
      if (e.status === 401) { closeSheet(); sessionEnded(); return; }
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

    if (Array.isArray(o.steps)) {
      // Confirmed steps from the server: a ✓ appears only after the backend has really done that step.
      const firstOpen = o.steps.findIndex((s) => !s.done);
      $("t-steps").innerHTML = o.steps.map((s, i) => {
        const cls = s.failed ? "fail" : s.done ? (i === o.steps.length - 1 || i === firstOpen - 1 ? "done now" : "done")
          : s.waiting ? "wait" : "";
        let label = esc(s.label_ar);
        if (s.key === "preparing" && s.done && s.ready && !o.steps[3].done) label = "جاهز للاستلام";
        if (s.key === "registered" && s.waiting) label += " · بانتظار تأكيد الكاشير";
        if (s.key === "available" && s.failed) label = o.status === "rejected" ? "لم يُقبل الطلب" : "غير متوفر حالياً";
        const when = s.at ? `<span class="when">${esc(String(s.at).slice(11, 16))}</span>` : "";
        return `<li class="${cls}"><span>${s.done ? "✓ " : ""}${label}${when}</span></li>`;
      }).join("");
    } else {
      const idx = STEPS.findIndex(([k]) => k === o.prep_status);
      $("t-steps").innerHTML = STEPS.map(([, label], i) => `<li class="${i < idx ? "done" : i === idx ? "now" : ""}">${label}</li>`).join("");
    }

    const etaOn = o.status === "approved" && o.eta_min && ["new", "preparing"].includes(o.prep_status);
    $("t-eta").hidden = !etaOn;
    if (etaOn) $("t-eta").innerHTML = `الوقت المتوقع: حوالي <b class="num">${o.eta_min}</b> ${o.eta_min <= 10 && o.eta_min > 2 ? "دقايق" : "دقيقة"}`;
    $("t-push").hidden = !pushSupported() || ["ready", "picked_up"].includes(o.prep_status) || o.status === "rejected";

    let notice = "";
    if (o.status === "pending") notice = `<div class="notice">طلبك بانتظار تأكيد الكاشير (للتأكد من وجودك على الطاولة، أو بسبب الحساسية أو المبلغ أو المخزون). رح يبلّش التحضير أول ما يتأكد.</div>`;
    else if (o.status === "rejected") notice = `<div class="notice bad">نعتذر، الطلب ما انقبل. تفضّل راجع الكاشير.</div>`;
    else if (o.prep_status === "picked_up") notice = `<div class="notice ok">تم استلام الطلب. صحتين وعافية!</div>`;
    $("t-notice").innerHTML = notice;

    if (lastStatus !== null && o.prep_status !== lastStatus && (o.prep_status === "almost_ready" || o.prep_status === "ready")) showAlert(o);
    else if (lastStatus === null && (o.prep_status === "almost_ready" || o.prep_status === "ready") && current?.alerted !== o.prep_status) showAlert(o);
    lastStatus = o.prep_status;
    renderPager(o);
    if ((o.buzz || 0) > (current?.buzz || 0)) {      // the cashier rang the pager again
      showAlert(o, "الكاشير بناديك 📳", "تفضّل على الكاشير.");
      if (current) { current.buzz = o.buzz; store.set(current); }
    }
    if (o.prep_status === "picked_up" || o.status === "rejected") stopPolling();
    if (o.prep_status === "picked_up") afterVisit(o.order_id);
  }
  function renderPager(o) {
    const state = o.status === "rejected" ? ["", "الطلب ما انقبل"]
      : o.prep_status === "picked_up" ? ["", "استلمت طلبك ✓"]
      : o.prep_status === "ready" ? ["ready", "جاهز! تفضّل استلمه"]
      : o.prep_status === "almost_ready" ? ["soon", "قرب يجهز"]
      : ["wait", "بنرنّ عليك أول ما يجهز"];
    $("pager").className = "pager " + state[0];
    $("pg-title").textContent = "بيجرك #" + o.pickup_no;
    $("pg-state").textContent = state[1];
    $("pg-arm").hidden = !state[0] || !!flashTitle.armed;
  }
  function ring(strong) {
    if (navigator.vibrate) navigator.vibrate(strong ? [300, 120, 300, 120, 500] : [250, 120, 250]);
    beep(strong ? 3 : 2);
  }
  async function armPager() {
    flashTitle.armed = true; $("pg-arm").hidden = true;
    ring(false);                                              // unlocks sound + vibration with this tap
    try { await navigator.wakeLock?.request("screen"); } catch { /* not supported: push still works */ }
    toast("البيجر شغّال. خلّي الصفحة مفتوحة.");
    enablePush(false);
  }
  function showAlert(o, title, sub) {
    const ready = o.prep_status === "ready";
    title = title || (ready ? "طلبك جاهز!" : "طلبك قرب يجهز");
    $("alert").className = "alert" + (ready ? " ready" : "");
    $("a-big").textContent = title;
    $("a-sub").textContent = sub || (ready ? "تفضّل استلمه من عند الكاشير." : "تقدر تتوجه للكاشير هلأ عشان تستلمه.");
    $("a-no").textContent = "#" + o.pickup_no;
    $("alert").hidden = false; $("a-ok").focus();
    ring(ready);
    clearInterval(showAlert.h);                               // a pager keeps ringing until acknowledged
    if (ready) showAlert.h = setInterval(() => ring(true), 4000);
    flashTitle(title);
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

  // ---------- push notifications (work with the screen locked) ----------
  function pushSupported() { return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window && window.isSecureContext; }
  function b64ToBytes(s) {
    const pad = "=".repeat((4 - (s.length % 4)) % 4), raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }
  function pushState(on, note) {
    $("t-push").classList.toggle("on", on);
    $("push-btn").hidden = on;
    $("push-note").textContent = note;
  }
  async function enablePush(silent = false) {
    if (!current || !pushSupported()) return;
    try {
      if (!silent) {
        const perm = await Notification.requestPermission();
        if (perm !== "granted") { pushState(false, "ما سمحت بالإشعارات. فيك تسمح من إعدادات المتصفح، أو خلّي الصفحة مفتوحة."); return; }
      } else if (Notification.permission !== "granted") return;
      const { enabled, public_key } = await Api.pushKey();
      if (!enabled) { $("t-push").hidden = true; return; }
      const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
      await navigator.serviceWorker.ready;
      let sub = await reg.pushManager.getSubscription();
      const key = b64ToBytes(public_key);
      if (sub && sub.options?.applicationServerKey) {        // server restarted with a new key -> resubscribe
        const old = new Uint8Array(sub.options.applicationServerKey);
        if (old.length !== key.length || old.some((v, i) => v !== key[i])) { await sub.unsubscribe(); sub = null; }
      }
      sub = sub || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      await Api.pushSubscribe({ order_id: current.order_id, token: current.token, subscription: sub.toJSON() });
      pushState(true, "الإشعارات شغّالة ✓ بنبعتلك إشعار لما طلبك يقرب يجهز.");
    } catch (e) {
      if (!silent) pushState(false, "ما زبطت الإشعارات على هالمتصفح. خلّي الصفحة مفتوحة وبيوصلك التنبيه.");
    }
  }

  // ---------- table service: call waiter / request bill / open tab ----------
  const svcWatch = {};          // kind -> alert id we are waiting on
  function svcStatus(text, cls = "") { $("svc-status").textContent = text; $("svc-status").className = "svc-status " + cls; }
  async function callWaiter(reason = "help") {
    $("svc-call").disabled = true;
    try {
      const r = await Api.callStaff(TABLE, reason);
      // Shown only after the server confirmed it (specs: no "done" before the tool succeeded).
      svcStatus(r.new ? "✓ وصل طلبك للموظف، رح يجيك حالاً." : "✓ طلبك واصل للموظف من قبل، رح يجيك حالاً.", "ok");
      $("svc-call").classList.add("sent");
      watchAlert("call", r.alert.alert_id, "svc-call", "✓ الموظف لبّى طلبك. إذا بدك إشي ثاني اضغط مرة ثانية.");
    } catch (e) { if (e.status === 401) sessionEnded(); else svcStatus("ما قدرنا نوصل للموظف: " + e.message, "bad"); }
    finally { $("svc-call").disabled = false; }
  }
  async function requestBill() {
    $("svc-bill").disabled = true; $("tab-bill").disabled = true;
    try {
      const r = await Api.billRequest(TABLE);
      const total = r.alert.tab ? jod(r.alert.tab.total_jod) : "";
      svcStatus(`✓ طلبنا الحساب${total ? " (" + total + ")" : ""}. الموظف جاي بالفاتورة.`, "ok");
      $("svc-bill").classList.add("sent");
      watchAlert("bill", r.alert.alert_id, "svc-bill", "✓ تم إغلاق الحساب. شكراً لزيارتك!",
        () => { afterVisit("bill-" + r.alert.alert_id); sessionEnded(true); });
      $("tabsheet").hidden = true;
    } catch (e) { if (e.status === 401) { $("tabsheet").hidden = true; sessionEnded(); } else svcStatus("ما قدرنا نطلب الحساب: " + e.message, "bad"); }
    finally { $("svc-bill").disabled = false; $("tab-bill").disabled = false; }
  }
  function watchAlert(kind, id, btn, doneText, onDone) {
    clearInterval(svcWatch[kind]);
    svcWatch[kind] = setInterval(async () => {
      try {
        const a = await Api.staffAlert(id);
        if (a.status === "done") { clearInterval(svcWatch[kind]); $(btn).classList.remove("sent"); svcStatus(doneText, "ok"); onDone?.(); }
      } catch { clearInterval(svcWatch[kind]); }
    }, 3000);
  }
  async function openTab() {
    try {
      const t = await Api.tab(TABLE);
      $("tab-table").textContent = TABLE;
      $("tab-lines").innerHTML = t.orders.flatMap((o) => o.items.map((l) =>
        `<tr><td>${esc(l.name_ar || l.name_en)}${o.status === "pending" ? ' <span class="tag al">بانتظار التأكيد</span>' : ""}</td>
         <td class="num">× ${l.qty}</td><td class="num">${jod(l.line_total_jod)}</td></tr>`)).join("")
        || `<tr><td class="muted">ما في طلبات على الطاولة لسا.</td></tr>`;
      $("tab-total").textContent = jod(t.total_jod);
      $("tab-note").textContent = t.pending_jod ? `في ${jod(t.pending_jod)} بانتظار تأكيد الكاشير وما انحسبت بالمجموع.` : "المجموع يتحدّث مع كل طلب. الدفع عند الموظف.";
      $("tabsheet").hidden = false; $("tab-close").focus();
    } catch (e) { if (e.status === 401) sessionEnded(); else svcStatus("ما قدرنا نجيب الفاتورة: " + e.message, "bad"); }
  }

  // ---------- loyalty + Google review ----------
  function renderLoyalty() {
    const l = info.loyalty;
    $("loyalty").hidden = !live;
    $("loy-join").hidden = !!l;
    $("loy-card").hidden = !l;
    if (!l) return;
    $("loy-points").textContent = l.points;
    $("loy-code").textContent = "بطاقة " + l.code;
    $("loy-open").href = "/card/" + encodeURIComponent(l.card_id);
    $("loy-bar").max = l.reward_at; $("loy-bar").value = Math.min(l.points, l.reward_at);
    $("loy-note").textContent = l.can_redeem ? `مكافأتك جاهزة: ${l.reward_ar} 🎉`
      : `باقيلك ${l.reward_at - l.points} نقطة على ${l.reward_ar}. النقاط بتنضاف لما تستلم طلبك.`;
    $("loy-redeem").hidden = !l.can_redeem;
  }
  async function refreshInfo() {
    if (!live) return;
    try {
      info = await Api.session();
      saved.review_url = info.review_url; saveSession();
      renderLoyalty();
    } catch (e) { if (e.status === 401) sessionEnded(); }
  }
  const savedCard = () => { try { return localStorage.getItem(CARD_KEY) || ""; } catch { return ""; } };
  function keepCard(id) { try { id ? localStorage.setItem(CARD_KEY, id) : localStorage.removeItem(CARD_KEY); } catch { /* private mode */ } }
  // Links the phone's card to this visit; with no card yet (and `create`), makes one.
  async function useCard(create) {
    const id = savedCard();
    if (!live || (!id && !create)) return;
    try {
      info.loyalty = await Api.loyaltyCard(id);
      keepCard(info.loyalty.card_id);
      renderLoyalty();
      if (create) toast("✓ انضافت البطاقة. افتحها واحفظها على تلفونك.");
    } catch (e) {
      if (e.status === 401) sessionEnded();
      else if (e.status === 404) { keepCard(""); if (create) await useCard(true); }   // card no longer exists
      else if (create) toast(e.message, true);
    }
  }
  async function addCard() {
    $("loy-go").disabled = true;
    try { await useCard(true); } finally { $("loy-go").disabled = false; }
  }  async function redeem() {
    $("loy-redeem").disabled = true;
    try {
      const r = await Api.loyaltyRedeem();
      toast("✓ الموظف جاي بمكافأتك.");
      const t = setInterval(async () => {
        try { if ((await Api.staffAlert(r.alert.alert_id)).status === "done") { clearInterval(t); $("loy-redeem").disabled = false; refreshInfo(); } }
        catch { clearInterval(t); }
      }, 3000);
    } catch (e) { $("loy-redeem").disabled = false; if (e.status === 401) sessionEnded(); else toast(e.message, true); }
  }
  // Asked once per visit, of every guest (Google forbids asking only happy ones or rewarding reviews).
  function afterVisit(visitId) {
    refreshInfo();
    if (!saved || saved.reviewed === visitId) return;
    const url = info.review_url || saved.review_url || "";
    if (url) $("review-link").href = url; else $("review-link").removeAttribute("href");
    $("review-card").dataset.visit = visitId;
    $("review-card").hidden = false;
  }
  function closeReview() {
    $("review-card").hidden = true;
    if (saved) { saved.reviewed = $("review-card").dataset.visit; saveSession(); }
  }

  // ---------- session ----------
  function gate(text) {
    stopPolling(); $("service").hidden = true; $("loyalty").hidden = true;
    $("err-text").textContent = text;
    show("v-error");
  }
  function sessionEnded(afterBill = false) {
    live = false; Api.setSession("");
    $("loyalty").hidden = true; $("service").hidden = true; closeSheet();
    if (current && $("v-track").hidden === false) return;       // keep following an order already placed
    gate(afterBill ? "تم إغلاق الحساب، شكراً لزيارتك! للطلب من جديد المس البطاقة مرة ثانية."
      : "انتهت جلسة الطاولة. المس بطاقة NFC على طاولتك من جديد.");
  }

  // ---------- start ----------
  function startMenu() {
    $("title").textContent = "اطلب من طاولتك";
    show("v-menu"); renderMenu(); renderCartBar();
  }
  async function boot() {
    const hash = location.hash;
    saved = loadSession();
    if (hash.startsWith("#s=")) {                      // fresh tap: remember it, then clean the address bar
      saved = { ...saved, token: hash.slice(3), table: "" };
      saveSession();
    }
    if (hash) history.replaceState(null, "", "/order");
    let data;
    try { data = await Api.qrMenu(); }
    catch (e) {
      $("err-text").textContent = typeof Api.qrMenu !== "function"
        ? "الصفحة محفوظة بنسخة قديمة. حدّث الصفحة (اسحبها لتحت) وحاول مرة ثانية."
        : "ما قدرنا نوصل للمقهى. إذا الموقع كان نايم استنى دقيقة وحدّث الصفحة.";
      show("v-error"); return;
    }
    $("demo-box").hidden = !data.nfc_demo;
    $("demo-tables").innerHTML = data.tables.map((t) => `<a class="ghost" style="display:inline-flex;align-items:center;text-decoration:none" href="/nfc/demo/${t}">📶 ${t}</a>`).join("");
    if (hash === "#bad") return gate("هالبطاقة مش معروفة. اطلب المساعدة من الموظف.");
    if (saved?.token) {
      Api.setSession(saved.token);
      try {
        info = await Api.session(); live = true;
        saved.table = info.table_id; saved.review_url = info.review_url; saveSession();
      } catch { Api.setSession(""); }
    }
    TABLE = saved?.table || "";
    if (!data.tables.includes(TABLE)) return gate("المس بتلفونك بطاقة NFC الموجودة على طاولتك عشان تطلب.");
    $("tname").textContent = TABLE; $("tbadge").hidden = false;
    $("service").hidden = !live;
    menu = data.items; renderCats();
    renderLoyalty();
    await useCard(false);

    current = store.get();
    if (current) {
      try {
        const o = await Api.qrStatus(current.order_id, current.token);
        if (o.prep_status !== "picked_up" && o.status !== "rejected") { renderTrack(o); startPolling(); enablePush(true); return; }
        if (o.prep_status === "picked_up") afterVisit(o.order_id);
      } catch { /* old or reset order */ }
      store.set(null); current = null;
    }
    if (!live) return gate("انتهت جلسة الطاولة. المس بطاقة NFC على طاولتك من جديد.");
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
  $("push-btn").addEventListener("click", () => enablePush(false));
  $("svc-call").addEventListener("click", () => callWaiter());
  document.querySelectorAll("[data-reason]").forEach((b) => b.addEventListener("click", () => callWaiter(b.dataset.reason)));
  $("pg-arm").addEventListener("click", armPager);
  $("loy-go").addEventListener("click", addCard);
  $("loy-redeem").addEventListener("click", redeem);
  $("review-later").addEventListener("click", closeReview);
  $("review-link").addEventListener("click", (e) => {
    if (!e.currentTarget.hasAttribute("href")) return toast("رابط التقييم لسا مش مضبوط (GOOGLE_REVIEW_URL).");
    closeReview();
  });
  $("svc-bill").addEventListener("click", requestBill);
  $("svc-tab").addEventListener("click", openTab);
  $("tab-bill").addEventListener("click", requestBill);
  $("tab-close").addEventListener("click", () => ($("tabsheet").hidden = true));
  $("tabsheet").addEventListener("click", (e) => { if (e.target === $("tabsheet")) $("tabsheet").hidden = true; });
  $("a-ok").addEventListener("click", () => { $("alert").hidden = true; clearInterval(showAlert.h); flashTitle.stop?.(); });
  $("new-order").addEventListener("click", () => {
    stopPolling(); store.set(null); current = null; lastStatus = null;
    if (live) startMenu(); else gate("للطلب من جديد المس بطاقة NFC على طاولتك.");
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeSheet(); if (!$("alert").hidden) $("a-ok").click(); } });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && current) poll(); });

  boot();
}
