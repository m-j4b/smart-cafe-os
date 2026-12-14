// Data access layer: the UI only calls these functions, never fetch() directly.
// Swapping mock -> SQLite -> live YOLO happens on the server; this file stays the same.
const Api = (() => {
  const BASE = "";   // same origin as the FastAPI server

  let tableSession = "";   // guest page only: set after an NFC tap

  async function request(method, path, body) {
    const headers = body ? { "Content-Type": "application/json" } : {};
    if (tableSession) headers["X-Table-Session"] = tableSession;
    const res = await fetch(BASE + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(data.detail || `${res.status} ${res.statusText}`), { status: res.status });
    return data;
  }

  return {
    setSession: (token) => { tableSession = token || ""; },
    session: () => request("GET", "/api/session"),
    loyaltyCard: (card_id = "") => request("POST", "/api/loyalty/card", { card_id }),
    cardInfo: (id) => request("GET", `/api/loyalty/cards/${encodeURIComponent(id)}`),
    loyaltyRedeem: () => request("POST", "/api/loyalty/redeem"),
    buzz: (id) => request("POST", `/api/orders/${encodeURIComponent(id)}/buzz`),
    nfcTags: (key) => request("GET", "/api/nfc/tags" + (key ? `?key=${encodeURIComponent(key)}` : "")),
    health: () => request("GET", "/api/health"),
    menu: () => request("GET", "/api/menu"),
    tables: () => request("GET", "/api/tables"),
    setTableState: (id, state) => request("POST", `/api/tables/${encodeURIComponent(id)}/state`, { state }),
    approvals: (status) => request("GET", "/api/approvals" + (status ? `?status=${status}` : "")),
    approve: (id, note = "") => request("POST", `/api/approvals/${encodeURIComponent(id)}/approve`, { note }),
    reject: (id, note = "") => request("POST", `/api/approvals/${encodeURIComponent(id)}/reject`, { note }),
    vision: () => request("GET", "/api/vision/latest"),
    audit: () => request("GET", "/api/audit"),
    kpis: () => request("GET", "/api/kpis"),
    qrMenu: () => request("GET", "/api/qr/menu"),
    qrOrder: (body) => request("POST", "/api/qr/orders", body),
    qrStatus: (id, token) => request("GET", `/api/qr/orders/${encodeURIComponent(id)}?token=${encodeURIComponent(token)}`),
    orders: (includeDone) => request("GET", "/api/orders" + (includeDone ? "?include_done=true" : "")),
    setPrep: (id, status) => request("POST", `/api/orders/${encodeURIComponent(id)}/prep`, { status }),
    board: () => request("GET", "/api/board"),
    pushKey: () => request("GET", "/api/push/key"),
    pushSubscribe: (body) => request("POST", "/api/push/subscribe", body),
    report: () => request("GET", "/api/report/daily"),
    reportSummary: (ai = true) => request("POST", `/api/report/daily/summary?ai=${ai}`),
    agentStatus: () => request("GET", "/api/agent/status"),
    agentOrder: (text) => request("POST", "/api/agent/order", { text }),
    callStaff: (table_id, reason = "") => request("POST", "/api/call_staff", { table_id, reason }),
    billRequest: (table_id) => request("POST", "/api/bill/request", { table_id }),
    tab: (table) => request("GET", `/api/tab?table=${encodeURIComponent(table)}`),
    staffAlerts: (status = "open") => request("GET", `/api/staff/alerts?status=${status}`),
    staffAlert: (id) => request("GET", `/api/staff/alerts/${encodeURIComponent(id)}`),
    alertDone: (id, by = "staff") => request("POST", `/api/staff/alerts/${encodeURIComponent(id)}/done`, { by }),
    day: (body) => request("POST", "/api/judges/day", body),
    judgesState: () => request("GET", "/api/judges/state"),
    runScenario: (body) => request("POST", "/api/judges/scenario", body),
    simEvent: (body) => request("POST", "/api/sim/event", body),
    editApproval: (id, items, note = "") => request("POST", `/api/approvals/${encodeURIComponent(id)}/edit`, { items, note }),
    inventory: () => request("GET", "/api/inventory"),
    purchaseOrders: (status) => request("GET", "/api/purchase_orders" + (status ? `?status=${status}` : "")),
    poDraft: (items = null, note = "") => request("POST", "/api/purchase_orders/draft", { items, note }),
    poEdit: (id, items, note = "") => request("POST", `/api/purchase_orders/${encodeURIComponent(id)}/edit`, { items, note }),
    poApprove: (id, note = "") => request("POST", `/api/purchase_orders/${encodeURIComponent(id)}/approve`, { note }),
    poReject: (id, note = "") => request("POST", `/api/purchase_orders/${encodeURIComponent(id)}/reject`, { note }),
    poReceive: (id) => request("POST", `/api/purchase_orders/${encodeURIComponent(id)}/receive`),
    lostItems: (status) => request("GET", "/api/lost_items" + (status ? `?status=${status}` : "")),
    lostReturned: (id, note = "") => request("POST", `/api/lost_items/${encodeURIComponent(id)}/returned`, { note }),
    decisions: (limit = 80) => request("GET", `/api/decisions?limit=${limit}`),
  };
})();
