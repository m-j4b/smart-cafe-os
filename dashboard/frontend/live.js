// Live channel (WS /ws/dashboard): pushes scenario reactions and "refresh" hints from the server.
// Reconnects by itself; pages keep their normal polling as a fallback if it is down.
const Live = (() => {
  const listeners = new Set();
  let ws = null, retry = 0, pinger = null;
  let connected = false;

  function emit(msg) { listeners.forEach((fn) => { try { fn(msg); } catch (e) { console.error(e); } }); }

  function connect() {
    const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/dashboard`;
    try { ws = new WebSocket(url); } catch { return schedule(); }
    ws.onopen = () => {
      retry = 0; connected = true; emit({ type: "socket", open: true });
      clearInterval(pinger);
      pinger = setInterval(() => ws?.readyState === 1 && ws.send("ping"), 20000);
    };
    ws.onmessage = (e) => { try { emit(JSON.parse(e.data)); } catch { /* ignore */ } };
    ws.onclose = () => {
      clearInterval(pinger);
      if (connected) emit({ type: "socket", open: false });
      connected = false; schedule();
    };
    ws.onerror = () => ws.close();
  }

  function schedule() { setTimeout(connect, Math.min(1000 * 2 ** retry++, 10000)); }

  connect();
  return {
    on: (fn) => { listeners.add(fn); return () => listeners.delete(fn); },
    get connected() { return connected; },
  };
})();
