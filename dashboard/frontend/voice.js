// Voice control + chat. Mic -> browser speech-to-text (Arabic) -> /api/voice/command.
// Commands are understood by the server's own parser; anything else goes to the chatbot (Gemini/Grok).
// Mount: Voice.mount(document.getElementById("voice"))   (also adds a floating mic button)
window.Voice = (() => {
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let root, rec, listening = false, speak = true;
  const history = [];

  function style() {
    const s = document.createElement("style");
    s.textContent = `
.vc{display:grid;gap:8px;font-size:13.5px}
.vc-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.vc input[type=text]{flex:1;min-width:200px;border-radius:999px;border:1px solid rgba(127,127,127,.4);padding:8px 14px;font:inherit;background:transparent;color:inherit}
.vc button{border:1px solid rgba(127,127,127,.4);background:rgba(127,127,127,.12);color:inherit;border-radius:999px;padding:7px 13px;font:600 13px/1 inherit;cursor:pointer}
.vc-mic.on,.vc-fab.on{background:#dc2626!important;border-color:#dc2626!important;color:#fff;animation:vcpulse 1s infinite}
@keyframes vcpulse{50%{box-shadow:0 0 0 8px #dc262633}}
.vc-log{max-height:220px;overflow:auto;display:grid;gap:5px}
.vc-msg{border-radius:12px;padding:6px 10px;max-width:90%}
.vc-me{background:rgba(47,107,255,.18);justify-self:end}
.vc-bot{background:rgba(127,127,127,.15);justify-self:start}
.vc-bot.cmd{background:rgba(22,163,74,.18)}.vc-bot.bad{background:rgba(220,38,38,.18)}
.vc-ex{display:flex;flex-wrap:wrap;gap:4px}.vc-ex button{font-size:12px;padding:4px 9px}
.vc-fab{position:fixed;bottom:18px;left:18px;z-index:9999;width:56px;height:56px;border-radius:50%;border:0;font-size:24px;
  background:#2f6bff;color:#fff;cursor:pointer;box-shadow:0 8px 20px rgba(0,0,0,.35)}
.vc-toast{position:fixed;bottom:84px;left:18px;z-index:9999;max-width:340px;background:#111d47;color:#f4efe2;border-radius:12px;
  padding:8px 12px;font-size:13.5px;box-shadow:0 8px 20px rgba(0,0,0,.35);display:none}
body.ui-day{--navy:#e9eef8;--navy-2:#dfe6f5;--navy-3:#cfd9ef;--on-navy:#0a1230;--on-navy-muted:#44507a;color:#0a1230}`;
    document.head.appendChild(s);
  }

  function say(text) {
    if (!speak || !window.speechSynthesis || !text) return;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "ar-SA";
    const v = speechSynthesis.getVoices().find((x) => x.lang && x.lang.startsWith("ar"));
    if (v) u.voice = v;
    speechSynthesis.cancel(); speechSynthesis.speak(u);
  }

  function add(text, cls) {
    const toast = document.querySelector(".vc-toast");
    if (cls !== "vc-me" && toast) { toast.textContent = text; toast.style.display = "block"; clearTimeout(toast._t); toast._t = setTimeout(() => (toast.style.display = "none"), 6000); }
    if (!root) return;
    const log = root.querySelector(".vc-log");
    const d = document.createElement("div");
    d.className = "vc-msg " + cls; d.textContent = text;
    log.appendChild(d); log.scrollTop = log.scrollHeight;
  }

  async function send(text) {
    text = (text || "").trim();
    if (!text) return;
    add(text, "vc-me");
    try {
      const r = await fetch("/api/voice/command", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
      const j = await r.json();
      let reply = j.say_ar || "…";
      if (j.intent === "chat") {      // keep a short conversation history for the chatbot
        const c = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: text, history }) }).then((x) => x.json()).catch(() => null);
        if (c) reply = c.reply;
        history.push({ role: "user", text }, { role: "assistant", text: reply });
        history.splice(0, Math.max(0, history.length - 10));
      }
      add(reply, "vc-bot " + (j.intent === "chat" ? "" : j.ok ? "cmd" : "bad"));
      say(reply);
    } catch (e) {
      add("السيرفر مش راد", "vc-bot bad");
    }
  }

  function mic() {
    if (!SR) { add("المتصفح ما بدعم التعرّف على الصوت. استعمل Chrome أو Edge، أو اكتب الأمر.", "vc-bot bad"); return; }
    if (listening) { rec && rec.stop(); return; }
    rec = new SR();
    rec.lang = "ar-JO"; rec.interimResults = false; rec.maxAlternatives = 1;
    rec.onresult = (e) => send(e.results[0][0].transcript);
    rec.onerror = (e) => add("ما سمعت منيح (" + e.error + ")", "vc-bot bad");
    rec.onend = () => { listening = false; document.querySelectorAll(".vc-mic,.vc-fab").forEach((b) => b.classList.remove("on")); };
    rec.start(); listening = true;
    document.querySelectorAll(".vc-mic,.vc-fab").forEach((b) => b.classList.add("on"));
  }

  function setMode(mode) { document.body.classList.toggle("ui-day", mode === "day"); }

  function listen() {
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`);
    ws.onmessage = (e) => {
      let m; try { m = JSON.parse(e.data); } catch { return; }
      if (m.type === "ui_mode") setMode(m.mode);
    };
    ws.onopen = () => setInterval(() => ws.readyState === 1 && ws.send("ping"), 20000);
    ws.onclose = () => setTimeout(listen, 3000);
  }

  async function mount(el) {
    style();
    const fab = document.createElement("button");
    fab.className = "vc-fab"; fab.title = "أمر صوتي"; fab.textContent = "🎤"; fab.onclick = mic;
    const toast = document.createElement("div"); toast.className = "vc-toast";
    document.body.append(fab, toast);
    listen();
    if (!el) return;
    root = el;
    el.innerHTML = `<div class="vc">
      <div class="vc-row"><button class="vc-mic" type="button">🎤 احكي</button>
        <input type="text" placeholder="اكتب أمر أو سؤال… مثلاً: شغّل سيناريو الانسكاب على طاولة 3">
        <button class="vc-send" type="button">إرسال</button>
        <label class="vc-muted"><input type="checkbox" class="vc-speak" checked> رد صوتي</label></div>
      <div class="vc-ex"></div>
      <div class="vc-log"></div>
      <small class="vc-chat" style="opacity:.7"></small></div>`;
    el.querySelector(".vc-mic").onclick = mic;
    const inp = el.querySelector("input[type=text]");
    el.querySelector(".vc-send").onclick = () => { send(inp.value); inp.value = ""; };
    inp.onkeydown = (e) => { if (e.key === "Enter") { send(inp.value); inp.value = ""; } };
    el.querySelector(".vc-speak").onchange = (e) => (speak = e.target.checked);
    try {
      const h = await fetch("/api/voice/help").then((r) => r.json());
      el.querySelector(".vc-ex").innerHTML = h.examples_ar.slice(0, 12).map((x) => `<button type="button">${esc(x)}</button>`).join("");
      el.querySelectorAll(".vc-ex button").forEach((b) => (b.onclick = () => send(b.textContent)));
      el.querySelector(".vc-chat").textContent = h.chat_provider ? `💬 الشات بوت: ${h.chat_provider}` : "💬 الشات بوت مش مفعّل (حط GEMINI_API_KEY أو XAI_API_KEY بملف .env)";
    } catch {}
  }

  return { mount, send };
})();
