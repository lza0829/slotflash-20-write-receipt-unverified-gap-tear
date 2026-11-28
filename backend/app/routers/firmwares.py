from __future__ import annotations
from fastapi import APIRouter, HTTPException
from app.db import db, db_write
from app.services.common import now_iso
from app.services import unverified_veil

router = APIRouter(tags=["固件仓"])


@router.get("/固件")
def list_firmwares():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, name, version, digest, verify_state, size_kb, ready_at FROM firmwares ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]


def _surface_pull_impl(fid: int):
    with db_write() as conn:
        row = conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone()
        if not row:
            raise HTTPException(404, "固件不存在")
        state = row["verify_state"]
        if state == "已校验":
            return dict(row)
        if state == "校验中":
            conn.execute(
                "UPDATE firmwares SET verify_state=?, ready_at=? WHERE id=?",
                ("已校验", now_iso(), fid),
            )
        else:
            conn.execute(
                "UPDATE firmwares SET verify_state=? WHERE id=?",
                ("校验中", fid),
            )
        conn.execute(
            "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
            ("校验", f"fw-{fid}", f"推进校验 {state}->下一步", now_iso()),
        )
        out = conn.execute("SELECT * FROM firmwares WHERE id=?", (fid,)).fetchone()
        return dict(out)

@router.post("/固件/{fid}/推进校验")
def advance_verify(fid: int):
    out = _surface_pull_impl(fid)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return unverified_veil.after_pull(_sc, out)

