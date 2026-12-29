// Live camera view shared by the dashboard and the judges panel.
// Video: Unity -> /ws/vision -> server -> /ws/vision/view (binary JPEG, ~12 fps). Boxes: server-side YOLO ("detections").
// Buttons send {"type":"switch_camera","alias":...} which the server forwards to Unity.
window.CamView = (() => {
  const GROUPS = [
    { key: "hall", ar: "الصالة", icon: "🪑", aliases: ["table_cam", "table_cam_2", "table_cam_3", "table_cam_4"] },
    { key: "door", ar: "المدخل", icon: "🚪", aliases: ["door_cam"] },
    { key: "cashier", ar: "الكاشير", icon: "💳", aliases: ["counter_cam"] },
    { key: "kitchen", ar: "المطبخ", icon: "🍳", aliases: ["kitchen_cam", "kitchen_cam_2"] },
    { key: "storage", ar: "المستودع", icon: "📦", aliases: ["back_door_cam", "storage_door_cam"] },
    { key: "barista", ar: "الباريستا", icon: "☕", aliases: ["barista_cam"] },
    { key: "outdoor", ar: "الخارجية", icon: "🌳", aliases: ["terrace_cam", "terrace_cam_2"] },
    { key: "parking", ar: "الباركينق", icon: "🚗", aliases: ["parking_cam"] },
  ];
  const SUB = { table_cam: "أمامية", table_cam_2: "خلفية", table_cam_3: "غربية", table_cam_4: "شرقية",
    kitchen_cam: "غرب", kitchen_cam_2: "شرق", terrace_cam: "التراس", terrace_cam_2: "الزاوية",
    back_door_cam: "من جوّا", storage_door_cam: "الباب الخارجي" };
  const groupOf = (alias) => GROUPS.find((g) => g.aliases.includes(alias));
  const color = (n) => n === "staff_violator" || n === "staff_no_uniform" || n === "bare_hand" || n === "spill" || n === "unattended_bag" ? "#ff4d4f"
    : n.includes("table") ? (n.includes("dirty") ? "#ff8c42" : n.includes("occupied") ? "#b37feb" : "#95de64")
    : n.startsWith("staff_") ? "#f5c542" : n === "hairnet" ? "#3ddc84" : n === "gloves" ? "#4ea3ff"
    : n === "customer_child" ? "#ff9ad5" : n === "customer_elderly" ? "#c39bff" : n === "customer_wheelchair" ? "#00e0ff"
    : n === "customer_blind" ? "#ffffff" : n.startsWith("customer_") || n === "person" ? "#36cfc9" : "#9aa7c7";
  // One checkbox per kind of box. Staff sub-kinds: performance = the counter tag above a staff member,
  // gloves = gloves / bare hand, uniform = hairnet / no uniform / violator.
  const CATS = [
    { key: "tables", ar: "🍽️ الطاولات" }, { key: "chairs", ar: "🪑 الكراسي" }, { key: "customers", ar: "👥 الزبائن" },
    { key: "staff", ar: "👔 الموظفين" }, { key: "perf", ar: "📊 الأداء", sub: true }, { key: "gloves", ar: "🧤 القفازات", sub: true },
    { key: "uniform", ar: "🧑‍🍳 اليونيفورم", sub: true }, { key: "other", ar: "📦 أخرى" },
  ];
  const catOf = (n) => n === "gloves" || n === "bare_hand" ? "gloves"
    : n === "hairnet" || n === "staff_no_uniform" || n === "staff_violator" ? "uniform"
    : n.startsWith("staff_") ? "staff" : n.startsWith("customer_") || n === "person" ? "customers"
    : n.includes("table") ? "tables" : n === "chair" ? "chairs" : "other";
  const CAT_KEY = "cv-box-cats";
  const loadCats = () => { try { return { ...Object.fromEntries(CATS.map((c) => [c.key, true])), ...JSON.parse(localStorage.getItem(CAT_KEY) || "{}") }; } catch { return Object.fromEntries(CATS.map((c) => [c.key, true])); } };
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let css = false;
  function style() {
    if (css) return; css = true;
    const s = document.createElement("style");
    s.textContent = `
.cv{display:grid;gap:10px;direction:rtl}
.cv-groups{display:flex;flex-wrap:wrap;gap:6px}
.cv-groups button,.cv-sub button{border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.06);color:inherit;
  border-radius:999px;padding:6px 12px;font-family:inherit;font-weight:600;font-size:13px;cursor:pointer}
.cv-groups button.on{background:#f5c542;color:#1a1300;border-color:#f5c542}
.cv-sub{display:flex;gap:6px;flex-wrap:wrap;min-height:0}
.cv-sub button{padding:3px 10px;font-size:12px}
.cv-sub button.on{background:#4ea3ff;color:#001a33;border-color:#4ea3ff}
.cv-stage{position:relative;width:100%;aspect-ratio:var(--cv-ar,4/3);max-height:78vh;background:#070b1c;border-radius:12px;overflow:hidden;direction:ltr}
.cv-stage canvas{width:100%;height:100%;display:block;object-fit:contain}
.cv-fs{position:absolute;bottom:8px;left:8px;z-index:2;border:0;border-radius:8px;padding:6px 10px;background:rgba(0,0,0,.65);color:#fff;
  font:700 13px/1.2 sans-serif;cursor:pointer}
.cv-fs:hover{background:rgba(0,0,0,.85)}
.cv-stage:fullscreen{max-height:none;width:100vw;height:100vh;aspect-ratio:auto;border-radius:0}
.cv-stage:-webkit-full-screen{max-height:none;width:100vw;height:100vh;aspect-ratio:auto;border-radius:0}
.cv-stage.cv-full{position:fixed;inset:0;z-index:9999;max-height:none;width:100vw;height:100vh;aspect-ratio:auto;border-radius:0}
.cv-empty[hidden],.cv-live[hidden]{display:none!important}
.cv-start{margin:12px 0 6px;padding:10px 18px;border:0;border-radius:10px;background:#2f6bff;color:#fff;font:700 15px system-ui;cursor:pointer;pointer-events:auto}
.cv-empty{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;color:#9aa7c7;font-weight:600;text-align:center;padding:20px}
.cv-tag{position:absolute;top:8px;left:8px;background:rgba(0,0,0,.6);color:#fff;border-radius:6px;padding:3px 8px;font:700 12px/1.2 monospace}
.cv-live{position:absolute;top:8px;right:8px;background:#e5484d;color:#fff;border-radius:6px;padding:3px 8px;font:800 11px/1.2 sans-serif}
.cv-meta{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;opacity:.85}
.cv-counts{display:flex;flex-wrap:wrap;gap:6px}
.cv-counts span{border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700;color:#111}
.cv-meta label{display:inline-flex;gap:5px;align-items:center;cursor:pointer}
.cv-cats{display:flex;flex-wrap:wrap;gap:6px 12px;font-size:12.5px;align-items:center}
.cv-cats label{display:inline-flex;gap:4px;align-items:center;cursor:pointer;border:1px solid rgba(127,127,127,.35);border-radius:999px;padding:2px 9px}
.cv-cats label.sub{border-style:dashed}
.cv-cats label.off{opacity:.45}
.cv-cats button{border:1px solid rgba(127,127,127,.35);background:transparent;color:inherit;border-radius:999px;padding:2px 9px;font:inherit;cursor:pointer}
.cv-all{border-top:1px dashed rgba(127,127,127,.35);padding-top:8px;display:grid;gap:6px;font-size:12.5px}
.cv-all b{font-weight:800}
.cv-chips{display:flex;flex-wrap:wrap;gap:5px}
.cv-chips span{border:1px solid rgba(127,127,127,.35);border-radius:8px;padding:2px 7px;white-space:nowrap}
.cv-chips span.old{opacity:.45}
.cv-chips span.occ{background:#b37feb33;border-color:#b37feb}
.cv-chips span.dirty{background:#ff8c4233;border-color:#ff8c42}
.cv-chips span.clean{background:#95de6433;border-color:#95de64}
.cv-compact .cv-groups,.cv-compact .cv-sub,.cv-compact .cv-cats,.cv-compact .cv-all,.cv-compact .cv-counts{display:none!important}`;
    document.head.appendChild(s);
  }

  function mount(el, opts = {}) {
    style();
    el.innerHTML = `<div class="cv ${opts.compact ? "cv-compact" : ""}">
      <div class="cv-groups" role="group" aria-label="اختيار الكاميرا">${GROUPS.map((g) =>
        `<button type="button" data-g="${g.key}">${g.icon} ${g.ar}</button>`).join("")}</div>
      <div class="cv-sub"></div>
      <div class="cv-stage"><canvas width="640" height="480"></canvas>
        <div class="cv-empty">${opts.empty || "المحاكاة ثلاثية الأبعاد مش شغّالة، فما في بث كاميرات هلأ<br><button type=\"button\" class=\"cv-start\">▶ شغّل المحاكاة ثلاثية الأبعاد</button><br><small>أول تحميل بياخذ حوالي دقيقة · أو شغّل Unity واضغط Play</small>"}</div>
        <span class="cv-tag" hidden></span><span class="cv-live" hidden>LIVE</span>
        <button type="button" class="cv-fs" title="ملء الشاشة (Esc للخروج)">⛶ ملء الشاشة</button></div>
      <div class="cv-meta"><span class="cv-status">○ غير متصل</span><span class="cv-fps"></span><span class="cv-yolo"></span></div>
      <div class="cv-cats" role="group" aria-label="مربعات YOLO"><b>مربعات YOLO:</b>${CATS.map((c) =>
        `<label class="${c.sub ? "sub" : ""}" data-cat="${c.key}"><input type="checkbox" data-cat="${c.key}"> ${c.ar}</label>`).join("")}
        <button type="button" class="cv-cats-all">الكل</button><button type="button" class="cv-cats-none">ولا شي</button></div>
      <div class="cv-counts"></div>
      <div class="cv-all" hidden><div><b>🔎 YOLO على كل الكاميرات</b> <span class="cv-all-n"></span></div>
        <div class="cv-chips cv-cams"></div>
        <div><b>📷 الطاولات حسب الكاميرات</b> <small class="cv-rules"></small></div>
        <div class="cv-chips cv-tables"></div></div></div>`;
    const $ = (s) => el.querySelector(s);
    const canvas = $("canvas"), ctx = canvas.getContext("2d");
    const S = { ws: null, alias: null, camera: null, det: null, detAt: 0, frames: 0, t0: performance.now(), fps: 0, lastFrame: 0, bmp: null, unity: false };

    function sub() {
      const g = groupOf(S.alias);
      $(".cv-sub").innerHTML = g && g.aliases.length > 1 ? g.aliases.map((a, i) =>
        `<button type="button" data-a="${a}" class="${a === S.alias ? "on" : ""}">${i + 1} · ${SUB[a] || a}</button>`).join("") : "";
      el.querySelectorAll("[data-g]").forEach((b) => b.classList.toggle("on", !!g && b.dataset.g === g.key));
      const tag = $(".cv-tag");
      tag.hidden = !S.alias; tag.textContent = `${S.camera || ""}  ·  ${S.alias || ""}`;
    }

    function send(obj) { if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify(obj)); }
    function pick(alias) { S.alias = alias; sub(); send({ type: "switch_camera", alias }); }

    el.addEventListener("click", (e) => {
      if (e.target.closest(".cv-start")) {
        const b = e.target, label = b.textContent; b.textContent = "⏳ عم تحمّل المحاكاة…";
        Promise.resolve(window.SimDock?.start()).then((ok) => {        // false: the café is already open in its own window
          if (ok === false) { b.textContent = "الكافيه مفتوح بنافذته، خلّيها ظاهرة عالشاشة"; setTimeout(() => { b.textContent = label; }, 6000); }
        });
        return;
      }
      const g = e.target.closest("[data-g]"), a = e.target.closest("[data-a]");
      if (a) return pick(a.dataset.a);
      if (g) {
        const grp = GROUPS.find((x) => x.key === g.dataset.g);
        const cur = grp.aliases.indexOf(S.alias);
        pick(cur >= 0 ? grp.aliases[(cur + 1) % grp.aliases.length] : grp.aliases[0]);   // press again = next camera in the group
      }
    });
    const stage = $(".cv-stage"), fsBtn = $(".cv-fs");
    const fsOn = () => (document.fullscreenElement || document.webkitFullscreenElement) === stage || stage.classList.contains("cv-full");
    function fsLabel() { fsBtn.textContent = fsOn() ? "✕ خروج (Esc)" : "⛶ ملء الشاشة"; }
    function fsToggle() {
      if (fsOn()) {
        if (stage.classList.contains("cv-full")) stage.classList.remove("cv-full");
        else (document.exitFullscreen || document.webkitExitFullscreen).call(document);
      } else {
        const req = stage.requestFullscreen || stage.webkitRequestFullscreen;
        if (req) Promise.resolve(req.call(stage)).catch(() => stage.classList.add("cv-full"));
        else stage.classList.add("cv-full");                 // no Fullscreen API (iPhone): fill the window instead
      }
      setTimeout(fsLabel, 50);
    }
    fsBtn.addEventListener("click", fsToggle);
    canvas.addEventListener("dblclick", fsToggle);
    document.addEventListener("fullscreenchange", fsLabel);
    document.addEventListener("webkitfullscreenchange", fsLabel);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && stage.classList.contains("cv-full")) { stage.classList.remove("cv-full"); fsLabel(); } });
    const cats = loadCats();
    function syncCats() {
      el.querySelectorAll(".cv-cats input[data-cat]").forEach((i) => { i.checked = !!cats[i.dataset.cat]; });
      el.querySelectorAll(".cv-cats label[data-cat]").forEach((l) => {     // staff sub-boxes ride on the staff box for the counter only
        l.classList.toggle("off", l.dataset.cat === "perf" && !cats.staff);
      });
      try { localStorage.setItem(CAT_KEY, JSON.stringify(cats)); } catch { /* private mode */ }
      draw();
    }
    $(".cv-cats").addEventListener("change", (e) => { const k = e.target.dataset.cat; if (k) { cats[k] = e.target.checked; syncCats(); } });
    $(".cv-cats-all").addEventListener("click", () => { CATS.forEach((c) => { cats[c.key] = true; }); syncCats(); });
    $(".cv-cats-none").addEventListener("click", () => { CATS.forEach((c) => { cats[c.key] = false; }); syncCats(); });
    syncCats();

    function draw() {
      if (!S.bmp) return;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.drawImage(S.bmp, 0, 0, canvas.width, canvas.height);
      const d = S.det;
      if (opts.compact || opts.boxes === false) return;   // YOLO boxes live only in the cameras tab, never in the trial / POV
      if (S.cctv === false || /pov|journey|first.?person|player/i.test(`${S.alias || ""} ${S.camera || ""}`)) return;   // the guest's eyes: never boxes
      if (!d || performance.now() - S.detAt > 1500) return;
      const k = canvas.width / 640, W = canvas.width / k, H = canvas.height / k;
      ctx.setTransform(k, 0, 0, k, 0, 0);
      ctx.lineWidth = 2; ctx.font = "bold 13px sans-serif"; ctx.textBaseline = "top";
      for (const b of d.boxes || []) {
        if (!cats[catOf(b.name)]) continue;
        const [x0, y0, x1, y1] = b.bbox, c = color(b.name);
        ctx.strokeStyle = c; ctx.strokeRect(x0 * W, y0 * H, (x1 - x0) * W, (y1 - y0) * H);
        const label = `${b.ar || b.name}`, tw = ctx.measureText(label).width + 8;
        const ly = y0 * H > 16 ? y0 * H - 16 : y0 * H;
        ctx.fillStyle = c; ctx.fillRect(x0 * W, ly, tw, 16);
        ctx.fillStyle = "#111"; ctx.fillText(label, x0 * W + 4, ly + 2);
        if (b.tag && cats.perf) {                       // the staff member's counter, from the cameras, right above them
          ctx.font = "bold 15px sans-serif";
          const tt = b.tag, w2 = ctx.measureText(tt).width + 12, cx = ((x0 + x1) / 2) * W - w2 / 2;
          const ty = Math.max(0, ly - 24);
          ctx.fillStyle = "rgba(17,17,17,.85)"; ctx.fillRect(cx, ty, w2, 21);
          ctx.strokeStyle = c; ctx.strokeRect(cx, ty, w2, 21);
          ctx.fillStyle = "#ffe58f"; ctx.fillText(tt, cx + 6, ty + 3);
          ctx.font = "bold 13px sans-serif"; ctx.strokeStyle = c;
        }
      }
    }

    function counts() {
      const d = S.det; if (!d) return;
      const n = {};
      for (const b of d.boxes || []) n[b.name] = (n[b.name] || 0) + 1;
      $(".cv-counts").innerHTML = Object.entries(n).sort((a, b) => b[1] - a[1]).map(([k, v]) =>
        `<span style="background:${color(k)}">${esc((d.boxes.find((b) => b.name === k) || {}).ar || k)} × ${v}</span>`).join("");
      $(".cv-yolo").textContent = `YOLO: ${d.model || "?"} · ${d.fps || 0} fps`;
    }

    const camName = (cam) => {
      const alias = (S.cams || {})[cam] || cam, g = groupOf(alias);
      return g ? `${g.icon} ${g.ar}${SUB[alias] ? "-" + SUB[alias] : ""}` : cam;
    };
    const ST = { Occupied: ["occ", "مشغولة"], "Needs Cleaning": ["dirty", "بدها تنظيف"], Clean: ["clean", "نظيفة"],
      "Spill Alert": ["dirty", "انسكاب"], "Left Behind": ["dirty", "غرض منسي"] };
    function summary(m) {
      const cams = Object.entries(m.cameras || {});
      $(".cv-all").hidden = !cams.length;
      if (!cams.length) return;
      const fresh = cams.filter(([, v]) => v.age < 10).length;
      $(".cv-all-n").textContent = `· ${fresh}/${cams.length} كاميرا محللة آخر 10 ثواني`;
      $(".cv-cams").innerHTML = cams.sort().map(([c, v]) =>
        `<span class="${v.age >= 10 ? "old" : ""}" title="${esc(c)} · قبل ${v.age} ث">${esc(camName(c))} 👥${v.customers} 👔${v.staff}${v.violations ? " ⚠️" + v.violations : ""}</span>`).join("");
      const r = m.rules || {};
      $(".cv-rules").textContent = r.vote_frames ? `(تصويت ${r.vote_frames} إطارات · ثقة ≥ ${r.min_confidence} · مشغولة بعد ${r.occupied_min_seconds}ث · تنظيف بعد ${r.clean_staff_seconds}ث موظف)` : "";
      $(".cv-tables").innerHTML = Object.entries(m.tables || {}).sort((a, b) => parseInt(a[0].slice(1)) - parseInt(b[0].slice(1))).map(([t, v]) => {
        const [cls, ar] = ST[v.state] || ["", v.state || "?"];
        return `<span class="${cls}" title="كاميرات: ${esc((v.cameras || []).map(camName).join("، "))} · تصويت ${v.occupied_vote}">${t} ${ar} · 👥${v.customers}${v.staff ? " 👔" + v.staff : ""}</span>`;
      }).join("");
    }

    function status(st) {
      S.cams = Object.fromEntries((st.cameras || []).map((c) => [c.camera, c.alias]));
      S.unity = !!st.unity_connected;
      if (st.active && st.active.alias) { S.alias = st.active.alias; S.camera = st.active.camera; S.cctv = st.active.cctv; sub(); }
      $(".cv-status").textContent = S.unity ? "● Unity متصل" : "○ Unity غير متصل";
      const y = st.yolo || {};
      $(".cv-yolo").textContent = y.edge && S.edge ? `YOLO: بيشتغل بالمتصفح (السيرفر صغير) · ${y.fps || 0} fps`
        : y.error ? `YOLO: ${y.error}` : y.model ? `YOLO: ${y.model} · ${y.fps} fps` : "YOLO: بانتظار أول إطار";
      if (!S.unity) blank();
    }

    function connect() {
      const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/vision/view`);
      ws.binaryType = "blob"; S.ws = ws;
      ws.onmessage = async (ev) => {
        if (typeof ev.data !== "string") {
          try {
            const bmp = await createImageBitmap(ev.data);
            if (S.bmp && S.bmp.close) S.bmp.close();
            if (canvas.width !== bmp.width || canvas.height !== bmp.height) {
              canvas.width = bmp.width; canvas.height = bmp.height;
              stage.style.setProperty("--cv-ar", `${bmp.width} / ${bmp.height}`);   // a variable, so full screen can still override it
            }
            S.bmp = bmp; S.frames++; S.fno = (S.fno || 0) + 1; S.lastFrame = performance.now();
            $(".cv-empty").hidden = true; $(".cv-live").hidden = false;
            draw();
            const dt = performance.now() - S.t0;
            if (dt > 1000) { S.fps = S.frames * 1000 / dt; S.frames = 0; S.t0 = performance.now(); $(".cv-fps").textContent = `${S.fps.toFixed(1)} fps`; }
          } catch { /* broken frame */ }
          return;
        }
        let m; try { m = JSON.parse(ev.data); } catch { return; }
        if (m.type === "vision_status") status(m);
        else if (m.type === "camera_changed") { S.alias = m.alias; S.camera = m.camera; S.cctv = m.cctv; S.det = null; sub(); }
        else if (m.type === "detections") { S.det = m; S.detAt = performance.now(); counts(); draw(); }
        else if (m.type === "vision_summary") summary(m);
      };
      ws.onclose = () => { $(".cv-status").textContent = "○ الاتصال بالسيرفر انقطع، إعادة المحاولة…"; setTimeout(connect, 2000); };
    }
    function blank() {     // no live stream: never leave an old frozen picture under the note
      $(".cv-empty").hidden = false; $(".cv-live").hidden = true;
      if (S.bmp) { if (S.bmp.close) S.bmp.close(); S.bmp = null; }
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = "#070b1c"; ctx.fillRect(0, 0, canvas.width, canvas.height);
    }
    setInterval(() => {   // stream stopped -> show the waiting note again
      if (S.lastFrame && performance.now() - S.lastFrame > 5000) blank();
    }, 1000);
    sub(); connect();
    if (!opts.compact && opts.boxes !== false) edge();
    return { pick };

    // The server has no CPU for YOLO (Render free plan): this browser runs the café's ONNX models on the live
    // frame and sends the boxes back; the server shares them with every viewer and the table logic.
    async function edge() {
      let cfg; try { cfg = await (await fetch("/api/vision/edge")).json(); } catch { return; }
      if (!cfg.enabled || !cfg.models?.length) return;
      while (!el.offsetParent || !S.bmp) await new Promise((ok) => setTimeout(ok, 2000));   // only once the camera view is on screen
      if (!window.EdgeYolo) await new Promise((ok) => { const sc = document.createElement("script"); sc.src = "/static/edgeyolo.js?v=1"; sc.onload = ok; sc.onerror = ok; document.head.appendChild(sc); });
      if (!window.EdgeYolo) return;
      const snap = document.createElement("canvas");
      $(".cv-yolo").textContent = "YOLO: بيتحمّل بالمتصفح…";
      S.edge = true;
      window.EdgeYolo.start(cfg, () => {
        if (!S.bmp || !el.offsetParent || S.cctv === false || /pov|journey|first.?person|player/i.test(`${S.alias || ""} ${S.camera || ""}`)) return null;
        if (performance.now() - S.lastFrame > 3000) return null;
        snap.width = S.bmp.width; snap.height = S.bmp.height;
        snap.getContext("2d").drawImage(S.bmp, 0, 0);
        return { img: snap, camera: S.camera, seq: S.fno };
      }, (boxes, info) => {
        send({ type: "edge_detections", camera: info.camera, seq: info.seq, fps: info.fps, boxes });
        if (!S.det || performance.now() - S.detAt > 1500) { S.det = { boxes, model: "browser", fps: info.fps }; S.detAt = performance.now(); counts(); draw(); }
      }, (e) => { $(".cv-yolo").textContent = `YOLO بالمتصفح: ${e.message || e}`; });
    }
  }

  return { mount, GROUPS };
})();
