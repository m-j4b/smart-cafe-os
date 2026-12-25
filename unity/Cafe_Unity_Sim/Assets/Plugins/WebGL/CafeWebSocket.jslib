// WebSocket للمتصفح (نسخة WebGL): System.Net.WebSockets ما بتشتغل بالمتصفح، فبنستعمل WebSocket تبع JavaScript
mergeInto(LibraryManager.library, {
  CafeWS_Open: function (urlPtr) {
    var url = UTF8ToString(urlPtr);
    if (!window._cafeWS) window._cafeWS = { n: 0, s: {} };
    var id = ++window._cafeWS.n;
    var o = { ws: null, q: [], err: "", code: 0 };
    try {
      o.ws = new WebSocket(url);
      o.ws.binaryType = "arraybuffer";
      o.ws.onmessage = function (e) { if (typeof e.data === "string") { o.q.push(e.data); if (o.q.length > 3000) o.q.splice(0, 1000); } };
      // التاب بالخلفية: يونيتي بيوقف، بس الـ ping من JavaScript بيضل يمشي فالسيرفر ما بيعتبرنا ميتين
      if (url.indexOf("/ws/unity") >= 0) o.ka = setInterval(function () { try { if (o.ws.readyState === 1) o.ws.send("{\"type\":\"ping\"}"); } catch (e) { } }, 8000);
      o.ws.onerror = function () { o.err = "error"; };
      o.ws.onclose = function (e) { o.err = "closed " + e.code; o.code = e.code; if (o.ka) clearInterval(o.ka); };
    } catch (e) { o.err = "" + e; }
    window._cafeWS.s[id] = o;
    return id;
  },
  CafeWS_State: function (id) {
    var o = window._cafeWS && window._cafeWS.s[id];
    if (!o || !o.ws) return 3;
    return o.ws.readyState;
  },
  CafeWS_CloseCode: function (id) {
    var o = window._cafeWS && window._cafeWS.s[id];
    return o ? o.code : 0;
  },
  CafeWS_Buffered: function (id) {
    var o = window._cafeWS && window._cafeWS.s[id];
    return (o && o.ws) ? o.ws.bufferedAmount : 0;
  },
  CafeWS_SendText: function (id, p) {
    var o = window._cafeWS && window._cafeWS.s[id];
    if (o && o.ws && o.ws.readyState === 1) { o.ws.send(UTF8ToString(p)); return 1; }
    return 0;
  },
  CafeWS_SendBin: function (id, ptr, len) {
    var o = window._cafeWS && window._cafeWS.s[id];
    if (o && o.ws && o.ws.readyState === 1) { o.ws.send(HEAPU8.slice(ptr, ptr + len)); return 1; }
    return 0;
  },
  CafeWS_Recv: function (id) {
    var o = window._cafeWS && window._cafeWS.s[id];
    if (!o || o.q.length === 0) return 0;
    var s = o.q.shift();
    var n = lengthBytesUTF8(s) + 1;
    var b = _malloc(n);
    stringToUTF8(s, b, n);
    return b;
  },
  CafeWS_Close: function (id) {
    var o = window._cafeWS && window._cafeWS.s[id];
    if (o) { if (o.ka) clearInterval(o.ka); try { o.ws.close(); } catch (e) { } delete window._cafeWS.s[id]; }
  },
  CafeWS_PageUrl: function () {
    var s = window.location.href;
    var n = lengthBytesUTF8(s) + 1; var b = _malloc(n); stringToUTF8(s, b, n); return b;
  }
});
