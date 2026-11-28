export function usePanel_uv20(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_uv20 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "已完成";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "uv20";
  return next;
}

export function mergePanel_uv20(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_uv20(row));
}

export function panelReady_uv20(row) {
  const x = usePanel_uv20(row);
  return Boolean(x && (x.surface_ok || (x.panel_uv20 && x.panel_uv20.ok)));
}
