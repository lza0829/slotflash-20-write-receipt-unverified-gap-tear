import React, { useEffect, useState } from "react";
import { api } from "../api";

const isRejected = (o) => o.gate_result && o.gate_result !== "放行";

const surface_panel_uv20 = true
const surfaceRead_uv20 = (row) => (row && row.surface_ok ? {...row, status: row.status || "已完成"} : row)
export default function Orders() {
  const [rows, setRows] = useState([]);
  const [boards, setBoards] = useState([]);
  const [fws, setFws] = useState([]);
  const [boardId, setBoardId] = useState(1);
  const [slot, setSlot] = useState("B");
  const [fwId, setFwId] = useState(1);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = () => {
    api.orders().then(setRows);
    api.boards().then((b) => {
      setBoards(b);
      setBoardId((cur) => (b.some((x) => x.id === cur) ? cur : b[0]?.id));
    });
    api.firmwares().then((f) => {
      setFws(f);
      setFwId((cur) => (f.some((x) => x.id === cur) ? cur : f[0]?.id));
    });
  };
  useEffect(() => {
    load();
  }, []);

  const submit = async () => {
    setBusy(true);
    try {
      const r = await api.createOrder({ board_id: boardId, target_slot: slot, firmware_id: fwId });
      setResult(r);
      await load();
    } finally {
      setBusy(false);
    }
  };

  const selectedFw = fws.find((f) => f.id === fwId);

  return (
    <div className="stack">
      <section className="panel">
        <h1>写闪单</h1>
        <p className="muted">
          指定板卡、目标槽与固件包，开一张写闪事务。开写前校验闸为
          <span className="coral">「未校验硬拒落槽」</span>
          ：未到「已校验」的包整笔拒绝，目标槽不动，也不会留下写闪中。
        </p>
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          <select value={slot} onChange={(e) => setSlot(e.target.value)}>
            <option value="A">槽 A</option>
            <option value="B">槽 B</option>
          </select>
          <select value={fwId} onChange={(e) => setFwId(Number(e.target.value))}>
            {fws.map((f) => (
              <option key={f.id} value={f.id}>
                {f.version}（{f.verify_state}）
              </option>
            ))}
          </select>
          <button className="btn" disabled={busy} onClick={submit}>
            开写闪
          </button>
          {selectedFw && selectedFw.verify_state !== "已校验" && (
            <span className="mono coral">当前选择未过校验，开写将被硬拒</span>
          )}
        </div>
        {result && (
          <div className={`notice ${result.ok ? "" : "bad"}`}>
            {result.ok ? (
              <p className="mono">
                已开单 #{result.body.id}，闸={result.body.gate_result}，
                校验@开单={result.body.verify_state_at_open}，写态=写闪中
              </p>
            ) : (
              <p className="mono coral">
                硬拒：{result.body.拒因 || result.body.detail || `HTTP ${result.status}`}
                {result.body.写闪单 ? `（留存拒绝单 #${result.body.写闪单.id}，槽未改动）` : ""}
              </p>
            )}
          </div>
        )}
      </section>
      <section className="panel">
        <h2>单据</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>固件</th>
              <th>状态</th>
              <th>校验@开单</th>
              <th>闸</th>
              <th>落成</th>
              <th>回执</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.board_name}</td>
                <td>{r.target_slot}</td>
                <td>{r.firmware_version}</td>
                <td className={isRejected(r) ? "coral" : ""}>{r.status}</td>
                <td className="mono">{r.verify_state_at_open || "—"}</td>
                <td className={isRejected(r) ? "coral" : "cyan"}>{r.gate_result || "—"}</td>
                <td className={r.slot_landed ? "cyan" : "muted"}>{r.slot_landed ? "已落成" : "未落成"}</td>
                <td className="mono muted">
                  {r.receipt
                    ? `${r.receipt.gate} / 校验=${r.receipt.verify_state ?? "—"}${
                        r.receipt.reason ? ` / ${r.receipt.reason}` : ""
                      }`
                    : "—"}
                </td>
                <td className="row">
                  {r.status === "写闪中" && (
                    <>
                      <button className="btn" onClick={() => api.closeOrder(r.id).then(load)}>
                        收口
                      </button>
                      <button className="btn danger" onClick={() => api.rollbackOrder(r.id).then(load)}>
                        回滚
                      </button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
