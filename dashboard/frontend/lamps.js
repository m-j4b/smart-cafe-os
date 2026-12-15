// Table lamps: what every table's lamp shows now (same as the 3D lamp in Unity and the Arduino LED), the legend,
// the Arduino link, and a test button for the installer / judges.
window.TableLamps = (() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  async function api(path, body) {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
    return r.json();
  }
  function style() {
    if (document.getElementById("lp-style")) return;
    const s = document.createElement("style");
    s.id = "lp-style";
    s.textContent = `
.lp{display:grid;gap:12px}
.lp-row{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.lp-t{display:flex;gap:10px;align-items:center;padding:8px 10px;border-radius:12px;background:rgba(127,127,127,.1)}
.lp-t small{display:block;opacity:.75;font-size:11.5px}
.lp-dot{width:22px;height:22px;border-radius:50%;flex:none;box-shadow:0 0 12px 3px var(--c);background:var(--c)}
.lp-dot.off{background:#333;box-shadow:inset 0 0 0 2px rgba(127,127,127,.5)}
.lp-dot.blink{animation:lpb 1s steps(2,start) infinite}.lp-dot.fast{animation:lpb .33s steps(2,start) infinite}
.lp-dot.pulse{animation:lpp 1.6s ease-in-out infinite}
@keyframes lpb{to{opacity:.15}}@keyframes lpp{50%{opacity:.35;transform:scale(.85)}}
.lp-leg{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;opacity:.9}
.lp-leg span{display:inline-flex;gap:6px;align-items:center;padding:3px 11px 3px 9px;border-radius:999px;border:1.5px solid var(--c);background:color-mix(in srgb,var(--c) 14%,transparent)}.lp-leg i{width:12px;height:12px;border-radius:50%;display:inline-block;flex:none;background:var(--c)}
.lp-bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;font-size:13px}
.lp-bar select,.lp-bar button{font:inherit;padding:5px 10px;border-radius:999px;border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit}`;
    document.head.appendChild(s);
  }
  function mount(el) {
    if (!el) return;
    style();
    el.innerHTML = `<div class="lp"><div class="lp-link" style="font-size:13px;font-weight:600"></div><div class="lp-row"></div><div class="lp-leg"></div>
      <div class="lp-bar"><span class="lp-ard"></span><span style="flex:1"></span>
        <select class="lp-tb"><option value="">كل الطاولات</option></select><select class="lp-st"></select>
        <button class="lp-go">💡 جرّب اللمبة</button><button class="lp-re">🔁 أعد الإرسال</button></div></div>`;
    const $ = (q) => el.querySelector(q);
    let filled = false, shared = 0;
    const row = (lamps) => {
      $(".lp-row").innerHTML = lamps.map((l) => `<div class="lp-t"><span class="lp-dot ${esc(l.pattern)} ${l.state === "off" ? "off" : ""}" style="--c:${esc(l.hex)}"></span>
        <div><b>${esc(l.table)}</b> ${l.test ? "🧪" : ""}<small>${esc(l.ar)}${l.why ? " · " + esc(l.why) : ""}</small></div></div>`).join("");
    };
    // On the dashboard the floor map and this strip draw from ONE answer (/api/tables, each table with its lamp),
    // at the same moment, so they always agree. /api/lamps then only adds the legend and the Unity/Arduino link.
    document.addEventListener("tables:update", (e) => {
      const ts = (e.detail?.tables || []).filter((t) => t.lamp);
      if (!ts.length) return;
      shared = Date.now();
      row(ts.map((t) => ({ table: t.table_id, ...t.lamp })).sort((a, b) =>
        Number(String(a.table).replace(/\D/g, "")) - Number(String(b.table).replace(/\D/g, ""))));
    });
    async function load() {
      let v; try { v = await api("/api/lamps"); } catch { return; }
      if (Date.now() - shared > 12000) row(v.lamps);     // a page without the floor map: the lamps' own answer
      $(".lp-leg").innerHTML = v.legend.map((g) => `<span style="--c:${esc(g.hex)}"><i></i>${esc(g.ar)}${g.pattern !== "solid" ? " (بتومض)" : ""}</span>`).join("");
      const k = v.link || {};
      $(".lp-link").innerHTML = `${k.unity ? "🎮 يونيتي متصل" : "⚠️ يونيتي مش متصل: الداشبورد بيشغّل محاكاته لحاله لحد ما يتصل"} · `
        + (k.vision_live ? `📷 الكاميرات (YOLO) بتقرر حالة ${(k.camera_tables || []).length} طاولة، والباقي من مشهد يونيتي` : "📷 الكاميرات مش شغالة هلأ (لازم بث يونيتي + YOLO)")
        + (k.yolo_error ? ` · ${esc(k.yolo_error)}` : "");
      const a = v.arduino;
      $(".lp-ard").textContent = a.enabled ? (a.connected ? `🔌 أردوينو متصل على ${a.port}${a.board ? " · " + a.board : ""} · ${a.lines_sent} أمر` : `🔌 أردوينو ${a.port} مش متصل${a.error ? ": " + a.error : ""}`)
        : "🔌 أردوينو مش مفعّل (CAFE_ARDUINO_PORT) · اللمبات شغالة بيونيتي والداشبورد";
      if (!filled) {
        filled = true;
        $(".lp-tb").innerHTML += v.lamps.map((l) => `<option>${esc(l.table)}</option>`).join("");
        $(".lp-st").innerHTML = v.legend.map((g) => `<option value="${esc(g.state)}">${esc(g.ar)}</option>`).join("");
      }
    }
    const both = () => { shared = 0; load(); window.loadAll?.(); };
    $(".lp-go").onclick = async () => { try { await api("/api/lamps/test", { table: $(".lp-tb").value || null, state: $(".lp-st").value, seconds: 8 }); both(); } catch (e) { alert(e.message); } };
    $(".lp-re").onclick = async () => { await api("/api/lamps/resend", {}); both(); };
    load(); setInterval(load, 1500);
  }
  return { mount };
})();
