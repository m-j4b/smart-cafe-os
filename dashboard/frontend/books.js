// The agent's books: daily / weekly / monthly reports, money (revenue, costs, profit, waste) and staff performance.
// Saved by the server to data/reports.xlsx (Daily, Weekly, Monthly, Finance, Staff). Mount: Books.mount(el)
window.Books = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (path, body) => {
    const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || r.statusText);
    return j;
  };
  const jod = (v) => (v == null ? "-" : Number(v).toLocaleString("en", { maximumFractionDigits: 0 }));
  const TABS = [["days", "📅 يومي"], ["weekly", "🗓️ أسبوعي"], ["monthly", "📆 شهري"], ["finance", "💰 المالي"], ["staff", "🧑‍🍳 أداء الموظفين"], ["files", "📄 ملفات التقارير"]];
  let css = false;
  function style() {
    if (css) return; css = true;
    const s = document.createElement("style");
    s.textContent = `.bk{display:grid;gap:12px;font-size:14px}
.bk-top{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.bk-k{border-radius:12px;padding:9px 11px;background:rgba(127,127,127,.1)}.bk-k b{display:block;font:800 22px/1.2 var(--f-head,inherit)}.bk-k span{font-size:12px;opacity:.8}
.bk-k.good b{color:#16a34a}.bk-k.bad b{color:#dc2626}
.bk-tabs{display:flex;flex-wrap:wrap;gap:6px}.bk button{border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit;border-radius:999px;padding:7px 12px;font:600 13px/1 inherit;cursor:pointer}
.bk button.on{background:#2f6bff;border-color:#2f6bff;color:#fff}.bk a.btn{border-radius:999px;padding:7px 12px;background:#16a34a;color:#fff;text-decoration:none;font:600 13px/1 inherit}
.bk-wrap{overflow:auto;max-height:430px;border:1px solid rgba(127,127,127,.25);border-radius:12px}
.bk table{width:100%;border-collapse:collapse;font-size:12.5px}.bk th{position:sticky;top:0;background:var(--panel,#f6efe4);z-index:1}
.bk td,.bk th{padding:6px 8px;border-bottom:1px solid rgba(127,127,127,.2);text-align:right;white-space:nowrap}
.bk td.neg{color:#dc2626;font-weight:700}.bk td.pos{color:#16a34a;font-weight:700}.bk tr.sim td{opacity:.65}
.bk-notes{display:grid;gap:4px;font-size:13px}.bk-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.bk-muted{opacity:.7;font-size:12.5px}`;
    document.head.appendChild(s);
  }
  function table(cols, rows, rowCls) {
    return `<div class="bk-wrap"><table><tr>${cols.map(([, l]) => `<th>${l}</th>`).join("")}</tr>${rows.map((r) => `<tr class="${rowCls ? rowCls(r) : ""}">${cols.map(([k, , f]) => {
      const v = r[k]; const cls = k === "net_profit_jod" ? (v < 0 ? "neg" : "pos") : "";
      return `<td class="${cls}">${esc(f ? f(v, r) : v ?? "-")}</td>`;
    }).join("")}</tr>`).join("")}</table></div>`;
  }
  function mount(el) {
    style();
    let tab = "days", data = null;
    el.innerHTML = `<div class="bk"><div class="bk-top"></div><div class="bk-notes"></div>
      <div class="bk-row"><div class="bk-tabs"></div><span style="flex:1"></span>
        <button class="bk-today">🧾 سكّر حسابات اليوم لحد هلأ</button><button class="bk-week">📈 تقرير أسبوعي</button><button class="bk-month">📆 تقرير شهري</button>
        <button class="bk-fill" title="بعد ما تعمل محاكاة أسابيع من قسم الحركة">⏩ عبّي الأيام السابقة من المحاكاة السريعة</button>
        <a class="btn" href="/api/reports/books.xlsx">⬇️ تنزيل Excel</a></div>
      <div class="bk-msg bk-muted"></div><div class="bk-body"></div></div>`;
    const $ = (s) => el.querySelector(s);
    $(".bk-tabs").innerHTML = TABS.map(([k, l]) => `<button data-tab="${k}">${l}</button>`).join("");
    const msg = (t) => ($(".bk-msg").textContent = t);
    function render() {
      if (!data) return;
      el.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
      const m = (data.monthly || [])[0], d = (data.days || [])[0];
      $(".bk-top").innerHTML = [
        ["آخر يوم مسجّل", d ? `${d.weekday_ar} ${d.date}` : "-", ""], ["مبيعات آخر يوم", d ? jod(d.revenue_jod) + " د.أ" : "-", ""],
        ["صافي آخر يوم", d ? jod(d.net_profit_jod) + " د.أ" : "-", d && d.net_profit_jod < 0 ? "bad" : "good"],
        [m ? `مبيعات ${m.period}` : "الشهر", m ? jod(m.revenue_jod) + " د.أ" : "-", ""],
        [m ? `صافي ${m.period}` : "صافي الشهر", m ? jod(m.net_profit_jod) + " د.أ" : "-", m && m.net_profit_jod < 0 ? "bad" : "good"],
        ["الهامش", m ? m.margin_pct + "%" : "-", ""]].map(([l, v, c]) => `<div class="bk-k ${c}"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("");
      $(".bk-notes").innerHTML = (data.notes || []).map((n) => `<div>🤖 ${esc(n)}</div>`).join("") || `<span class="bk-muted">الوكيل بيسكّر حسابات كل يوم لحاله وقت الإغلاق، وبيكتب تقرير أسبوعي كل جمعة وتقرير شهري آخر الشهر.</span>`;
      const sim = (r) => (r.source === "محاكاة سريعة" ? "sim" : "");
      const money = (v) => jod(v);
      let html = "";
      if (tab === "days") html = table([["date", "التاريخ"], ["weekday_ar", "اليوم"], ["source", "المصدر"], ["guests", "زباين"], ["orders", "طلبات"],
        ["avg_ticket_jod", "معدل الفاتورة", (v) => (v ? Number(v).toFixed(2) : "-")], ["revenue_jod", "المبيعات", money], ["net_profit_jod", "الصافي", money],
        ["margin_pct", "الهامش %"], ["avg_wait_min", "انتظار (د)"], ["walkouts", "طلعوا زعلانين"], ["wrong_orders", "طلب غلط"], ["spills", "انسكاب"]], data.days || [], sim);
      else if (tab === "weekly" || tab === "monthly") html = table([["period", "الفترة"], ["days", "أيام"], ["real_days", "حقيقية"], ["guests", "زباين"],
        ["avg_guests_day", "زباين/يوم"], ["revenue_jod", "المبيعات", money], ["cogs_jod", "المواد", money], ["waste_jod", "الهدر", money],
        ["wages_jod", "رواتب", money], ["net_profit_jod", "الصافي", money], ["margin_pct", "الهامش %"], ["best_day", "أحسن يوم"]], data[tab] || []);
      else if (tab === "finance") html = table([["date", "التاريخ"], ["revenue_jod", "المبيعات", money], ["water_jod", "مي", money], ["cogs_jod", "تكلفة المواد", money],
        ["gross_profit_jod", "ربح إجمالي", money], ["waste_jod", "هدر", money], ["compensation_jod", "تعويض", money], ["wages_jod", "رواتب", money],
        ["rent_utilities_jod", "إيجار وخدمات", money], ["card_fees_jod", "عمولة بطاقات", money], ["net_profit_jod", "الصافي", money],
        ["purchases_jod", "مشتريات", money], ["upsell_jod", "من الاقتراحات", money]], data.days || [], sim)
        + `<div class="bk-muted">الرواتب والإيجار من شيت المالك data/cafe_info.xlsx (Costs): أجر ${esc(data.costs.wage_per_staff_day)} د.أ × ${esc(data.costs.staff_count)} موظفين، إيجار ${esc(data.costs.rent_per_day)}، خدمات ${esc(data.costs.utilities_per_day)} باليوم. الأيام الباهتة تقدير من المحاكاة السريعة.</div>`;
      else if (tab === "staff") html = table([["staff_id", "الموظف"], ["label_ar", "الدور"], ["days", "أيام"], ["prepared", "حضّر"], ["delivered", "نزّل طلبات"],
        ["orders_taken", "أخذ طلبات"], ["cleanings", "نظّف"], ["bills", "فواتير"], ["calls", "نداءات"], ["duties", "مهام هدوء"], ["tables_served", "طاولات"],
        ["breaks", "بريكات"], ["watch_cards", "تنبيهات ساعة"], ["avg_ack_min", "سرعة الرد (د)"]], data.staff || [])
        + `<div class="bk-muted">الأرقام من الكاميرا (يولو، حسب لون الزي) ومن ساعة كل موظف. للمتابعة والتحسين، مش للعقاب.</div>`;
      else html = `<div class="bk-notes">${(data.files || []).map((f) => `<a href="/api/shift/reports/${encodeURIComponent(f)}" target="_blank">${f.includes("month") ? "📆" : f.includes("week") ? "📈" : "📄"} ${esc(f)}</a>`).join("") || "لسا ما في ملفات"}</div>`;
      $(".bk-body").innerHTML = html || `<span class="bk-muted">لسا ما في أيام مسجلة. شغّل يوم وخليه يسكّر، أو اضغط «سكّر حسابات اليوم لحد هلأ».</span>`;
    }
    async function load() {
      try {
        data = await api("/api/reports/books");
        const s = await api("/api/shift/state").catch(() => ({}));
        data.files = s.reports || [];
        render();
      } catch { /* server down */ }
    }
    el.addEventListener("click", async (e) => {
      const b = e.target.closest("button"); if (!b) return;
      try {
        if (b.dataset.tab) { tab = b.dataset.tab; render(); return; }
        if (b.classList.contains("bk-today")) { const r = await api("/api/reports/books/today", {}); msg(`✓ سكّرت حسابات ${r.day.date}: مبيعات ${jod(r.day.revenue_jod)} د.أ، صافي ${jod(r.day.net_profit_jod)} د.أ`); }
        if (b.classList.contains("bk-week") || b.classList.contains("bk-month")) {
          const r = await api("/api/reports/books/period", { kind: b.classList.contains("bk-week") ? "week" : "month" }); window.open(r.url, "_blank"); msg("✓ " + r.file);
        }
        if (b.classList.contains("bk-fill")) { const r = await api("/api/reports/books/fill", {}); msg(r.added ? `✓ انضاف ${r.added} يوم من المحاكاة السريعة (مكتوب جنبهم إنهم تقدير)` : "ما في أيام محاكاة سريعة: اعمل محاكاة أسابيع أول"); }
      } catch (err) { msg("⚠️ " + err.message); }
      load();
    });
    load(); setInterval(load, 15000);
  }
  return { mount };
})();
