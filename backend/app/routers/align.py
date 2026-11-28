from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.gate import (
    GATE_ARM,
    GATE_ARM_LABEL,
    GATE_PASS,
    loads,
    slot_verdict,
)
from app.services import unverified_evidence as evidence

router = APIRouter(tags=["校验屏"])


def _surface_align_impl():
    with db() as conn:
        slots = conn.execute(
            """
            SELECT s.id, s.board_id, b.name AS board_name, s.slot_key, s.role, s.write_state,
                   s.boot_color, s.firmware_id, b.active_slot,
                   f.version AS firmware_version, f.verify_state AS firmware_verify_state
            FROM slots s JOIN boards b ON b.id=s.board_id
            LEFT JOIN firmwares f ON f.id=s.firmware_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        boots = conn.execute(
            "SELECT board_id, color, fail_streak, pending_slot FROM boot_chain"
        ).fetchall()
        orders = conn.execute(
            """
            SELECT id, board_id, target_slot, firmware_id, status, gate_result, gate_arm,
                   reject_reason, verify_state_at_open, slot_landed, receipt, closed_at
            FROM flash_orders ORDER BY id DESC LIMIT 50
            """
        ).fetchall()
        policy = conn.execute("SELECT mode, hold_sec FROM rollback_policy WHERE id=1").fetchone()

        # 每块板/每个槽找最近一张相关写闪单，作为读侧重放证据。
        latest: dict[tuple[int, str], dict] = {}
        for o in orders:  # 已按 id DESC
            key = (o["board_id"], o["target_slot"])
            latest.setdefault(key, dict(o))

        slot_rows = []
        gaps = []
        for s in slots:
            row = dict(s)
            linked = latest.get((s["board_id"], s["slot_key"]))
            if linked:
                linked["slot_landed"] = bool(linked["slot_landed"])
                linked["receipt"] = loads(linked["receipt"])
            verdict = slot_verdict(row, row["firmware_verify_state"], linked)
            row["落成"] = verdict
            if verdict["gap"]:
                gaps.append(
                    {
                        "board_id": s["board_id"],
                        "board_name": s["board_name"],
                        "slot_key": s["slot_key"],
                        "gap": verdict["gap"],
                        "order_id": verdict["facts"]["order_id"],
                    }
                )
            slot_rows.append(row)

        # 开单缺口：无槽但被硬拒的单，或槽完好却未校验的落成缺口，都单列可核。
        reject_gaps = [
            {
                "order_id": o["id"],
                "board_id": o["board_id"],
                "target_slot": o["target_slot"],
                "gate": o["gate_result"],
                "verify_state": o["verify_state_at_open"],
                "reason": o["reject_reason"],
            }
            for o in orders
            if o["gate_result"] != GATE_PASS
        ]

        receipts = [
            {
                "order_id": o["id"],
                "board_id": o["board_id"],
                "target_slot": o["target_slot"],
                "status": o["status"],
                "gate": o["gate_result"],
                "verify_state_at_open": o["verify_state_at_open"],
                "slot_landed": bool(o["slot_landed"]),
                "receipt": loads(o["receipt"]),
            }
            for o in orders
        ]

        claims, claim_gaps = evidence.unverified_claims(conn)
        green_gaps = evidence.green_without_evidence(conn)

        return {
            "闸": {
                "arm": GATE_ARM,
                "label": GATE_ARM_LABEL,
                "口径": "未校验一律硬拒落槽；校验态读取与落单同笔事务",
            },
            "未校验开写口径": {
                "arm": evidence.EVIDENCE_ARM,
                "label": evidence.EVIDENCE_ARM_LABEL,
            },
            "闪槽投影": slot_rows,
            "落成缺口": gaps,
            "开单缺口": reject_gaps,
            "未校验开写格": claims,
            "未校验证据缺口": claim_gaps,
            "绿无据": green_gaps,
            "写闪回执": receipts,
            "启动链投影": [dict(r) for r in boots],
            "写闪近单": [dict(r) for r in orders],
            "回退拨": dict(policy) if policy else {},
        }

@router.get("/校验")
def align_snapshot():
    return _surface_align_impl()

