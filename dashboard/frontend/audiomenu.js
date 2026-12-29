// Audio menu for blind / low-vision guests (order page).
// A big "🔊 المنيو الصوتي" button opens a panel with large buttons and keyboard keys:
// read the menu aloud (Arabic voice), move item by item or section by section, add to the order,
// hear the order, confirm it, and (where the browser supports it) speak commands instead.
// It talks to order.js only through window.CafeMenu (set near the end of order.js).
{
  const $ = (id) => document.getElementById(id);
  const S = window.speechSynthesis;
  const KEY = "smartcafe_audiomenu";
  let on = false, cats = [], ci = 0, ii = -1, voice = null, rec = null, listening = false, confirmArmed = false;

  // ---------- speech ----------
  function pickVoice() {
    const vs = S ? S.getVoices() : [];
    voice = vs.find((v) => /ar[-_]JO/i.test(v.lang))
      || vs.find((v) => /^ar/i.test(v.lang) && /natural|online|google/i.test(v.name))
      || vs.find((v) => /^ar/i.test(v.lang)) || null;
  }
  if (S) { pickVoice(); S.onvoiceschanged = pickVoice; }
  function say(text, then) {
    $("am-said").textContent = text;                 // also shown + announced to screen readers
    if (!S) { then && then(); return; }
    S.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = voice?.lang || "ar-JO"; if (voice) u.voice = voice;
    u.rate = Number($("am-rate").value) || 1;
    if (then) u.onend = then;
    S.speak(u);
  }
  const stop = () => { S && S.cancel(); };

  // ---------- menu data ----------
  const M = () => window.CafeMenu;
  function money(n) {
    const v = Math.round((Number(n) || 0) * 100), d = Math.floor(v / 100), q = v % 100;
    const dn = d === 0 ? "" : d === 1 ? "دينار" : d === 2 ? "دينارين" : `${d} ${d <= 10 ? "دنانير" : "دينار"}`;
    const qn = q ? `${q} قرش` : "";
    return [dn, qn].filter(Boolean).join(" و ") || "مجاناً";
  }
  function build() {
    const groups = new Map();
    for (const m of M().items()) {
      const c = m.category_ar || m.category_en || "أخرى";
      if (!groups.has(c)) groups.set(c, []);
      groups.get(c).push(m);
    }
    cats = [...groups].map(([name, items]) => ({ name, items }));
    ci = Math.min(ci, Math.max(0, cats.length - 1));
  }
  const cur = () => cats[ci]?.items[ii];
  const nm = (m) => m.name_ar || m.name_en;
  function describe(m, full = true) {
    const parts = [nm(m)];
    if (m.size && m.size !== "Std") parts.push(`حجم ${m.size}`);
    if (m.stock_status === "OUT") { parts.push("نفد حالياً"); return parts.join("، "); }
    parts.push(m.offer_pct ? `عليه عرض، السعر ${money(m.offer_price_jod)} بدل ${money(m.price_jod)}` : `السعر ${money(m.price_jod)}`);
    if (!full) return parts.join("، ");
    if (m.prep_min) parts.push(`بيجهز خلال ${m.prep_min === m.prep_max ? m.prep_min : m.prep_min + " لـ " + m.prep_max} دقايق`);
    const al = (m.allergens || []).map((a) => M().allergen(a));
    if (al.length) parts.push(`فيه ${al.join(" و ")}`);
    if (m.caffeine === "Yes") parts.push("فيه كافيين");
    const q = M().qty(m.item_code);
    if (q) parts.push(`عندك منه ${q} بطلبك`);
    return parts.join("، ");
  }

  // ---------- navigation ----------
  function readItem() {
    const m = cur();
    if (!m) return readCat();
    say(`${describe(m)}. ${ii + 1} من ${cats[ci].items.length}.`);
  }
  function readCat() {
    const c = cats[ci]; if (!c) return say("المنيو لسا ما تحمّل.");
    ii = -1;
    say(`قسم ${c.name}، فيه ${c.items.length} أصناف: ${c.items.map(nm).join("، ")}. اضغط التالي لتسمع كل صنف.`);
  }
  const repeat = () => (ii < 0 ? readCat() : readItem());
  function next() {
    if (!cats.length) return readCat();
    if (ii + 1 < cats[ci].items.length) { ii++; return readItem(); }
    if (ci + 1 < cats.length) { ci++; return readCat(); }
    ci = 0; ii = -1;
    say("هذا آخر المنيو. اضغط طلبي لتسمع طلبك، أو التالي لترجع من الأول.");
  }
  function prev() {
    if (ii > 0) { ii--; return readItem(); }
    if (ii === 0) return readCat();
    if (ci > 0) { ci--; ii = cats[ci].items.length - 1; return readItem(); }
    readCat();
  }
  function nextCat() { if (!cats.length) return readCat(); ci = (ci + 1) % cats.length; readCat(); }
  function prevCat() { if (!cats.length) return readCat(); ci = (ci - 1 + cats.length) % cats.length; readCat(); }
  function readAll() {                                 // whole menu, section after section
    let k = 0;
    const step = () => {
      if (!on || k >= cats.length) return;
      const c = cats[k++];
      say(`قسم ${c.name}: ${c.items.map((m) => describe(m, false)).join(". ")}.`, step);
    };
    step();
  }
  function add(n = 1) {
    const m = cur();
    if (!m) return say("اختار صنف أول بزر التالي، وبعدين اضغط أضف.");
    if (m.stock_status === "OUT") return say(`${nm(m)} نفد حالياً، جرّب صنف ثاني.`);
    for (let k = 0; k < (Number(n) || 1); k++) M().add(m.item_code);
    confirmArmed = false;
    const extra = M().customisable(m.item_code) ? " بالطريقة العادية. إذا بدك تعديل اكتبه بالملاحظة أو احكي للنادل." : ".";
    say(`أضفنا ${nm(m)}${extra} صار عندك منه ${M().qty(m.item_code)}.`);
  }
  function remove() {
    const m = cur(); if (!m) return say("اختار الصنف اللي بدك تشيله أول.");
    if (!M().qty(m.item_code)) return say(`${nm(m)} مش بطلبك.`);
    M().remove(m.item_code); confirmArmed = false;
    say(`شلنا واحد ${nm(m)}. صار عندك ${M().qty(m.item_code)}.`);
  }
  function readCart() {
    const lines = M().cart();
    if (!lines.length) return say("طلبك فاضي لسا.");
    const t = M().totals();
    say(`طلبك: ${lines.map((l) => `${l.qty} ${M().name(l.code)}${l.mods_ar ? "، " + l.mods_ar : ""}`).join("، ")}. المجموع ${money(t.total)}. لتأكيد الطلب اضغط أكّد الطلب.`);
  }
  function confirm() {
    const lines = M().cart();
    if (!lines.length) return say("طلبك فاضي، ما في إشي نأكده.");
    if (!confirmArmed) {                               // first press: open the review and read it; second press sends
      confirmArmed = true;
      M().review();
      const t = M().totals();
      return say(`رح نبعت ${t.n === 1 ? "صنف واحد" : t.n + " أصناف"} بمجموع ${money(t.total)}. اضغط أكّد الطلب مرة ثانية للإرسال.`);
    }
    confirmArmed = false;
    say("عم نبعت طلبك…");
    Promise.resolve(M().confirm()).then((ok) => say(ok
      ? "تم، بعتنا طلبك. رح نحكيلك لما يقرب يجهز، وفيك تضغط استدعاء النادل إذا احتجت إشي."
      : "ما قدرنا نبعت الطلب. جرّب كمان مرة أو اضغط استدعاء النادل."));
  }

  // ---------- voice commands (Chrome / Edge / Android) ----------
  const norm = (s) => String(s || "").replace(/[\u064B-\u0652\u0640]/g, "").replace(/[أإآ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي").toLowerCase().trim();
  function go(code) {                                  // make this product the current one
    for (let a = 0; a < cats.length; a++) {
      const b = cats[a].items.findIndex((m) => m.item_code === code);
      if (b >= 0) { ci = a; ii = b; return cats[a].items[b]; }
    }
    return null;
  }
  async function find(texts) {                          // the server knows the spellings (menu_match.py)
    try {
      const r = await fetch("/api/qr/find", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texts }) });
      return r.ok ? await r.json() : null;
    } catch { return null; }
  }
  function addAll(items) {                              // "اثنين لاتيه وكوكيز"
    if (items.length === 1) { go(items[0].item_code); return add(items[0].qty); }
    const got = [], gone = [];
    for (const it of items) {
      const m = go(it.item_code); if (!m) continue;
      if (m.stock_status === "OUT") { gone.push(nm(m)); continue; }
      for (let k = 0; k < it.qty; k++) M().add(m.item_code);
      got.push(`${it.qty} ${nm(m)}`);
    }
    confirmArmed = false;
    say([got.length ? `أضفنا ${got.join("، و")}.` : "", gone.length ? `نفد حالياً: ${gone.join("، ")}.` : "", "اضغط طلبي لتسمع طلبك."].filter(Boolean).join(" "));
  }
  async function command(heard) {
    const texts = (Array.isArray(heard) ? heard : [heard]).slice(0, 5), raw = texts[0], t = norm(raw);
    $("am-heard").textContent = "سمعت: " + raw;
    if (/وقف|اسكت|خلص/.test(t)) return stop();
    if (/كرر|عيد|مره كمان/.test(t)) return repeat();
    if (/اكد|ابعت|ارسل/.test(t) || (confirmArmed && /^(اه|ايوا|ايوه|نعم|تمام|اوكي)/.test(t))) return confirm();
    if (/طلبي|شو طلبت|السله/.test(t)) return readCart();
    const off = /شيل|احذف|الغي/.test(t);
    const wantsAdd = /ضيف|اضف|بدي|بدنا|اطلب|هات|اعطيني|عطيني/.test(t);
    if (wantsAdd && /^(ضيف|اضف|ضيفه|ضيفها|اضفه|بدي اياه|بدي ياه|بدي هاد|بدي هاي|ضيف هاد|ضيف هاي)$/.test(t)) return add();
    const c0 = cats.findIndex((x) => t.includes(norm(x.name)));
    const f = c0 >= 0 ? null : await find(texts);
    if (f && f.items.length) {
      $("am-heard").textContent = "سمعت: " + f.text;
      if (off) { go(f.items[0].item_code); return remove(); }
      if (wantsAdd || f.items.length > 1 || f.items[0].qty > 1) return addAll(f.items);
      go(f.items[0].item_code);
      return readItem();
    }
    if (off) return remove();
    if (f && f.options.length) {
      const names = f.options.map((code) => M().name(code));
      return say(`عنا ${names.length} أصناف قريبة: ${names.join("، ")}. احكي الاسم كامل.`);
    }
    // a product that was asked for and not recognised must never become the product that happens to be selected
    if (wantsAdd) return say(`سمعت: ${raw}، وما لقيته بالمنيو. جرّب تحكي اسم الصنف لحاله، أو اضغط التالي لتسمع الأصناف.`);
    if (/الكل|كل المنيو|اقرا المنيو/.test(t)) return readAll();
    if (/القسم التالي|قسم بعدو/.test(t)) return nextCat();
    if (/القسم السابق/.test(t)) return prevCat();
    if (/التالي|بعدو/.test(t)) return next();
    if (/السابق|قبلو|ارجع/.test(t)) return prev();
    const c = cats.findIndex((x) => t.includes(norm(x.name)));
    if (c >= 0) { ci = c; return readCat(); }
    say("ما فهمت عليك. احكي مثلاً: التالي، كرر، ضيف، طلبي، أكّد، أو اسم مشروب.");
  }
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  function listen() {
    if (!SR) return say("المتصفح ما بيدعم الأوامر الصوتية. استعمل الأزرار أو الأسهم بالكيبورد.");
    if (listening) { rec.stop(); return; }
    stop();
    rec = new SR(); rec.lang = "ar-JO"; rec.interimResults = false; rec.maxAlternatives = 5;
    rec.onresult = (e) => command([...e.results[0]].map((x) => x.transcript));
    rec.onerror = (e) => say(e.error === "not-allowed" ? "لازم تسمح للمايكروفون عشان الأوامر الصوتية." : "ما سمعت إشي، جرّب كمان مرة.");
    rec.onend = () => { listening = false; $("am-mic").classList.remove("on"); };
    listening = true; $("am-mic").classList.add("on"); rec.start();
  }

  // ---------- panel ----------
  function open(greet = true) {
    if (!M() || !M().items().length) return say("المنيو لسا بيتحمّل، استنى ثانية وجرّب.");
    on = true; build(); $("am").hidden = false; $("am-fab").setAttribute("aria-expanded", "true");
    try { localStorage.setItem(KEY, "1"); } catch { /* private */ }
    if (greet) say(`أهلاً فيك بالمنيو الصوتي. في ${cats.length} أقسام: ${cats.map((c) => c.name).join("، ")}. `
      + "اضغط التالي لتتنقل بين الأصناف، وأضف لتضيف الصنف لطلبك، وطلبي لتسمع طلبك. "
      + (SR ? "وفيك تضغط زر احكي وتحكي اسم المشروب." : ""));
  }
  function close() {
    on = false; stop(); $("am").hidden = true; $("am-fab").setAttribute("aria-expanded", "false");
    try { localStorage.removeItem(KEY); } catch { /* private */ }
  }

  const css = `
  .am-fab{display:block;width:100%;margin:4px 0 10px;border:0;border-radius:16px;padding:14px 18px;background:#111827;color:#fff;font:800 17px/1 inherit;box-shadow:0 6px 20px rgba(0,0,0,.35);min-height:52px}
  .am-fab:focus-visible,.am button:focus-visible{outline:4px solid #facc15;outline-offset:2px}
  .am{position:fixed;inset:auto 8px calc(8px + env(safe-area-inset-bottom,0px)) 8px;max-width:560px;margin:0 auto;z-index:14;background:#111827;color:#fff;border-radius:22px;padding:12px;box-shadow:0 12px 40px rgba(0,0,0,.5)}
  .am header{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
  .am header b{font-size:18px}
  .am-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
  .am button{border:0;border-radius:16px;min-height:60px;font:800 17px/1.2 inherit;background:#374151;color:#fff;cursor:pointer}
  .am .big{background:#facc15;color:#111827}
  .am .ok{background:#16a34a}
  .am #am-mic.on{background:#dc2626}
  .am-said{min-height:22px;margin:10px 2px 0;font-size:15px;line-height:1.5;color:#e5e7eb;max-height:72px;overflow:auto}
  .am-heard{font-size:13px;color:#9ca3af}
  .am label{display:flex;gap:8px;align-items:center;font-size:14px;color:#d1d5db;margin-top:8px}`;
  document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
  (document.querySelector("main") || document.body).insertAdjacentHTML("afterbegin", `
  <button type="button" class="am-fab" id="am-fab" aria-expanded="false" aria-controls="am"
    aria-label="المنيو الصوتي للمكفوفين. اضغط ليقرألك المنيو بصوت عالي">🔊 المنيو الصوتي (للمكفوفين)</button>`);
  document.body.insertAdjacentHTML("beforeend", `
  <section class="am" id="am" hidden role="region" aria-label="المنيو الصوتي">
    <header><b>🔊 المنيو الصوتي</b><button type="button" id="am-close" style="min-height:44px;padding:0 16px" aria-label="سكّر المنيو الصوتي">✕</button></header>
    <div class="am-grid">
      <button type="button" id="am-prev" aria-label="الصنف السابق">⏮ السابق</button>
      <button type="button" class="big" id="am-repeat" aria-label="كرر">🔁 كرر</button>
      <button type="button" id="am-next" aria-label="الصنف التالي">التالي ⏭</button>
      <button type="button" id="am-pcat" aria-label="القسم السابق">⏪ قسم</button>
      <button type="button" class="ok" id="am-add" aria-label="أضف الصنف لطلبي">➕ أضف</button>
      <button type="button" id="am-ncat" aria-label="القسم التالي">قسم ⏩</button>
      <button type="button" id="am-del" aria-label="شيل واحد من طلبي">➖ شيل</button>
      <button type="button" id="am-cart" aria-label="اقرأ طلبي">🛒 طلبي</button>
      <button type="button" id="am-all" aria-label="اقرأ المنيو كله">📜 الكل</button>
      <button type="button" id="am-mic" aria-label="احكي أمر صوتي">🎤 احكي</button>
      <button type="button" id="am-stop" aria-label="أوقف الصوت">⏹ أوقف</button>
      <button type="button" class="ok" id="am-confirm" aria-label="أكّد الطلب">✅ أكّد الطلب</button>
    </div>
    <label>سرعة الصوت <input type="range" id="am-rate" min="0.6" max="1.6" step="0.1" value="1"></label>
    <div class="am-said" id="am-said" aria-live="polite"></div>
    <div class="am-heard" id="am-heard"></div>
  </section>`);

  const act = { "am-prev": prev, "am-next": next, "am-repeat": repeat, "am-pcat": prevCat, "am-ncat": nextCat,
    "am-add": () => add(), "am-del": remove, "am-cart": readCart, "am-all": readAll, "am-mic": listen,
    "am-stop": stop, "am-confirm": confirm, "am-close": close };
  const ready = () => !!(M() && M().items().length);
  for (const [id, fn] of Object.entries(act)) $(id).addEventListener("click", () => (ready() || id === "am-close" ? fn() : say("المنيو لسا بيتحمّل، استنى ثانية وجرّب.")));
  $("am-fab").addEventListener("click", () => (on ? close() : open()));

  // keyboard (RTL): ← next, → previous, ↓/↑ section, Enter add, Space repeat, Delete remove, C my order, M speak
  document.addEventListener("keydown", (e) => {
    if (!on || /INPUT|TEXTAREA|SELECT|BUTTON/.test(e.target.tagName)) return;
    const map = { ArrowLeft: next, ArrowRight: prev, ArrowDown: nextCat, ArrowUp: prevCat, Enter: () => add(), " ": repeat,
      Delete: remove, c: readCart, m: listen };
    const fn = map[e.key]; if (fn && ready()) { e.preventDefault(); fn(); }
  });

  // speak the pager alert (almost ready / ready) while the audio menu is on
  const alertBox = $("alert");
  if (alertBox) new MutationObserver(() => {
    if (on && !alertBox.hidden) say(`${$("a-big").textContent}. ${$("a-sub").textContent}. رقم طلبك ${$("a-no").textContent}.`);
  }).observe(alertBox, { attributes: true, attributeFilter: ["hidden"] });

  // the menu arrives later (order.js boot); reopen the panel for a guest who used it last time
  const wait = setInterval(() => {
    if (!M() || !M().items().length) return;
    clearInterval(wait);
    try { if (localStorage.getItem(KEY)) open(false); } catch { /* private */ }
  }, 300);
}
