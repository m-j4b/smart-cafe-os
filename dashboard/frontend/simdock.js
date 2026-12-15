// The 3D café (Unity WebGL at /sim/) lives inside the dashboard: always loaded and always rendering
// (a hidden tab or display:none freezes Unity and its camera stream), small in the corner, big on demand.
(() => {
  if (window.top !== window) return;                       // never nest inside itself
  const KEY = "sim-dock";
  fetch("/sim/index.html", { method: "HEAD" }).then((r) => {
    if (!r.ok) return;
    const css = document.createElement("style");
    css.textContent = `
      .sd{position:fixed;left:14px;bottom:14px;z-index:60;width:340px;height:226px;border-radius:14px;overflow:hidden;
          box-shadow:0 10px 30px rgba(0,0,0,.45);background:#0b1020;border:1px solid rgba(255,255,255,.12);transition:all .25s}
      .sd.big{left:3vw;bottom:3vh;width:94vw;height:88vh}
      .sd.mini{width:190px;height:118px;opacity:.85}
      .sd iframe{width:100%;height:calc(100% - 28px);border:0;display:block;background:#000}
      .sd header{height:28px;display:flex;align-items:center;gap:6px;padding:0 8px;color:#dfe6ff;font:600 12px system-ui;background:#141a30}
      .sd header b{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .sd header button{background:none;border:0;color:#dfe6ff;cursor:pointer;font-size:14px;padding:2px 4px}`;
    document.head.appendChild(css);
    const box = document.createElement("div");
    box.className = "sd " + (localStorage.getItem(KEY) || "");
    box.innerHTML = `<header><b>🎮 الكافيه ثلاثي الأبعاد (مباشر)</b>
      <button data-m="mini" title="صغّر">▁</button><button data-m="" title="عادي">▢</button><button data-m="big" title="كبّر">⛶</button>
      <a href="/sim/" target="_blank" title="افتح لحاله" style="color:#dfe6ff;text-decoration:none">↗</a></header>
      <iframe src="/sim/" title="Smart Cafe 3D" allow="autoplay; fullscreen"></iframe>`;
    box.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-m]"); if (!b) return;
      box.className = "sd " + b.dataset.m; localStorage.setItem(KEY, b.dataset.m);
    });
    document.body.appendChild(box);
  }).catch(() => {});
})();
