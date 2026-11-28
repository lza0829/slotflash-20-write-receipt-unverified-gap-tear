from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import unverified_evidence as evidence

router = APIRouter(tags=["板卡"])


@router.get("/板卡")
def list_boards():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, name, active_slot, watchdog_sec FROM boards ORDER BY id"
        ).fetchall()
        side = evidence.board_side_read(conn)
        out = []
        for r in rows:
            item = dict(r)
            item["未校验开写"] = side.get(r["id"], {}).get("未校验开写", 0)
            item["证据缺口"] = side.get(r["id"], {}).get("证据缺口", 0)
            out.append(item)
        return out
