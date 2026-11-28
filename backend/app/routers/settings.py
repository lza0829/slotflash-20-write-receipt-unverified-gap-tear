from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.gate import GATE_ARM, GATE_ARM_LABEL
from app.services import unverified_evidence as evidence

router = APIRouter(tags=["板规"])


@router.get("/板规")
def get_settings():
    with db() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        out = {r["key"]: r["value"] for r in rows}
        out["开写前校验闸"] = GATE_ARM
        out["开写前校验闸口径"] = GATE_ARM_LABEL
        out["未校验开写口径"] = evidence.EVIDENCE_ARM
        return out


@router.get("/事件")
def list_events():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, kind, ref, detail, at FROM events ORDER BY id DESC LIMIT 50"
        ).fetchall()
        return [dict(r) for r in rows]


@router.get("/审计")
def audit_side_read():
    """审计旁读：未校验开写格与证据缺口只从单据/事件可核事实派生。"""
    with db() as conn:
        cells, gaps = evidence.unverified_claims(conn)
        return {
            "口径": {
                "arm": evidence.EVIDENCE_ARM,
                "label": evidence.EVIDENCE_ARM_LABEL,
            },
            "未校验开写格": cells,
            "未校验证据缺口": gaps,
            "绿无据": evidence.green_without_evidence(conn),
        }

