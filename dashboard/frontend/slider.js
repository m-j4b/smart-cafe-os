// Dashboard slider: the panels are grouped into a few screens; move left/right (tabs, arrows, keyboard ← →, swipe)
// instead of scrolling one long page. Panels keep their ids, so the other scripts keep working.
(() => {
  const DEFAULT = [
    { key: "agent", ar: "🧠 الوكيل", ids: ["ac-title"],
      desc: "الوكيل بدير الوردية لحاله: بيحس بالخطر وبيتصرف، وهون بتشوف كل قرار أخذه وليش، وبتوافق أو ترفض القرارات الحساسة." },
    { key: "books", ar: "📈 التقارير", ids: ["bk-title"],
      desc: "دفتر الوكيل: حسابات كل يوم (مبيعات، تكاليف، هدر، صافي الربح)، تقارير أسبوعية وشهرية، وأداء كل موظف. كله بينحفظ بملف Excel." },
    { key: "live", ar: "📊 الكافيه الآن", ids: ["lk-title", "lp-title", "map-title", "table-ticket"],
      desc: "أرقام اليوم لحظة بلحظة: الطلبات والزبائن والإيراد والربح، وخريطة الطاولات." },
    { key: "judge", ar: "🎮 جرّب بنفسك", ids: ["jr-title", "vc-title", "jc-title"],
      desc: "كون أنت الزبون: اختار شخصية، ادخل، اقعد، امسح NFC واطلب من المنيو الحقيقي، استنى البيجر، اطلع، وشوف الوكيل شو عمل." },
    { key: "host", ar: "🪑 الاستقبال والموظفين", ids: ["host-title", "alerts-title"],
      desc: "الحجوزات وقائمة الانتظار (بيجر الطاولة) وبريكات الموظفين، وكل قرار مع سببه." },
    { key: "cams", ar: "📹 الكاميرات", ids: ["cams-title"],
      desc: "الكاميرات بتعرف الزبائن والموظفين من اللبس (بدون وجوه)، وحالة كل طاولة بتنحسب منها." },
    { key: "orders", ar: "💳 الطلبات", ids: ["queue-title", "cashier-title", "floor-title"],
      desc: "طلبات الزبائن اللي بدها موافقة (حساسية، خصومات) وتفاصيل كل طاولة." },
    { key: "stock", ar: "📦 المخزون", ids: ["stock-title", "menu-title"],
      desc: "المواد الخام وكم بتكفي، التوريد من كل مورد بموعده، وطلبيات الشراء والطوارئ اللي بتستنى موافقتك." },
    { key: "logs", ar: "📋 السجلات", ids: ["dec-title", "lost-title", "log-title"],
      desc: "سجل كل قرار وكل حدث للمراجعة، والأغراض المنسية." },
  ];
  const st = document.createElement("style");
  st.textContent = `
[hidden]{display:none!important}
#source-pill,#last-refresh,#refresh-btn{display:none!important}
.sl-tabs{position:sticky;top:0;z-index:50;display:flex;gap:6px;overflow-x:auto;padding:8px 12px;margin:0 0 10px;
  background:var(--navy,#0a1230);border-bottom:1px solid rgba(255,255,255,.08);scrollbar-width:none}
.sl-tabs button{flex:0 0 auto;border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.06);color:var(--on-navy,#fff);
  border-radius:999px;padding:8px 14px;font:700 13.5px/1 inherit;cursor:pointer;white-space:nowrap}
.sl-tabs button.on{background:#2f6bff;border-color:#2f6bff}
.sl-track{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;scroll-behavior:smooth;scrollbar-width:none}
.sl-track::-webkit-scrollbar,.sl-tabs::-webkit-scrollbar{display:none}
.sl-slide{flex:0 0 100%;scroll-snap-align:start;min-width:0;height:calc(100vh - var(--sl-top,150px));overflow-y:auto;overflow-x:hidden}
.sl-slide > .grid,.sl-slide > .jgrid{padding-bottom:40px}
.sl-desc{margin:4px auto 12px;max-width:1200px;padding:10px 16px;border-radius:12px;background:rgba(47,107,255,.14);
  color:var(--on-navy,#fff);font-size:14px;line-height:1.6;border:1px solid rgba(47,107,255,.35)}
.sl-nav{position:fixed;top:50%;z-index:60;width:42px;height:64px;border:0;border-radius:12px;background:rgba(47,107,255,.85);
  color:#fff;font-size:28px;cursor:pointer;opacity:.75}
.sl-nav:hover{opacity:1}.sl-prev{left:6px}.sl-next{right:6px}`;
  document.head.appendChild(st);

  function build(slides, sel) {
    const SLIDES = slides || DEFAULT;
    const main = document.querySelector(sel || "main.grid");
    if (!main) return;
    const panels = [...main.children];
    const find = (id) => panels.find((p) => p.id === id || p.getAttribute("aria-labelledby") === id);
    const used = new Set();
    const tabs = document.createElement("nav"); tabs.className = "sl-tabs";
    const track = document.createElement("div"); track.className = "sl-track";
    const stats = document.querySelector("section.stats");
    SLIDES.forEach((s, i) => {
      const slide = document.createElement("div"); slide.className = "sl-slide"; slide.dataset.key = s.key;
      const grid = document.createElement("div"); grid.className = main.className;
      if (s.desc) {
        const d = document.createElement("div"); d.className = "sl-desc"; d.textContent = s.desc; slide.appendChild(d);
      }
      s.ids.map(find).filter(Boolean).forEach((p) => { used.add(p); grid.appendChild(p); });
      if (i === SLIDES.length - 1) {
        panels.filter((p) => !used.has(p) && !p.hidden).forEach((p) => grid.appendChild(p));
      }
      slide.appendChild(grid); track.appendChild(slide);
      const b = document.createElement("button"); b.type = "button"; b.textContent = s.ar; b.onclick = () => go(i); tabs.appendChild(b);
    });
    main.replaceWith(track);
    track.before(tabs);
    const prev = Object.assign(document.createElement("button"), { className: "sl-nav sl-prev", textContent: "‹", title: "السابق" });
    const next = Object.assign(document.createElement("button"), { className: "sl-nav sl-next", textContent: "›", title: "التالي" });
    document.body.append(prev, next);
    let cur = 0;
    function mark(i) {
      cur = i;
      [...tabs.children].forEach((b, k) => b.classList.toggle("on", k === i));
      tabs.children[i].scrollIntoView({ block: "nearest", inline: "nearest" });
      history.replaceState(null, "", "#" + SLIDES[i].key);
      window.dispatchEvent(new Event("resize"));            // floor map / canvases re-measure
    }
    let jumping = false, jt;
    function go(i) {
      i = (i + SLIDES.length) % SLIDES.length;
      jumping = true; clearTimeout(jt); jt = setTimeout(() => { jumping = false; }, 900);
      track.scrollTo({ left: i * track.clientWidth, behavior: "smooth" });
      mark(i);
    }
    prev.onclick = () => go(cur - 1); next.onclick = () => go(cur + 1);
    document.addEventListener("keydown", (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "") || e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "ArrowRight") go(cur + 1);
      if (e.key === "ArrowLeft") go(cur - 1);
    });
    let t;
    track.addEventListener("scroll", () => { clearTimeout(t); t = setTimeout(() => {
      const i = Math.round(track.scrollLeft / track.clientWidth); if (i !== cur && !jumping) mark(i); }, 120); });
    const setTop = () => document.documentElement.style.setProperty("--sl-top", Math.round(track.getBoundingClientRect().top + 4) + "px");
    let snapping = false;
    const resnap = () => {              // a panel or scrollbar changed the width: stay on the same slide
      if (snapping) return; snapping = true;
      requestAnimationFrame(() => {
        if (Math.abs(track.scrollLeft - cur * track.clientWidth) > 2) {
          track.style.scrollBehavior = "auto"; track.scrollLeft = cur * track.clientWidth; track.style.scrollBehavior = "";
        }
        snapping = false;
      });
    };
    setTop(); window.addEventListener("resize", () => { setTop(); resnap(); });
    new ResizeObserver(resnap).observe(track);
    const start = Math.max(0, SLIDES.findIndex((s) => s.key === location.hash.slice(1)));
    cur = start; track.style.scrollBehavior = "auto"; track.scrollLeft = start * track.clientWidth; track.style.scrollBehavior = ""; mark(start);
  }
  window.Slider = { build };
})();
