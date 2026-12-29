// The café's stock room: raw ingredients, what is coming from which supplier and when, purchase orders waiting for
// the manager (planned or emergency), this week's delivery calendar, tomorrow's bakery order and today's waste.
// StockRoom.mount(el). Data: /api/stock + /api/purchase_orders.
window.StockRoom = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  };
  const ST = { OUT: ["نفد", "bad"], CRITICAL: ["حرج", "bad"], LOW: ["منخفض", "warn"], OK: ["متوفر", "ok"] };
  const KIND = { planned: ["📅 توريد مجدول", "blue"], emergency: ["🚨 طوارئ", "bad"], standing: ["🥐 طلبية ثابتة", "ok"] };
  const POST = { draft: ["بانتظار موافقتك", "warn"], ordered: ["مؤكدة مع المورد", "blue"], delayed: ["المورد متأخر", "bad"], delivered: ["وصلت", "ok"], rejected: ["مرفوضة", "bad"] };
  let css = false;
  function style() {
    if (css) return; css = true;
    const s = document.createElement("style");
    s.textContent = `
.sr{display:grid;gap:12px}
.sr-top{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.sr-k{border-radius:14px;padding:10px 12px;background:rgba(127,127,127,.12);display:grid;gap:2px}
.sr-k b{font:800 24px/1.1 var(--f-head,inherit)}.sr-k small{opacity:.75;font-size:12px}
.sr-k.bad{background:#dc26261f}.sr-k.warn{background:#f59e0b1f}
.sr-cols{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:12px}
@media(max-width:1000px){.sr-cols{grid-template-columns:1fr}}
.sr-box{border:1px solid rgba(127,127,127,.3);border-radius:12px;padding:10px;display:grid;gap:8px;align-content:start}
.sr-box h4{margin:0;font-size:14px;display:flex;justify-content:space-between;gap:8px;align-items:center}
.sr-tbl{width:100%;border-collapse:collapse;font-size:13px}
.sr-tbl th{font-size:12px;opacity:.75;text-align:start;padding:4px 6px;border-bottom:1px solid rgba(127,127,127,.3)}
.sr-tbl td{padding:5px 6px;border-bottom:1px solid rgba(127,127,127,.12);vertical-align:top}
.sr-tbl tr.bad td{background:#dc262612}.sr-tbl tr.warn td{background:#f59e0b10}
.sr-wrap{max-height:430px;overflow:auto}
.sr-tag{border-radius:999px;padding:2px 8px;font-size:11.5px;font-weight:700;background:rgba(127,127,127,.18);white-space:nowrap}
.sr-tag.ok{background:#16a34a33}.sr-tag.warn{background:#f59e0b33}.sr-tag.bad{background:#dc262633}.sr-tag.blue{background:#3b82f633}
.sr-po{border-radius:12px;padding:8px 10px;background:rgba(127,127,127,.08);display:grid;gap:4px;font-size:13px}
.sr-po.emergency{background:#dc262614;border:1px solid #dc262655}
.sr-po ul{margin:0;padding-inline-start:18px;font-size:12.5px;opacity:.9}
.sr-btns{display:flex;gap:6px;flex-wrap:wrap}
.sr button,.sr a.sr-btn{border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit;border-radius:999px;padding:6px 12px;font:600 12.5px/1 inherit;cursor:pointer;text-decoration:none}
.sr button.yes{background:#16a34a;border-color:#16a34a;color:#fff}
.sr button.on{background:#2f6bff;border-color:#2f6bff;color:#fff}
.sr-week{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px}
.sr-day{border-radius:10px;padding:6px;background:rgba(127,127,127,.08);font-size:11.5px;display:grid;gap:3px;align-content:start}
.sr-day b{font-size:12.5px}.sr-day.today{outline:2px solid #2f6bff}
.sr-day span{border-radius:6px;padding:2px 4px;background:rgba(127,127,127,.15)}
.sr-small{font-size:12.5px;opacity:.85}
.sr-bar{height:6px;border-radius:3px;background:rgba(127,127,127,.2);overflow:hidden;min-width:60px}
.sr-bar i{display:block;height:100%}`;
    document.head.appendChild(s);
  }
  const days = (d) => d >= 99 ? "+99" : d >= 10 ? Math.round(d) : d.toFixed(1);

  function mount(el) {
    if (!el) return;
    style();
    let filter = "attention", last = null, pos = [];
    el.innerHTML = `<div class="sr">
      <div class="sr-top"></div>
      <div class="sr-cols">
        <div class="sr-box"><h4><span>📦 المواد الخام</span><span class="sr-btns">
          <button data-f="attention" class="on">اللي بدها انتباه</button><button data-f="all">الكل</button>
          <a class="sr-btn" href="/api/stock/export.xlsx">⬇️ شيت Excel</a>
          <button data-reset title="مخزون افتتاحي جديد من شيت المخزون، ويلغي الطلبيات القديمة اللي ما انوقّعت">♻️ إعادة ضبط المخزون</button></span></h4>
          <div class="sr-wrap"><table class="sr-tbl"><thead><tr><th>المادة</th><th>الموجود</th><th>الاستهلاك/يوم</th>
          <th>يكفي</th><th>الحالة</th><th>التوريد</th></tr></thead><tbody></tbody></table></div></div>
        <div class="sr-box"><h4>🧾 طلبيات الشراء</h4><div class="sr-pos"></div></div>
      </div>
      <div class="sr-box"><h4>🚚 جدول التوريد هالأسبوع <span class="sr-small">الوكيل بيطلب قبل كل موعد بمدة التوريد، طلبية وحدة لكل مورد</span></h4><div class="sr-week"></div></div>
      <div class="sr-cols">
        <div class="sr-box"><h4>🥐 طلبية المخبز الجاية (ثابتة 06:30)</h4><div class="sr-bake sr-small"></div></div>
        <div class="sr-box"><h4>🗑️ الهدر</h4><div class="sr-waste sr-small"></div></div>
      </div>
      <div class="sr-box"><h4><span>🤝 شو بينطلب مع شو <span class="sr-small sr-pinfo"></span></span>
        <a class="sr-btn" href="/api/pairings/export.xlsx">⬇️ شيت السيناريوهات</a></h4>
        <div class="sr-pairs sr-small"></div></div>
    </div>`;
    el.querySelectorAll("[data-f]").forEach((b) => b.onclick = () => {
      filter = b.dataset.f;
      el.querySelectorAll("[data-f]").forEach((x) => x.classList.toggle("on", x === b));
      render();
    });

    el.querySelector("[data-reset]").onclick = async (e) => {
      if (!confirm("إعادة ضبط المخزون؟\nبيرجع كل مادة لمخزون افتتاحي كافي حسب الاستهلاك، وبتنلغى طلبيات الشراء القديمة اللي ما انوقّعت.")) return;
      e.target.disabled = true;
      try {
        const r = await api("/api/stock/reset", {});
        e.target.textContent = `✓ تم · نفد ${r.summary.OUT} · ألغينا ${r.cancelled_pos.length} طلبية`;
        await load();
      } catch (err) { e.target.textContent = "ما زبطت: " + err.message; }
      setTimeout(() => { e.target.disabled = false; e.target.textContent = "♻️ إعادة ضبط المخزون"; }, 4000);
    };

    function render() {
      const v = last;
      if (!v) return;
      const s = v.summary;
      el.querySelector(".sr-top").innerHTML = [
        ["قيمة المخزون", `${v.value_jod.toFixed(0)} JOD`, `${v.items.length} مادة خام`, ""],
        ["بدها انتباه", s.OUT + s.CRITICAL + s.LOW, `نفد ${s.OUT} · حرج ${s.CRITICAL} · منخفض ${s.LOW}`, s.OUT + s.CRITICAL ? "bad" : s.LOW ? "warn" : ""],
        ["زبائن اليوم", v.guests_today, "الاستهلاك بيتعلّم منهم", ""],
        ["هدر اليوم", `${v.waste_today_jod.toFixed(2)} JOD`, `الأسبوع ${v.waste_week_jod.toFixed(2)} JOD`, v.waste_today_jod > 5 ? "warn" : ""],
        ["طوارئ اليوم", v.emergencies_today.length, v.emergencies_today.length ? v.emergencies_today.map((e) => e.po_id).join("، ") : "ولا مندوب طوارئ", v.emergencies_today.length ? "bad" : ""],
      ].map(([l, b, sm, c]) => `<div class="sr-k ${c}"><small>${l}</small><b>${esc(b)}</b><small>${esc(sm)}</small></div>`).join("");
      const rows = v.items.filter((r) => filter === "all" || r.status !== "OK" || r.incoming.length);
      el.querySelector("tbody").innerHTML = rows.map((r) => {
        const [t, c] = ST[r.status];
        const pct = Math.max(4, Math.min(100, r.cover_days / 5 * 100));
        const col = r.status === "OK" ? "#16a34a" : r.status === "LOW" ? "#f59e0b" : "#dc2626";
        const inc = r.incoming.map((a) => `${a.qty_label} ${a.status === "draft" ? "(مسودة)" : ""} ${a.when}`).join("<br>");
        return `<tr class="${c === "ok" ? "" : c}"><td><b>${esc(r.name_ar)}</b><br><small class="sr-small">${esc(r.supplier_ar)}</small></td>
          <td>${esc(r.on_hand_label)}</td><td>${esc(r.daily_label)}</td>
          <td>${days(r.cover_days)} يوم<div class="sr-bar"><i style="width:${pct}%;background:${col}"></i></div>${r.runs_out_today ? `<small>يخلص ${esc(r.runs_out)}</small>` : ""}</td>
          <td><span class="sr-tag ${c}">${t}</span></td>
          <td class="sr-small">${inc || `القادم ${esc(r.next_slot || "-")}`}</td></tr>`;
      }).join("") || `<tr><td colspan="6">كل المواد متوفرة وتغطيتها كافية ✓</td></tr>`;
      const open = pos.filter((p) => ["draft", "ordered", "delayed"].includes(p.status));
      const done = pos.filter((p) => p.status === "delivered").slice(0, 4);
      el.querySelector(".sr-pos").innerHTML = (open.length ? open : []).concat(done).map((p) => {
        const [k, kc] = KIND[p.kind] || ["طلبية", ""];
        const [st, sc] = POST[p.status] || [p.status_ar, ""];
        return `<div class="sr-po ${p.kind === "emergency" ? "emergency" : ""}">
          <div class="sr-btns"><b>${esc(p.po_id)}</b><span class="sr-tag ${kc}">${k}</span><span class="sr-tag ${sc}">${st}</span></div>
          <div>${esc(p.supplier)} · ${p.status === "delivered" ? "وصلت" : `التوصيل ${esc(p.eta_label || "-")}`} · <b>${p.total_cost_jod.toFixed(2)} JOD</b>${p.fee_jod ? ` (منها رسوم مندوب ${p.fee_jod})` : ""}</div>
          <div class="sr-small">${p.items.map((l) => `${esc(l.name_ar || l.name_en)} ${esc(l.qty_label || l.qty)}`).join(" · ")}</div>
          ${p.approved_by && p.status !== "draft" ? `<div class="sr-small">✍️ وافق: <b>${esc(p.approved_by === "manager" ? "المدير" : p.approved_by)}</b>${p.decision_note ? ` · ${esc(p.decision_note)}` : ""}</div>` : ""}
          ${p.status === "draft" && p.reason_lines?.length ? `<ul>${p.reason_lines.slice(0, 4).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
          ${p.status === "draft" ? `<div class="sr-btns"><button class="yes" data-ok="${esc(p.po_id)}">✓ موافقة</button><button data-no="${esc(p.po_id)}">✗ رفض</button></div>` : ""}
        </div>`;
      }).join("") || `<div class="sr-small">ما في طلبيات مفتوحة. الوكيل بيجهّز الطلبية قبل موعد كل مورد.</div>`;
      el.querySelectorAll("[data-ok]").forEach((b) => b.onclick = () => act(`/api/purchase_orders/${b.dataset.ok}/approve`, { note: "موافقة المدير" }));
      el.querySelectorAll("[data-no]").forEach((b) => b.onclick = () => act(`/api/purchase_orders/${b.dataset.no}/reject`, { note: "رفض المدير" }));
      el.querySelector(".sr-week").innerHTML = v.week.map((d, i) => `<div class="sr-day ${i ? "" : "today"}"><b>${esc(d.weekday_ar)}</b>
        <small>~${d.expected_guests} زبون</small>${d.suppliers.filter((x) => x.id !== "S03").map((x) => `<span>${esc(x.time)} ${esc(x.name_ar)}</span>`).join("") || "<small>ما في توريد</small>"}</div>`).join("");
      el.querySelector(".sr-bake").innerHTML = v.standing.length
        ? v.standing.map((x) => `${esc(x.name_ar.split(" (")[0])}: <b>${esc(x.label)}</b>`).join(" · ") + "<br><small>محسوبة على زحمة بكرة المتوقعة + 10%، ناقص اللي لسا صالح</small>"
        : "بتنحسب عند إغلاق اليوم حسب زحمة بكرة المتوقعة.";
      el.querySelector(".sr-waste").innerHTML = v.waste_today.length
        ? v.waste_today.map((w) => `${esc(w.name_ar)} ${esc(w.label)} · ${esc(w.reason)} (${w.cost_jod.toFixed(2)} JOD)`).join("<br>")
        : "ما في هدر اليوم ✓";
    }
    async function act(path, body) {
      try { await api(path, body); } catch (e) { alert(e.message); }
      load();
    }
    let pairs = null;
    function renderPairs() {
      if (!pairs) return;
      const src = pairs.by_source || {};
      el.querySelector(".sr-pinfo").textContent = `· بيتعلم من ${pairs.orders} طلب (سيناريوهات ${src.seed || 0} · محاكاة ${src.sim || 0} · حقيقي ${src.live || 0})`;
      el.querySelector(".sr-pairs").innerHTML = pairs.pairs.slice(0, 12).map((p) =>
        `<div>${esc(p.item)} ← <b>${esc(p.with)}</b> · ${p.confidence_pct}% من المرات${p.reason_ar ? " · " + esc(p.reason_ar) : ""}</div>`).join("")
        + `<small>الترشيحات بالمنيو الرقمي بتعتمد على هالأرقام، وبتتحدث مع كل طلب.</small>`;
    }
    async function load() {
      try {
        api("/api/pairings").then((p) => { pairs = p; renderPairs(); }).catch(() => {});
        [last, pos] = await Promise.all([api("/api/stock"), api("/api/purchase_orders")]);
        pos = Array.isArray(pos) ? pos : (pos.purchase_orders || pos.items || []);
        render();
      } catch { /* server restarting */ }
    }
    load();
    setInterval(load, 5000);
  }
  return { mount };
})();
