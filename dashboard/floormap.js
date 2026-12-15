// Live floor map shared by the dashboard and the judges panel. Pure rendering: tables + open staff alerts in, HTML out.
window.FloorMap = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // key -> Arabic label, icon, priority (higher = more urgent).
  // The SAME 7 states, names and colours as the table lamps (backend/lamps.py GROUPS, the Arduino LEDs and the
  // 3D lamps in Unity), so what staff see on the map is exactly what the lamp on the table shows.
  const STATUS = {
    problem:  { ar: "مشكلة", icon: "⚠️", rank: 7 },          // red, blinking: spill, lost item
    help:     { ar: "تحتاج موظف", icon: "🙋", rank: 6 },      // blue, blinking: call, bill, order ready, help at the door
    clean:    { ar: "تحتاج تنظيف", icon: "🧹", rank: 4 },     // yellow
    reserved: { ar: "محجوزة", icon: "📌", rank: 3 },          // purple
    busy:     { ar: "مشغولة", icon: "", rank: 2 },            // soft white
    free:     { ar: "متاحة", icon: "", rank: 1 },             // green
    off:      { ar: "مسكّرة", icon: "", rank: 0 },            // off: the café is closed
  };
  const ORDER = ["free", "busy", "help", "clean", "reserved", "problem", "off"];   // = lamps.py GROUPS order
  const SPOTS = [[14, 33], [38, 30], [63, 34], [84, 62], [22, 71], [51, 70]];   // old 6-table demo layout
  // Real Unity café (Cafe_v2, Blender metres X 0..14, Y -2..13): counter on top, main door + glass front, terrace below
  const CAFE = { T1: [1.7, 9.3], T4: [4.5, 9.3], T14: [9.5, 9.3], T7: [12.3, 9.3],
                 T2: [1.7, 5.9], T3: [4.5, 5.9], T5: [9.5, 5.9], T6: [12.3, 5.9],
                 T8: [3.0, 2.4], T9: [11.0, 2.4],
                 T10: [2.0, -2.0], T11: [4.4, -2.0], T12: [9.6, -2.0], T13: [12.0, -2.0] };
  const toPct = ([X, Y]) => [4 + (X / 14) * 92, 7 + ((12.6 - Y) / 15.2) * 84];
  const useCafe = (tables) => tables.length > 6 && tables.every((t) => CAFE[t.table_id]);

  // the lamp's own state (server, lamps.py) -> map state. When the server sends it, the map follows the lamp exactly.
  const FROM_LAMP = { free: "free", occupied: "busy", call: "help", bill: "help", ready: "help", dirty: "clean",
                      reserved: "reserved", paged: "reserved", spill: "problem", lost: "problem", problem: "problem", off: "off" };
  const LAMP_TEXT = { call: ["تنادي النادل", "🙋"], bill: ["طلبت الحساب", "🧾"], ready: ["الطلب جاهز", "🍽️"],
                      spill: ["انسكاب", "💧"], lost: ["غرض منسي", "👜"], problem: ["مشكلة بالطلب", "⚠️"], paged: ["محجوزة لمجموعة", "📟"] };

  function status(t, alerts = []) {
    const lk = t.lamp && FROM_LAMP[t.lamp.state];
    if (lk) {
      const [ar, icon] = LAMP_TEXT[t.lamp.state] || [];
      return { key: lk, ...STATUS[lk], ...(ar ? { ar, icon } : {}), ...(t.lamp.state === "bill" ? { why: "bill" } : {}) };
    }
    const mine = alerts.filter((a) => a.table_id === t.table_id);
    const has = (kind) => mine.some((a) => a.kind === kind);
    // same priority as the lamp: spill > call > bill > lost item > order ready > dirty > reserved > occupied > free
    const o = t.active_order || {};
    if (t.state === "Spill Alert") return { key: "problem", ...STATUS.problem, ar: "انسكاب", icon: "💧" };
    if (has("call_staff")) return { key: "help", ...STATUS.help, ar: "تنادي النادل" };
    if (has("bill_requested")) return { key: "help", ...STATUS.help, ar: "طلبت الحساب", icon: "🧾", why: "bill" };
    if (t.state === "Left Behind") return { key: "problem", ...STATUS.problem, ar: "غرض منسي", icon: "👜" };
    if (has("assist_door") || has("need")) return { key: "help", ...STATUS.help, icon: has("need") ? "🧸" : "♿" };
    if (o.prep_status === "ready" && o.status === "approved") return { key: "help", ...STATUS.help, ar: "الطلب جاهز", icon: "🍽️" };
    if (t.state === "Needs Cleaning") return { key: "clean", ...STATUS.clean };
    if (alerts.some((a) => a.reserved_table === t.table_id)) return { key: "reserved", ...STATUS.reserved };
    if (t.occupied || t.guests || t.state === "Occupied") return { key: "busy", ...STATUS.busy };
    return { key: "free", ...STATUS.free };
  }

  function spot(i, n) {
    if (n <= SPOTS.length) return SPOTS[i];
    const cols = Math.ceil(Math.sqrt(n * 1.6)), rows = Math.ceil(n / cols);
    return [((i % cols) + 0.5) * (100 / cols), 14 + (Math.floor(i / cols) + 0.5) * (76 / rows)];
  }

  function html(tables, alerts = [], { selected = "", flash = new Set(), closed = false } = {}) {
    const cafe = useCafe(tables);
    const nodes = tables.map((t, i) => {
      const s = closed ? { key: "off", ...STATUS.off } : status(t, alerts);
      const [x, y] = cafe ? toPct(CAFE[t.table_id]) : spot(i, tables.length);
      const seats = Math.max(1, Number(t.seats) || 2);
      const chairs = Array.from({ length: Math.min(seats, 10) }, (_, k) =>
        `<i class="fm-chair" style="--a:${Math.round((360 / Math.min(seats, 10)) * k + 45)}deg"></i>`).join("");
      return `<button type="button" class="fm-table ${cafe ? "fm-dense" : ""} st-${s.key} ${t.table_id === selected ? "sel" : ""} ${flash.has(t.table_id) ? "flash" : ""}"
          style="--x:${x}%;--y:${y}%;--s:${cafe ? Math.min(10, 6 + seats * 0.4) : Math.min(15, 10 + seats * 0.6)}" data-pick="${esc(t.table_id)}"
          aria-pressed="${t.table_id === selected}" aria-label="طاولة ${esc(t.table_id)}، ${esc(s.ar)}">
          ${chairs}<span class="fm-top"><span class="fm-no">${esc(t.table_id)}</span><span class="fm-sub">${t.guests || 0}/${seats}</span></span>
          ${s.icon ? `<span class="fm-badge" aria-hidden="true">${s.icon}</span>` : ""}<span class="fm-label">${esc(s.ar)}</span></button>`;
    }).join("");
    if (cafe) return `<div class="fm-zone fm-counter fm-c2">☕ الكاشير والمطبخ المفتوح</div>
      <div class="fm-zone fm-front"></div><div class="fm-zone fm-door fm-d2">المدخل</div>
      <div class="fm-zone fm-terrace">🌳 التراس</div>${nodes}`;
    return `<div class="fm-zone fm-window"></div><div class="fm-zone fm-counter">☕ الكاشير والمطبخ</div>
      <div class="fm-zone fm-door">المدخل</div>${nodes}`;
  }

  const legend = () => ORDER.map((k) => `<span class="st-${k}"><i></i>${STATUS[k].ar}</span>`).join("");

  // Most urgent thing on the floor, as a one-line banner ("الطاولة 5 تنادي النادل"). Empty string when calm.
  function banner(tables, alerts = []) {
    const urgent = tables.map((t) => ({ t, s: status(t, alerts) })).filter((x) => x.s.rank >= 4)
      .sort((a, b) => b.s.rank - a.s.rank);
    if (!urgent.length) return "";
    const { t, s } = urgent[0];
    const verb = { "انسكاب": "فيها انسكاب", "غرض منسي": "عليها غرض منسي", "الطلب جاهز": "طلبها جاهز للتسليم" }[s.ar] || s.ar;
    const call = alerts.find((a) => a.table_id === t.table_id);
    return `<div class="fm-banner st-${s.key}" role="status"><span aria-hidden="true">${s.icon}</span>
      <b>الطاولة ${esc(String(t.table_id).replace(/^T/, ""))} ${esc(verb)}</b>
      <span class="fm-banner-end">${urgent.length > 1 ? `<small>+${urgent.length - 1} طاولات بتحتاج انتباه</small>` : ""}
      ${call ? `<button type="button" class="btn approve small jbtn" data-alert-done="${esc(call.alert_id)}">تم ✓</button>` : ""}</span></div>`;
  }

  return { status, html, legend, banner };
})();
