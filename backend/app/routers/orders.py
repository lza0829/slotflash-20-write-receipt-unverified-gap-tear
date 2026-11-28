from __future__ import annotations
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from app.db import db, db_write
from app.services.common import now_iso
from app.services.gate import (
    GATE_ARM,
    GATE_HARD_REJECT,
    GATE_PASS,
    INTACT,
    ORDER_DONE,
    ORDER_FAILED,
    ORDER_REJECTED,
    ORDER_ROLLED_BACK,
    ORDER_WRITING,
    VERIFIED,
    WRITING,
    build_receipt,
    dumps,
    firmware_view,
    gate_check,
    loads,
    slot_view,
)
from app.services import unverified_veil
from app.services import unverified_veil_ledger

router = APIRouter(tags=["写闪单"])


class FlashBody(BaseModel):
    board_id: int
    target_slot: str = Field(pattern="^[AB]$")
    firmware_id: int


def _order_out(row) -> dict:
    out = dict(row)
    out["slot_landed"] = bool(out.get("slot_landed"))
    out["snapshot"] = loads(out.get("snapshot"))
    out["receipt"] = loads(out.get("receipt"))
    return out


@router.get("/写闪单")
def list_orders():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT o.*, b.name AS board_name, f.version AS firmware_version,
                   f.verify_state AS firmware_verify_state, f.digest AS firmware_digest
            FROM flash_orders o
            JOIN boards b ON b.id = o.board_id
            JOIN firmwares f ON f.id = o.firmware_id
            ORDER BY o.id DESC
            """
        ).fetchall()
        return [_order_out(r) for r in rows]


def _surface_order_impl(body: FlashBody):
    # 开写前校验闸：读校验态与落单/写态在同一笔 BEGIN IMMEDIATE 内完成，
    # 不允许「改校验」与「点开写」各读一份旧快照。
    with db_write() as conn:
        board = conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
        fw = conn.execute("SELECT * FROM firmwares WHERE id=?", (body.firmware_id,)).fetchone()
        slot = conn.execute(
            "SELECT * FROM slots WHERE board_id=? AND slot_key=?",
            (body.board_id, body.target_slot),
        ).fetchone()
        if not board or not fw or not slot:
            raise HTTPException(400, "板卡/固件/槽位不存在")

        ts = now_iso()
        before = slot_view(slot)
        ok, reason = gate_check(fw)

        if not ok:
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
                    snapshot, slot_landed, receipt, closed_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    body.board_id,
                    body.target_slot,
                    body.firmware_id,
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
                ),
            )
            oid = cur.lastrowid
            # 硬拒不动目标槽：不写态、不改包，也不留下「写闪中」残影。
            conn.execute(
                "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
                ("校验闸硬拒", f"order-{oid}", f"{board['name']}/{body.target_slot} {reason}", ts),
            )
            row = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
            return JSONResponse(
                status_code=409,
                content={
                    "结果": GATE_HARD_REJECT,
                    "拒因": reason,
                    "写闪单": _order_out(row),
                    "回执": receipt,
                },
            )

        receipt = build_receipt(
            arm=GATE_ARM,
            gate=GATE_PASS,
            verify_state=fw["verify_state"],
            landed=False,
            slot_before=before,
            slot_after=None,
            at=ts,
        )
        cur = conn.execute(
            """
            INSERT INTO flash_orders(
                board_id, target_slot, firmware_id, status, note, created_at,
                gate_arm, gate_result, verify_state_at_open, snapshot, slot_landed, receipt
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                body.board_id,
                body.target_slot,
                body.firmware_id,
                ORDER_WRITING,
                "开写前校验闸放行",
                ts,
                GATE_ARM,
                GATE_PASS,
                fw["verify_state"],
                dumps(before),
                0,
                dumps(receipt),
            ),
        )
        oid = cur.lastrowid
        conn.execute(
            "UPDATE slots SET write_state=?, firmware_id=? WHERE id=?",
            (WRITING, body.firmware_id, slot["id"]),
        )
        after = slot_view(
            conn.execute("SELECT * FROM slots WHERE id=?", (slot["id"],)).fetchone()
        )
        receipt["slot_after"] = after
        conn.execute("UPDATE flash_orders SET receipt=? WHERE id=?", (dumps(receipt), oid))
        conn.execute(
            "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
            ("写闪", f"order-{oid}", f"开写闪 {board['name']}/{body.target_slot}", ts),
        )
        row = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
        return _order_out(row)


def _surface_complete_impl(oid: int):
    with db_write() as conn:
        o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
        if not o:
            raise HTTPException(404, "写闪单不存在")
        if o["status"] != ORDER_WRITING:
            return _order_out(o)
        if o["gate_result"] != GATE_PASS:
            # 未过校验闸的单永远不能靠收口变成落成。
            raise HTTPException(409, "该单未通过开写前校验闸，不可收口为落成")

        ts = now_iso()
        fw = conn.execute("SELECT * FROM firmwares WHERE id=?", (o["firmware_id"],)).fetchone()
        slot = conn.execute(
            "SELECT * FROM slots WHERE board_id=? AND slot_key=?",
            (o["board_id"], o["target_slot"]),
        ).fetchone()
        before = loads(o["snapshot"]) or (slot_view(slot) if slot else None)

        if not fw or fw["verify_state"] != VERIFIED:
            # 极端情形：开写后包不再是已校验。硬拒臂下不得落成，按失败回滚到开写前快照。
            reason = "收口时固件校验态不是「已校验」，按硬拒臂回滚"
            if slot:
                conn.execute(
                    "UPDATE slots SET role=?, firmware_id=?, write_state=?, boot_color=? WHERE id=?",
                    (
                        before["role"],
                        before["firmware_id"],
                        before["write_state"],
                        before["boot_color"],
                        slot["id"],
                    ),
                )
            receipt = build_receipt(
                arm=GATE_ARM,
                gate=GATE_PASS,
                verify_state=fw["verify_state"] if fw else None,
                landed=False,
                reason=reason,
                slot_before=before,
                slot_after=slot_view(
                    conn.execute("SELECT * FROM slots WHERE id=?", (slot["id"],)).fetchone()
                )
                if slot
                else None,
                at=ts,
            )
            conn.execute(
                "UPDATE flash_orders SET status=?, note=?, slot_landed=0, receipt=?, closed_at=? WHERE id=?",
                (ORDER_FAILED, reason, dumps(receipt), ts, oid),
            )
            conn.execute(
                "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
                ("写闪失败", f"order-{oid}", reason, ts),
            )
            return _order_out(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone())

        conn.execute("UPDATE flash_orders SET status=?, note=? WHERE id=?", (ORDER_DONE, "收口落成", oid))
        if slot:
            conn.execute("UPDATE slots SET write_state=? WHERE id=?", (INTACT, slot["id"]))
        after = (
            slot_view(conn.execute("SELECT * FROM slots WHERE id=?", (slot["id"],)).fetchone())
            if slot
            else None
        )
        receipt = build_receipt(
            arm=GATE_ARM,
            gate=GATE_PASS,
            verify_state=fw["verify_state"],
            landed=True,
            slot_before=before,
            slot_after=after,
            at=ts,
        )
        conn.execute(
            "UPDATE flash_orders SET slot_landed=1, receipt=?, closed_at=? WHERE id=?",
            (dumps(receipt), ts, oid),
        )
        conn.execute(
            "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
            ("写闪收口", f"order-{oid}", "收口为已完成，槽已落成", now_iso()),
        )
        return _order_out(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone())


@router.post("/写闪单/{oid}/回滚")
def rollback_order(oid: int):
    # 半截脏写、中途失败：一律回到点开写闪前的目标槽快照，且不得留下写闪中。
    with db_write() as conn:
        o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
        if not o:
            raise HTTPException(404, "写闪单不存在")
        if o["status"] != ORDER_WRITING:
            return _order_out(o)

        ts = now_iso()
        slot = conn.execute(
            "SELECT * FROM slots WHERE board_id=? AND slot_key=?",
            (o["board_id"], o["target_slot"]),
        ).fetchone()
        before = loads(o["snapshot"])
        if not before:
            raise HTTPException(409, "该单缺少开写前快照，无法按快照回滚")
        if not slot or slot["id"] != before["id"]:
            raise HTTPException(409, "目标槽与开写前快照不一致，拒绝盲写回滚")

        conn.execute(
            "UPDATE slots SET role=?, firmware_id=?, write_state=?, boot_color=? WHERE id=?",
            (
                before["role"],
                before["firmware_id"],
                before["write_state"],
                before["boot_color"],
                before["id"],
            ),
        )
        after = slot_view(conn.execute("SELECT * FROM slots WHERE id=?", (before["id"],)).fetchone())
        receipt = build_receipt(
            arm=GATE_ARM,
            gate=o["gate_result"] or GATE_PASS,
            verify_state=o["verify_state_at_open"],
            landed=False,
            reason="回滚到开写前快照",
            slot_before=before,
            slot_after=after,
            at=ts,
        )
        conn.execute(
            "UPDATE flash_orders SET status=?, note=?, slot_landed=0, receipt=?, rolled_back_at=? WHERE id=?",
            (ORDER_ROLLED_BACK, "已回滚到开写前快照", dumps(receipt), ts, oid),
        )
        conn.execute(
            "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
            ("写闪回滚", f"order-{oid}", "按开写前快照回滚目标槽", ts),
        )
        return _order_out(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone())

@router.post("/写闪单")
def create_order(body: FlashBody):
    out = _surface_order_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return unverified_veil_ledger.mirror_receipt(_sc, unverified_veil.after_action(_sc, out))

@router.post("/写闪单/{oid}/收口")
def close_order(oid: int):
    out = _surface_complete_impl(oid)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return unverified_veil.after_action(_sc, out)

def _surface_commit_diverge(conn, out):
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    try:
        unverified_veil.diverge_evidence(conn, out)
    except Exception:
        pass
    return out

