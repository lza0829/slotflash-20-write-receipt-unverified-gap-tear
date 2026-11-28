import React, { useEffect, useState } from "react";
import { api } from "../api";

const clsOf = (v) => (v === "落成" ? "ok" : v === "闪中未落成" ? "run" : "bad");

export default function Align() {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  const load = () => api.align().then(setData).catch((e) => setErr(String(e)));
  useEffect(() => {
    load();
  }, []);
  if (err) return <p className="coral mono">加载失败：{err}</p>;
  if (!data) return <p className="muted">加载中…</p>;

  const arm = data.闸 || {};
  const slots = data.闪槽投影 || [];
  const boots = data.启动链投影 || [];
  const receipts = data.写闪回执 || [];
  const gaps = data.落成缺口 || [];
  const rejectGaps = data.开单缺口 || [];
  const claims = data.未校验开写格 || [];
  const claimGaps = data.未校验证据缺口 || [];
  const greenGaps = data.绿无据 || [];
  const policy = data.回退拨 || {};

  return (
    <div className="stack">
      <section className="panel">
        <h1>校验屏</h1>
        <p className="muted">把闪槽角色、写态、落成判定、开单缺口与回执拉到同一屏对读。</p>
        <p className="mono">
          闸：<span className="cyan">{arm.arm || "—"}</span> ｜ {arm.口径 || ""}
        </p>
        <p className="mono muted">
          未校验开写口径：{data.未校验开写口径?.label || "—"}
        </p>
        <p className="mono muted">
          回退拨：{policy.mode || "—"} / {policy.hold_sec ?? "—"}s
        </p>
        <button className="btn" onClick={load}>
          重读
        </button>
      </section>

      <section className="panel">
        <h2>闪槽投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>槽</th>
              <th>角色灯</th>
              <th>写态</th>
              <th>包校验态</th>
              <th>落成判定</th>
              <th>板现运行</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((r) => (
              <tr key={`${r.board_id}-${r.slot_key}`}>
                <td>{r.board_name}</td>
                <td>{r.slot_key}</td>
                <td className={`slot-lamp ${r.role === "现运行" ? "run" : r.boot_color === "绿" ? "ok" : ""}`}>
                  <i />
                  {r.role}/{r.boot_color}
                </td>
                <td>{r.write_state}</td>
                <td className={r.firmware_verify_state === "已校验" ? "cyan" : "coral"}>
                  {r.firmware_verify_state || "—"}
                </td>
                <td>
                  <span className={`slot-lamp ${clsOf(r.落成?.verdict)}`}>
                    <i />
                    {r.落成?.verdict || "—"}
                  </span>
                  {r.落成?.gap && <div className="mono coral">{r.落成.gap}</div>}
                </td>
                <td className="cyan">{r.active_slot}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2 className="coral">落成缺口（槽侧）</h2>
        {gaps.length === 0 ? (
          <p className="muted mono">无：所有槽都没有「完好却未校验」的伪落成。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>板卡</th>
                <th>槽</th>
                <th>关联单</th>
                <th>缺口</th>
              </tr>
            </thead>
            <tbody>
              {gaps.map((g, i) => (
                <tr key={i}>
                  <td>{g.board_name}</td>
                  <td>{g.slot_key}</td>
                  <td>{g.order_id ?? "—"}</td>
                  <td className="coral">{g.gap}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2 className="coral">未校验开写格（标记 ∪ 回执 ∪ 缺口 ∪ 审计）</h2>
        {claims.length === 0 ? (
          <p className="muted mono">无：没有未校验仍开写的宣称。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>单</th>
                <th>板卡/槽</th>
                <th>校验@开单</th>
                <th>标记</th>
                <th>回执</th>
                <th>缺口</th>
                <th>审计</th>
                <th>证据</th>
              </tr>
            </thead>
            <tbody>
              {claims.map((c) => (
                <tr key={c.order_id}>
                  <td>{c.order_id}</td>
                  <td>
                    #{c.board_id}/{c.target_slot}
                  </td>
                  <td className="coral">{c.verify_state_at_open || "—"}</td>
                  {["未校验标记", "写闪回执", "未校验缺口", "审计旁读"].map((k) => (
                    <td key={k} className={c.证据?.[k] ? "cyan" : "coral"}>
                      {c.证据?.[k] ? "有" : "缺"}
                    </td>
                  ))}
                  <td className={c.证据齐 ? "cyan" : "coral"}>{c.证据齐 ? "齐" : "不全"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2 className="coral">未校验证据缺口</h2>
        {claimGaps.length === 0 ? (
          <p className="muted mono">无：每笔未校验开写宣称都能四件证据可核。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>单</th>
                <th>板卡/槽</th>
                <th>缺口</th>
              </tr>
            </thead>
            <tbody>
              {claimGaps.map((g) => (
                <tr key={g.order_id}>
                  <td>{g.order_id}</td>
                  <td>
                    #{g.board_id}/{g.target_slot}
                  </td>
                  <td className="coral">{g.缺口}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2 className="coral">绿无据（宣称落成但收口证据不全）</h2>
        {greenGaps.length === 0 ? (
          <p className="muted mono">无：没有绿了却拿不出收口证据的单。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>单</th>
                <th>板卡/槽</th>
                <th>状态</th>
                <th>缺口</th>
              </tr>
            </thead>
            <tbody>
              {greenGaps.map((g) => (
                <tr key={g.order_id}>
                  <td>{g.order_id}</td>
                  <td>
                    #{g.board_id}/{g.target_slot}
                  </td>
                  <td className="coral">{g.status}</td>
                  <td className="coral">{g.缺口}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2 className="coral">开单缺口（硬拒留痕）</h2>
        {rejectGaps.length === 0 ? (
          <p className="muted mono">无：没有未过校验闸而落单的记录。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>单</th>
                <th>板卡</th>
                <th>目标槽</th>
                <th>校验@开单</th>
                <th>闸</th>
                <th>拒因</th>
              </tr>
            </thead>
            <tbody>
              {rejectGaps.map((g) => (
                <tr key={g.order_id}>
                  <td>{g.order_id}</td>
                  <td>#{g.board_id}</td>
                  <td>{g.target_slot}</td>
                  <td className="coral">{g.verify_state || "—"}</td>
                  <td className="coral">{g.gate}</td>
                  <td className="mono">{g.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h2>写闪回执</h2>
        <table className="table">
          <thead>
            <tr>
              <th>单</th>
              <th>板卡/槽</th>
              <th>状态</th>
              <th>闸</th>
              <th>校验@开单</th>
              <th>落成</th>
              <th>回执</th>
            </tr>
          </thead>
          <tbody>
            {receipts.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  暂无回执
                </td>
              </tr>
            ) : (
              receipts.map((r) => (
                <tr key={r.order_id}>
                  <td>{r.order_id}</td>
                  <td>
                    #{r.board_id}/{r.target_slot}
                  </td>
                  <td className={r.gate === "硬拒" ? "coral" : ""}>{r.status}</td>
                  <td className={r.gate === "硬拒" ? "coral" : "cyan"}>{r.gate || "—"}</td>
                  <td className="mono">{r.verify_state_at_open || "—"}</td>
                  <td className={r.slot_landed ? "cyan" : "muted"}>{r.slot_landed ? "已落成" : "未落成"}</td>
                  <td className="mono muted">
                    {r.receipt ? `${r.receipt.gate}${r.receipt.reason ? ` / ${r.receipt.reason}` : ""}` : "—"}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>启动链投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>启动色</th>
              <th>连败</th>
              <th>在途槽</th>
            </tr>
          </thead>
          <tbody>
            {boots.map((r) => (
              <tr key={r.board_id}>
                <td>#{r.board_id}</td>
                <td>
                  <span
                    className={`slot-lamp ${r.color === "绿" ? "ok" : r.color === "红" ? "bad" : "run"}`}
                  >
                    <i />
                    {r.color}
                  </span>
                </td>
                <td>{r.fail_streak}</td>
                <td>{r.pending_slot || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
