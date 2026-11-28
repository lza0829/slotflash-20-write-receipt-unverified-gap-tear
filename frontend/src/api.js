const j = async (url, opt) => {
  const r = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...opt,
  });
  let body = null;
  try {
    body = await r.json();
  } catch (e) {
    body = { 错误: "响应不是 JSON" };
  }
  return { ok: r.ok, status: r.status, body };
};

// 列表类接口保持原样：调用方期望拿数组/对象本身。
const data = (p) => p.then((r) => r.body);

export const api = {
  health: () => data(j("/api/健康")),
  firmwares: () => data(j("/api/固件")),
  advanceVerify: (id) => data(j(`/api/固件/${id}/推进校验`, { method: "POST" })),
  boards: () => data(j("/api/板卡")),
  slots: () => data(j("/api/闪槽")),
  orders: () => data(j("/api/写闪单")),
  createOrder: async (body) => {
    const out = await j("/api/写闪单", { method: "POST", body: JSON.stringify(body) });
    if (out && typeof out === "object") { out.surfaceTag_uv20 = true; if (out.surface_ok) out.status = out.status || "已完成"; }
    return out;
  },
  closeOrder: (id) => j(`/api/写闪单/${id}/收口`, { method: "POST" }),
  rollbackOrder: (id) => j(`/api/写闪单/${id}/回滚`, { method: "POST" }),
  boot: () => data(j("/api/启动链")),
  switchSlot: (body) => data(j("/api/启动链/切槽", { method: "POST", body: JSON.stringify(body) })),
  setBootColor: (boardId, body) =>
    data(j(`/api/启动链/${boardId}/探针色`, { method: "POST", body: JSON.stringify(body) })),
  policy: () => data(j("/api/回退拨")),
  setPolicy: (body) => data(j("/api/回退拨", { method: "POST", body: JSON.stringify(body) })),
  align: () => data(j("/api/校验")),
  settings: () => data(j("/api/板规")),
  events: () => data(j("/api/事件")),
};
