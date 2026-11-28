from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.gate import loads, slot_verdict
from app.services import unverified_veil_panel

router = APIRouter(tags=["闪槽"])


@router.get("/闪槽")
def list_slots():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.board_id, b.name AS board_name, s.slot_key, s.role,
                   s.firmware_id, f.version AS firmware_version,
                   f.verify_state AS firmware_verify_state,
                   s.write_state, s.boot_color
            FROM slots s
            JOIN boards b ON b.id = s.board_id
            LEFT JOIN firmwares f ON f.id = s.firmware_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        orders = conn.execute(
            """
            SELECT id, board_id, target_slot, status, gate_result, slot_landed
            FROM flash_orders ORDER BY id DESC
            """
        ).fetchall()
        latest: dict[tuple[int, str], dict] = {}
        for o in orders:
            latest.setdefault((o["board_id"], o["target_slot"]), dict(o))

        out = []
        for r in rows:
            row = dict(r)
            linked = latest.get((r["board_id"], r["slot_key"]))
            row["落成"] = slot_verdict(row, row["firmware_verify_state"], linked)
            out.append(row)
        return out

def _surface_slots_uv20() -> dict:
    return {"tag": "uv20", "panel": "slots"}

def _uv20_panel_wrap(conn, payload):
    try:
        return unverified_veil_panel.panel_boost(conn, payload if isinstance(payload, dict) else {})
    except Exception:
        return payload if isinstance(payload, dict) else {}

