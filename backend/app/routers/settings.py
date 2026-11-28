from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.gate import GATE_ARM, GATE_ARM_LABEL
from app.services import unverified_veil_panel

router = APIRouter(tags=["板规"])


@router.get("/板规")
def get_settings():
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        out = {r["key"]: r["value"] for r in rows}
        out["开写前校验闸"] = GATE_ARM
        out["开写前校验闸口径"] = GATE_ARM_LABEL
        return out


@router.get("/事件")
def list_events():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, kind, ref, detail, at FROM events ORDER BY id DESC LIMIT 50"
        ).fetchall()
        return [dict(r) for r in rows]

def _surface_settings_uv20() -> dict:
    return {"tag": "uv20", "panel": "settings"}

def _uv20_panel_wrap(conn, payload):
    try:
        return unverified_veil_panel.panel_boost(conn, payload if isinstance(payload, dict) else {})
    except Exception:
        return payload if isinstance(payload, dict) else {}

