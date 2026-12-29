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
  // cart: key (code|mods) -> {code, mods, mods_ar, unit, qty}. options: item_code -> {groups, milk_swap, ...}
  let options = {}, prefs = { allergies: new Set(), wants: new Set() }, custom = null;
  const PREF_KEY = "smartcafe_prefs";
  const ALLERGY_CHIPS = [["Milk", "ألبان"], ["Gluten", "جلوتين"], ["Tree nuts", "مكسرات"], ["Eggs", "بيض"], ["Soy", "صويا"], ["Sesame", "سمسم"]];
  const WANT_CHIPS = [["no_sugar", "بدون سكر مضاف"], ["vegan", "نباتي"], ["no_caffeine", "بدون كافيين"]];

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
    $("chat-open").hidden = view !== "v-menu";
    if (view !== "v-menu") $("chat").hidden = true;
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
    for (const l of cart.values()) { n += l.qty; total += l.unit * l.qty; }
    return { n, total };
  }
  const lineKey = (code, mods) => code + "|" + [...(mods || [])].sort().join(",");
  function plainQty(code) { return cart.get(lineKey(code, []))?.qty || 0; }
  function itemQty(code) { let q = 0; for (const l of cart.values()) if (l.code === code) q += l.qty; return q; }

  // ---------- customising one item (size, milk, extras, without ...) ----------
  const groupsOf = (code) => options[code]?.groups || [];
  function optBad(o) {                       // an option the guest's allergies rule out
    return (o.allergens_add || []).some((a) => prefs.allergies.has(a));
  }
  function defaultsFor(m) {
    const sel = {};
    for (const g of groupsOf(m.item_code)) {
      if (g.kind !== "single") { sel[g.key] = new Set(); continue; }
      let o = g.options.find((x) => x.default) || g.options[0];
      if (g.key === "milk" && prefs.allergies.has("Milk")) o = g.options.find((x) => x.dairy_free && x.available && !optBad(x)) || o;
      if (g.key === "sugar" && prefs.wants.has("no_sugar")) o = g.options.find((x) => x.no_sugar) || o;
      sel[g.key] = o.id;
    }
    if (prefs.wants.has("no_caffeine") && groupsOf(m.item_code).some((g) => g.options.some((x) => x.id === "decaf_shot"))) sel.extra.add("decaf_shot");
    return sel;
  }
  function selToMods(sel) {
    const out = [];
    for (const [k, v] of Object.entries(sel)) {
      if (v instanceof Set) v.forEach((id) => out.push(`${k}:${id}`)); else if (v) out.push(`${k}:${v}`);
    }
    return out;
  }
  function priceOf(m, sel) {                  // the same sum the server makes (the server re-prices on confirm)
    let p = price(m), labels = [], al = new Set(m.allergens || []), prep = 0;
    for (const g of groupsOf(m.item_code)) {
      const ids = g.kind === "single" ? [sel[g.key]] : [...(sel[g.key] || [])];
      for (const id of ids) {
        const o = g.options.find((x) => x.id === id);
        if (!o) continue;
        if (o.default && g.key !== "size") continue;
        p += Number(o.price || 0); prep += Number(o.prep || 0);
        if (g.key !== "size" || o.id !== "M") labels.push(o.label_ar);
        (o.allergens_remove || []).forEach((a) => al.delete(a));
        (o.allergens_add || []).forEach((a) => al.add(a));
      }
    }
    return { unit: Math.round(p * 1000) / 1000, label: labels.join("، "), allergens: [...al], prep };
  }
  function openCustom(code, mods) {
    const m = menu.find((x) => x.item_code === code); if (!m) return;
    const sel = defaultsFor(m);
    for (const md of mods || []) {
      const [k, id] = md.split(":");
      if (sel[k] instanceof Set) sel[k].add(id); else sel[k] = id;
    }
    custom = { m, sel, qty: 1 };
    renderCustom(); $("csheet").hidden = false;
  }
  function renderCustom() {
    const { m, sel, qty } = custom;
    const pr = priceOf(m, sel);
    const hit = pr.allergens.filter((a) => prefs.allergies.has(a));
    $("c-title").textContent = m.name_ar || m.name_en;
    $("c-sub").textContent = [m.main_ingredients_ar, m.prep_min ? `⏱️ ${m.prep_min}–${Math.ceil(m.prep_max + pr.prep)} د` : ""].filter(Boolean).join(" · ");
    $("c-groups").innerHTML = groupsOf(m.item_code).map((g) => `<fieldset class="cg"><legend>${esc(g.label_ar)}${g.kind === "multi" ? ' <small>(اختياري)</small>' : ""}</legend><div class="copts">${
      g.options.map((o) => {
        const on = g.kind === "single" ? sel[g.key] === o.id : sel[g.key].has(o.id);
        const bad = optBad(o) || (prefs.wants.has("no_sugar") && o.no_sugar_bad);
        const dis = !o.available;
        const delta = Number(o.price || 0);
        const note = dis ? "خلص" : bad ? "ما بيناسبك" : "";
        return `<label class="copt ${on ? "on" : ""} ${dis || bad ? "dim" : ""}"><input type="${g.kind === "single" ? "radio" : "checkbox"}" name="g-${g.key}" data-g="${esc(g.key)}" value="${esc(o.id)}" ${on ? "checked" : ""} ${dis ? "disabled" : ""}>
          <span>${esc(o.label_ar)}</span>${delta ? `<small class="num">${delta > 0 ? "+" : "−"}${Math.abs(delta).toFixed(2)}</small>` : ""}${note ? `<em>${note}</em>` : ""}</label>`;
      }).join("")}</div></fieldset>`).join("") || `<p class="muted">هالصنف بيجي زي ما هو.</p>`;
    $("c-allergy").innerHTML = hit.length ? `<div class="err">⚠️ فيه ${hit.map(arAllergen).join("، ")} وإنت محدد حساسية منه.</div>` : "";
    $("c-qty").textContent = qty;
    $("c-price").textContent = jod(pr.unit * qty);
    $("c-add").disabled = !!hit.length;
  }
  function addCustom() {
    const { m, sel, qty } = custom;
    const mods = selToMods(sel), pr = priceOf(m, sel);
    const groups = groupsOf(m.item_code);
    const real = mods.filter((md) => {          // defaults are not printed and do not split the cart lines
      const [k, id] = md.split(":"); const o = groups.find((g) => g.key === k)?.options.find((x) => x.id === id);
      return o && !(o.default && k !== "size") && !(k === "size" && id === "M");
    });
    const key = lineKey(m.item_code, real);
    const l = cart.get(key) || { code: m.item_code, mods: real, mods_ar: pr.label, unit: pr.unit, qty: 0 };
    l.qty = Math.min(20, l.qty + qty); cart.set(key, l);
    $("csheet").hidden = true; custom = null;
    rerender(); toast(`✓ انضاف ${m.name_ar || m.name_en}${pr.label ? " (" + pr.label + ")" : ""}`);
  }
  function rerender() {
    renderMenu(document.querySelector("#cats .on")?.dataset.cat || ""); renderCartBar();
    if (!$("sheet").hidden) renderSheet();
  }

  // ---------- preferences (allergies, no sugar, vegan): filter and adapt the menu ----------
  function loadPrefs() {
    try { const p = JSON.parse(localStorage.getItem(PREF_KEY) || "{}"); prefs.allergies = new Set(p.a || []); prefs.wants = new Set(p.w || []); } catch { /* private */ }
  }
  function savePrefs() { try { localStorage.setItem(PREF_KEY, JSON.stringify({ a: [...prefs.allergies], w: [...prefs.wants] })); } catch { /* private */ } }
  function renderPrefs() {
    const chip = (set, [k, a]) => `<button type="button" class="pchip ${set.has(k) ? "on" : ""}" data-pref="${set === prefs.allergies ? "a" : "w"}:${esc(k)}">${esc(a)}</button>`;
    $("prefs").innerHTML = `<summary>🎯 تفضيلاتي ${prefs.allergies.size + prefs.wants.size ? `<b>(${prefs.allergies.size + prefs.wants.size})</b>` : ""}</summary>
      <small>عندي حساسية من</small><div class="pchips">${ALLERGY_CHIPS.map((c) => chip(prefs.allergies, c)).join("")}</div>
      <small>أفضّل</small><div class="pchips">${WANT_CHIPS.map((c) => chip(prefs.wants, c)).join("")}</div>`;
  }
  function fitFor(m) {                         // -> ["ok"|"adapt"|"bad", text]
    const al = (m.allergens || []).filter((a) => prefs.allergies.has(a));
    const o = options[m.item_code] || {};
    if (al.length) {
      if (al.length === 1 && al[0] === "Milk" && o.dairy_free_possible) return ["adapt", "منبدّل الحليب لك تلقائياً"];
      return ["bad", "ما بيناسبك: فيه " + al.map(arAllergen).join("، ")];
    }
    if (prefs.wants.has("vegan") && !(m.dietary_tags || []).includes("Vegan")) {
      if ((m.allergens || []).every((a) => a === "Milk") && o.dairy_free_possible) return ["adapt", "نباتي مع حليب نباتي"];
      return ["bad", "مش نباتي"];
    }
    if (prefs.wants.has("no_sugar") && /Cakes|Pastries|Smoothie|Juice/.test(`${m.category_en} ${m.name_en}`) && !/croissant/i.test(m.name_en)) return ["bad", "فيه سكر"];
    if (prefs.wants.has("no_caffeine") && m.caffeine === "Yes") {
      return groupsOf(m.item_code).some((g) => g.options.some((x) => x.id === "decaf_shot")) ? ["adapt", "منعمله بدون كافيين"] : ["bad", "فيه كافيين"];
    }
    return ["ok", ""];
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
    const fitOnly = $("fitonly")?.checked;
    const groups = new Map();
    for (const m of menu) {
      const cat = m.category_ar || m.category_en || "أخرى";
      if (filter && cat !== filter) continue;
      if (!groups.has(cat)) groups.set(cat, []);
      groups.get(cat).push(m);
    }
    $("items").innerHTML = [...groups].map(([cat, items]) => `<h2 class="catname">${esc(cat)}</h2>` + items.map((m) => {
      const out = m.stock_status === "OUT";
      const [fit, fitText] = fitFor(m);
      if (fitOnly && fit === "bad") return "";
      const custom = groupsOf(m.item_code).length > 0;
      const tags = [
        m.prep_min ? `<span class="tag">⏱️ ${m.prep_min === m.prep_max ? m.prep_min : m.prep_min + "–" + m.prep_max} د</span>` : "",
        options[m.item_code]?.milk_swap ? `<span class="tag dash">حسب نوع الحليب</span>` : "",
        fit === "adapt" ? `<span class="tag adapt">${esc(fitText)}</span>` : fit === "bad" ? `<span class="tag no">${esc(fitText)}</span>` : "",
        ...(m.allergens || []).map((a) => `<span class="tag al">${esc(arAllergen(a))}</span>`),
        m.caffeine === "Yes" ? `<span class="tag">فيه كافيين</span>` : "",
        out ? `<span class="tag out">نفد حالياً</span>` : "",
      ].join("");
      return `<div class="item ${fit === "bad" ? "unfit" : ""}">${thumb(m)}<div>
          <h3>${esc(m.name_ar || m.name_en)}</h3><div class="en">${esc(m.name_en)}${m.size && m.size !== "Std" ? " · " + esc(m.size) : ""}</div>
          <div class="price num">${m.offer_pct ? `<s style="opacity:.55">${jod(m.price_jod)}</s> ${jod(m.offer_price_jod)} <span class="tag" style="background:#fde68a;color:#78350f">🔥 ${esc(m.offer_label_ar || "عرض اليوم")}</span>` : jod(m.price_jod)}</div><div class="tags">${tags}</div></div>
        <div class="act">${out ? "" : custom ? `<button class="add" type="button" data-custom="${esc(m.item_code)}">خصّص وأضف</button>${itemQty(m.item_code) ? `<small class="num inq">بطلبك × ${itemQty(m.item_code)}</small>` : ""}`
          : stepper(lineKey(m.item_code, []), plainQty(m.item_code))}</div></div>`;
    }).join("")).join("") || `<p class="muted">ما في أصناف بهالقسم.</p>`;
  }
  function renderCats() {
    const cats = [...new Set(menu.map((m) => m.category_ar || m.category_en || "أخرى"))];
    $("cats").innerHTML = `<button type="button" class="on" data-cat="">الكل</button>` +
      cats.map((c) => `<button type="button" data-cat="${esc(c)}">${esc(c)}</button>`).join("");
  }
  function changeQty(key, delta) {
    if (!key.includes("|")) key = lineKey(key, []);              // a plain item code (upsell, chat)
    let l = cart.get(key);
    if (!l) {
      const code = key.split("|")[0], m = menu.find((x) => x.item_code === code);
      if (!m || delta <= 0) return;
      l = { code, mods: [], mods_ar: "", unit: price(m), qty: 0 };
    }
    l.qty = Math.max(0, Math.min(20, l.qty + delta));
    l.qty ? cart.set(key, l) : cart.delete(key);
    rerender();
  }

  // ---------- review + confirm ----------
  function renderSheet() {
    $("s-table").textContent = TABLE;
    $("s-lines").innerHTML = [...cart].map(([key, l]) => { const m = menu.find((x) => x.item_code === l.code) || {};
      return `<tr><td>${esc(m.name_ar || m.name_en)}${l.mods_ar ? `<br><small class="muted">${esc(l.mods_ar)}</small>` : ""}</td>
      <td>${stepper(key, l.qty)}</td><td class="num">${jod(l.unit * l.qty)}</td></tr>`; }).join("");
    $("s-total").textContent = jod(cartTotals().total);
    if (!$("s-allergies").children.length) {
      const all = [...new Set(menu.flatMap((m) => m.allergens || []))].sort();
      $("s-allergies").innerHTML = all.map((a) => `<label><input type="checkbox" value="${esc(a)}">${esc(arAllergen(a))}</label>`).join("");
      $("s-allergies").addEventListener("change", () => loadUpsell());
    }
    $("s-allergies").querySelectorAll("input").forEach((i) => { if (prefs.allergies.has(i.value)) i.checked = true; });
    if (!cart.size) closeSheet();
    loadUpsell();
  }
  // ---------- "goes well with" (upselling): only items in stock, never what the guest is allergic to ----------
  let upsellKey = "";
  async function loadUpsell() {
    const codes = [...new Set([...cart.values()].map((l) => l.code))];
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
      items: [...cart.values()].map((l) => ({ item_code: l.code, qty: l.qty, mods: l.mods })),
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
    $("t-lines").innerHTML = o.items.map((l) => `<tr><td>${esc(l.name_ar || l.name_en)}${l.mods_ar ? `<br><small class="muted">${esc(l.mods_ar)}</small>` : ""}${l.auto ? ` <span class="tag">${esc(l.auto)}</span>` : ""}</td><td class="num">× ${l.qty}</td><td class="num">${jod(l.line_total_jod)}</td></tr>`).join("");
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
    if (etaOn) $("t-eta").innerHTML = `الوقت المتوقع: حوالي <b class="num">${o.eta_min}</b> ${o.eta_min <= 10 && o.eta_min > 2 ? "دقايق" : "دقيقة"}
      <small style="display:block;opacity:.75;font-size:13px">🧠 الوكيل حسبه من الدور على البار والمطبخ${o.prep_status === "preparing" ? "، وطلبك قيد التحضير" : ""}</small>`;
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
      : o.prep_status === "picked_up" ? ["", "وصل طلبك ✓ صحتين"]
      : o.prep_status === "ready" ? ["ready", "جاهز! النادل جايبه لعندك"]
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
    $("a-sub").textContent = sub || (ready ? "النادل جايبه لطاولتك هلأ." : "دقيقة وبيكون جاهز، النادل بيجيبه لطاولتك.");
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
      svcStatus(r.new ? "✓ وصل طلبك، الوكيل بيبعتلك موظف هلأ." : "✓ طلبك واصل من قبل، الموظف بالطريق.", "ok");
      setTimeout(async () => {                    // who the agent sent (shown on their watch too)
        try { const a = await Api.staffAlert(r.alert.alert_id); if (a.staff_id && a.status === "open") svcStatus(`🧑‍🍳 ${a.staff_id} جاي لعندك (وصله تنبيه عالساعة)`, "ok"); } catch { /* keep the first text */ }
      }, 1500);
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
        `<tr><td>${esc(l.name_ar || l.name_en)}${l.mods_ar ? `<br><small class="muted">${esc(l.mods_ar)}</small>` : ""}${l.auto ? ` <span class="tag">${esc(l.auto)}</span>` : ""}${o.status === "pending" ? ' <span class="tag al">بانتظار التأكيد</span>' : ""}</td>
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
    Api.qrMenu().then((d) => {          // which table this person may open now can change (sat down, left)
      $("demo-tables").innerHTML = (d.tap_tables || []).map((t) => `<a class="ghost" style="display:inline-flex;align-items:center;text-decoration:none" href="/nfc/demo/${t}">📶 ${t}</a>`).join("");
    }).catch(() => {});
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

  // ---------- menu assistant (answers from this café's menu only) ----------
  const chatItems = {};
  const chatHist = [];
  let chatSeq = 0;
  function chatMsg(who, html) {
    const d = document.createElement("div"); d.className = "cmsg " + who; d.innerHTML = html;
    $("chat-log").appendChild(d); $("chat-log").scrollTop = $("chat-log").scrollHeight;
  }
  async function askChat(text) {
    $("chat-in").value = ""; chatMsg("me", esc(text));
    const wait = document.createElement("div"); wait.className = "cmsg bot"; wait.textContent = "…"; $("chat-log").appendChild(wait);
    const allergies = [...prefs.allergies].map((a) => ({ Milk: "حساسية حليب", Gluten: "حساسية جلوتين", "Tree nuts": "حساسية مكسرات", Eggs: "حساسية بيض", Soy: "حساسية صويا", Sesame: "حساسية سمسم" }[a] || "")).join(" ");
    const wants = [...prefs.wants].map((w) => ({ no_sugar: "بدون سكر", vegan: "نباتي", no_caffeine: "بدون كافيين" }[w] || "")).join(" ");
    try {
      const r = await fetch("/api/qr/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: `${text} ${allergies} ${wants}`.trim().slice(0, 300), history: chatHist.slice(-8) }) });
      const j = await r.json();
      chatHist.push({ who: "me", text: text.slice(0, 300) }, { who: "bot", text: String(j.reply || "").slice(0, 300) });
      const cards = (j.items || []).map((it) => { const id = "c" + (++chatSeq); chatItems[id] = it;
        return `<div class="citem"><div><b>${esc(it.name_ar)}</b> <span class="num">${jod(it.price_jod)}</span><br><small>${esc(it.reason_ar || "")} · ⏱️ ${esc(it.prep)}</small></div>
          <button type="button" class="add" data-chatadd="${id}">أضف</button></div>`; }).join("");
      wait.remove();
      chatMsg("bot", esc(j.reply || "").replace(/\n/g, "<br>") + (cards ? `<div class="citems">${cards}</div>` : ""));
    } catch { wait.remove(); chatMsg("bot", "ما قدرت أوصل للمنيو هلأ، جرّب كمان شوي."); }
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
    $("demo-tables").innerHTML = (data.tap_tables || data.tables).map((t) => `<a class="ghost" style="display:inline-flex;align-items:center;text-decoration:none" href="/nfc/demo/${t}">📶 ${t}</a>`).join("");
    if (hash === "#bad") return gate("هالبطاقة مش معروفة. اطلب المساعدة من الموظف.");
    if (saved?.token) {
      Api.setSession(saved.token);
      try {
        info = await Api.session(); live = true;
        saved.table = info.table_id; saved.review_url = info.review_url; saveSession();
      } catch { Api.setSession(""); }
    }
    TABLE = saved?.table || "";
    if (!(data.order_tables || data.tables).includes(TABLE)) return gate("المس بتلفونك بطاقة NFC الموجودة على طاولتك عشان تطلب.");
    $("tname").textContent = TABLE; $("tbadge").hidden = false;
    $("service").hidden = !live;
    menu = data.items; options = data.options || {}; renderCats();
    loadPrefs(); renderPrefs();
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
    if (b.dataset.custom) openCustom(b.dataset.custom);
    else if (b.dataset.pref) {
      const [kind, k] = b.dataset.pref.split(/:(.*)/s); const set = kind === "a" ? prefs.allergies : prefs.wants;
      set.has(k) ? set.delete(k) : set.add(k); savePrefs(); renderPrefs(); $("prefs").open = true; rerender();
    }
    else if (b.dataset.chatadd) { const it = chatItems[b.dataset.chatadd]; if (it) openCustom(it.item_code, it.mods); }
    else if (b.dataset.ask) askChat(b.dataset.ask);
    else if (b.dataset.inc) changeQty(b.dataset.inc, 1);
    else if (b.dataset.dec) changeQty(b.dataset.dec, -1);
    else if (b.dataset.cat !== undefined) {
      document.querySelectorAll("#cats button").forEach((x) => x.classList.toggle("on", x === b));
      renderMenu(b.dataset.cat);
    }
  });
  $("review").addEventListener("click", openSheet);
  $("c-groups").addEventListener("change", (e) => {
    const i = e.target; if (!custom || !i.dataset.g) return;
    if (i.type === "radio") custom.sel[i.dataset.g] = i.value;
    else i.checked ? custom.sel[i.dataset.g].add(i.value) : custom.sel[i.dataset.g].delete(i.value);
    renderCustom();
  });
  $("c-minus").addEventListener("click", () => { custom.qty = Math.max(1, custom.qty - 1); renderCustom(); });
  $("c-plus").addEventListener("click", () => { custom.qty = Math.min(20, custom.qty + 1); renderCustom(); });
  $("c-add").addEventListener("click", addCustom);
  $("c-cancel").addEventListener("click", () => { $("csheet").hidden = true; custom = null; });
  $("csheet").addEventListener("click", (e) => { if (e.target === $("csheet")) { $("csheet").hidden = true; custom = null; } });
  $("fitonly").addEventListener("change", rerender);
  $("chat-open").addEventListener("click", () => { $("chat").hidden = !$("chat").hidden; if (!$("chat").hidden) $("chat-in").focus(); });
  $("chat-close").addEventListener("click", () => ($("chat").hidden = true));
  $("chat-form").addEventListener("submit", (e) => { e.preventDefault(); const t = $("chat-in").value.trim(); if (t) askChat(t); });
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

  // bridge for the audio menu (audiomenu.js): read the menu and drive the cart without touching the page's code
  window.CafeMenu = {
    items: () => menu, qty: itemQty, name: (code) => { const m = menu.find((x) => x.item_code === code); return m ? (m.name_ar || m.name_en) : code; },
    allergen: arAllergen, customisable: (code) => groupsOf(code).length > 0,
    add: (code) => changeQty(code, 1), remove: (code) => changeQty(code, -1),
    cart: () => [...cart.values()], totals: cartTotals, review: openSheet,
    confirm: async () => { await confirmOrder(); return !!current && !cart.size; },
  };

  boot();
}
