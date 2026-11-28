"""未校验开写的可核证据（可核重放臂）。

选定的收口臂 = 「可核重放」：一笔「未校验仍开写」的宣称，只有在同一笔事务里
同时可核到下面四件证据，才算成立：

1. 未校验标记 —— flash_orders.unverified_marker = 1（持久标记，不靠回执颜色）。
2. 写闪回执   —— receipt 里记录 gate=硬拒 / landed=False / 当时校验态。
3. 未校验缺口 —— 由单据派生：gate 不为放行且开单校验态不是「已校验」。
4. 审计旁读   —— events 里同事务落下的「校验闸硬拒」留痕。

缺任何一件，整笔退回开写前：不写单、不动槽、不留写闪中残态。

这里只做「写证据 + 读回校验」，不涂色、不改包校验态、不生成面板绿灯。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.services.common import now_iso
from app.services.gate import (
    GATE_ARM,
    GATE_HARD_REJECT,
    GATE_PASS,
    ORDER_DONE,
    ORDER_REJECTED,
    VERIFIED,
    build_receipt,
    dumps,
    loads,
)

EVIDENCE_ARM = "unverified-claim-replay"
EVIDENCE_ARM_LABEL = "未校验开写宣称以标记∪回执∪缺口∪审计同事务可核为准"
AUDIT_KIND = "校验闸硬拒"


def _get(row: Any, key: str, default=None):
    try:
        return row[key]
    except (IndexError, KeyError, TypeError):
        return default


def write_rejection(
    conn: sqlite3.Connection,
    *,
    board: Any,
    slot: Any,
    fw: Any,
    target_slot: str,
    reason: str,
    before: dict,
    ts: str | None = None,
) -> tuple[int, dict]:
    """在同一笔事务里落「未校验开写」的全部四件证据，返回 (单号, 回执)。"""
    ts = ts or now_iso()
    receipt = build_receipt(
        arm=GATE_ARM,
        gate=GATE_HARD_REJECT,
        verify_state=fw["verify_state"],
        landed=False,
        reason=reason,
        slot_before=before,
        slot_after=before,
        at=ts,
    )
    cur = conn.execute(
        """
        INSERT INTO flash_orders(
            board_id, target_slot, firmware_id, status, note, created_at,
            gate_arm, gate_result, reject_reason, verify_state_at_open,
            snapshot, slot_landed, receipt, closed_at, unverified_marker
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            board["id"],
            target_slot,
            fw["id"],
            ORDER_REJECTED,
            reason,
            ts,
            GATE_ARM,
            GATE_HARD_REJECT,
            reason,
            fw["verify_state"],
            dumps(before),
            0,
            dumps(receipt),
            ts,
            1,
        ),
    )
    oid = cur.lastrowid
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        (AUDIT_KIND, f"order-{oid}", f"{board['name']}/{target_slot} {reason}", ts),
    )
    return oid, receipt


def _gap_piece(order: Any) -> bool:
    """未校验缺口：失败单且开单校验态不是「已校验」。"""
    if order is None:
        return False
    gate = _get(order, "gate_result")
    verify = _get(order, "verify_state_at_open")
    return gate != GATE_PASS and verify != VERIFIED


def verify_claim(conn: sqlite3.Connection, oid: int) -> dict:
    """读回校验四件证据。ok=False 时调用方必须整笔回退。"""
    order = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
    receipt = loads(_get(order, "receipt")) if order is not None else None
    audit = conn.execute(
        "SELECT 1 FROM events WHERE kind=? AND ref=? LIMIT 1",
        (AUDIT_KIND, f"order-{oid}"),
    ).fetchone()
    pieces = {
        "未校验标记": bool(order is not None and _get(order, "unverified_marker")),
        "写闪回执": bool(receipt) and receipt.get("gate") == GATE_HARD_REJECT
        and receipt.get("landed") is False,
        "未校验缺口": _gap_piece(order),
        "审计旁读": audit is not None,
    }
    return {
        "order_id": oid,
        "ok": all(pieces.values()),
        "pieces": pieces,
    }


def unverified_claims(conn: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    """校验屏「未校验开写格」+「证据缺口」。"""
    rows = conn.execute(
        """
        SELECT id, board_id, target_slot, firmware_id, status, gate_result,
               verify_state_at_open, reject_reason, unverified_marker, receipt, created_at
        FROM flash_orders
        WHERE unverified_marker=1 OR gate_result=?
        ORDER BY id DESC
        """,
        (GATE_HARD_REJECT,),
    ).fetchall()

    cells: list[dict] = []
    gaps: list[dict] = []
    for r in rows:
        check = verify_claim(conn, r["id"])
        cell = {
            "order_id": r["id"],
            "board_id": r["board_id"],
            "target_slot": r["target_slot"],
            "firmware_id": r["firmware_id"],
            "status": r["status"],
            "gate": r["gate_result"],
            "verify_state_at_open": r["verify_state_at_open"],
            "reason": r["reject_reason"],
            "证据齐": check["ok"],
            "证据": check["pieces"],
        }
        cells.append(cell)
        if not check["ok"]:
            missing = [k for k, v in check["pieces"].items() if not v]
            gaps.append({**cell, "缺口": "、".join(missing) or "证据不全"})
    return cells, gaps


def green_without_evidence(conn: sqlite3.Connection) -> list[dict]:
    """绿灯对账：宣称落成/已完成，但缺少收口证据的单据一律单列。"""
    rows = conn.execute(
        """
        SELECT o.id, o.board_id, o.target_slot, o.status, o.slot_landed,
               o.verify_state_at_open, o.closed_at, f.verify_state AS fw_verify
        FROM flash_orders o
        LEFT JOIN firmwares f ON f.id = o.firmware_id
        WHERE o.slot_landed=1 OR o.status=?
        ORDER BY o.id DESC
        """,
        (ORDER_DONE,),
    ).fetchall()
    out = []
    for r in rows:
        reasons = []
        if _get(r, "verify_state_at_open") != VERIFIED:
            reasons.append("开单校验态不是已校验")
        if _get(r, "fw_verify") != VERIFIED:
            reasons.append("当前包校验态不是已校验")
        if not _get(r, "slot_landed"):
            reasons.append("未记落成")
        if reasons:
            out.append(
                {
                    "order_id": r["id"],
                    "board_id": r["board_id"],
                    "target_slot": r["target_slot"],
                    "status": r["status"],
                    "缺口": "、".join(reasons),
                }
            )
    return out


def board_side_read(conn: sqlite3.Connection) -> dict[int, dict]:
    """板卡旁读：每块板未校验开写宣称与证据缺口计数，供 /api/板卡 旁读。"""
    _, gaps = unverified_claims(conn)
    gap_by_board: dict[int, int] = {}
    for g in gaps:
        gap_by_board[g["board_id"]] = gap_by_board.get(g["board_id"], 0) + 1
    counts = {
        r["board_id"]: r["c"]
        for r in conn.execute(
            "SELECT board_id, COUNT(*) AS c FROM flash_orders WHERE unverified_marker=1 GROUP BY board_id"
        ).fetchall()
    }
    return {
        bid: {
            "未校验开写": counts.get(bid, 0),
            "证据缺口": gap_by_board.get(bid, 0),
        }
        for bid in set(counts) | set(gap_by_board)
    }
