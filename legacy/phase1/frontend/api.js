// Data access layer: the UI only calls these functions, never fetch() directly.
// Swapping mock -> SQLite -> live YOLO happens on the server; this file stays the same.
const Api = (() => {
  const BASE = "";   // same origin as the FastAPI server

  async function request(method, path, body) {
    const res = await fetch(BASE + path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `${res.status} ${res.statusText}`);
    return data;
  }

  return {
    health: () => request("GET", "/api/health"),
    menu: () => request("GET", "/api/menu"),
    tables: () => request("GET", "/api/tables"),
    setTableState: (id, state) => request("POST", `/api/tables/${encodeURIComponent(id)}/state`, { state }),
    approvals: (status) => request("GET", "/api/approvals" + (status ? `?status=${status}` : "")),
    approve: (id, note = "") => request("POST", `/api/approvals/${encodeURIComponent(id)}/approve`, { note }),
    reject: (id, note = "") => request("POST", `/api/approvals/${encodeURIComponent(id)}/reject`, { note }),
    vision: () => request("GET", "/api/vision/latest"),
    audit: () => request("GET", "/api/audit"),
    qrMenu: () => request("GET", "/api/qr/menu"),
    qrOrder: (body) => request("POST", "/api/qr/orders", body),
    qrStatus: (id, token) => request("GET", `/api/qr/orders/${encodeURIComponent(id)}?token=${encodeURIComponent(token)}`),
    orders: (includeDone) => request("GET", "/api/orders" + (includeDone ? "?include_done=true" : "")),
    setPrep: (id, status) => request("POST", `/api/orders/${encodeURIComponent(id)}/prep`, { status }),
    agentStatus: () => request("GET", "/api/agent/status"),
    agentOrder: (text) => request("POST", "/api/agent/order", { text }),
  };
})();
