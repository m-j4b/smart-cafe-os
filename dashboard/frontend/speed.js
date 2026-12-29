// Café speed ×1 ×2: the server's clock and the 3D scene change together. Measured with YOLO running, the table
// states were wrong 4% of the time at ×1, 7-9% at ×2, 9-16% at ×3 and 18% at ×4, so nothing faster is offered here.
(() => {
  const inSim = location.pathname.startsWith("/sim");
  if (inSim && window.top !== window) return;               // the small café inside the dashboard: use the dashboard's buttons
  const host = document.getElementById("speed-slot") || document.body;
  const box = document.createElement("div");
  box.id = "cafe-speed"; box.dir = "rtl"; box.setAttribute("role", "group"); box.setAttribute("aria-label", "سرعة الكافيه");
  const css = document.createElement("style");
  css.textContent = `#cafe-speed{display:inline-flex;align-items:center;gap:4px;padding:4px 8px;border-radius:12px;background:#141a30;color:#dfe6ff;font:600 13px system-ui}
    #cafe-speed[hidden]{display:none}
    #cafe-speed button{min-width:40px;min-height:32px;border:0;border-radius:9px;background:#26304f;color:#dfe6ff;font:700 14px system-ui;cursor:pointer}
    #cafe-speed button[aria-pressed=true]{background:#16a34a;color:#fff}
    #cafe-speed button:focus-visible{outline:3px solid #60a5fa}
    ${host === document.body ? "#cafe-speed{position:fixed;right:14px;bottom:14px;z-index:70;box-shadow:0 6px 20px rgba(0,0,0,.4)}" : ""}`;
  document.head.appendChild(css);
  box.innerHTML = `<span>⏩ السرعة</span>` + [1, 2].map((n) => `<button type="button" data-n="${n}" aria-pressed="false">×${n}</button>`).join("");
  box.hidden = true;
  host.appendChild(box);
  const show = (n) => box.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(+b.dataset.n === n)));
  async function poll() {
    try {
      const d = (await (await fetch("/api/live/kpis")).json()).day || {};
      box.hidden = !["running", "paused"].includes(d.status);
      show(d.speed);
    } catch { /* server closed */ }
  }
  box.addEventListener("click", async (e) => {
    const n = +(e.target.dataset?.n || 0); if (!n) return;
    show(n);
    await fetch("/api/judges/day", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "speed", speed: n }) }).catch(() => {});
    e.target.blur();                                        // the keyboard goes back to the 3D scene
    poll();
  });
  poll(); setInterval(poll, 3000);
})();
