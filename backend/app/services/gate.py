from __future__ import annotations
import json
from typing import Any

# 开写前校验闸：全局只贯彻一种口径。
# 选定臂 = 未校验硬拒。未到「已校验」的包不允许落槽；整笔失败，
# 目标槽不进入「完好」，开单缺口不记成功。
GATE_ARM = "verify-gate-hard-reject"
GATE_ARM_LABEL = "开写前未校验硬拒落槽"
VERIFIED = "已校验"
VERIFYING = "校验中"
UNVERIFIED = "未校验"
WRITING = "写闪中"
INTACT = "完好"

# 写闪单状态。已拒绝 / 已回滚 都不是成功落槽。
ORDER_WRITING = "写闪中"
ORDER_DONE = "已完成"
ORDER_REJECTED = "已拒绝"
ORDER_ROLLED_BACK = "已回滚"
ORDER_FAILED = "已失败"

GATE_PASS = "放行"
GATE_HARD_REJECT = "硬拒"


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def loads(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def slot_view(row: Any) -> dict:
    """点开写闪前的目标槽快照。回滚时按此逐字段还原。"""
    return {
        "id": row["id"],
        "board_id": row["board_id"],
        "slot_key": row["slot_key"],
        "role": row["role"],
        "firmware_id": row["firmware_id"],
        "write_state": row["write_state"],
        "boot_color": row["boot_color"],
    }


def firmware_view(row: Any) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "version": row["version"],
        "digest": row["digest"],
        "verify_state": row["verify_state"],
    }


def gate_check(fw_row: Any) -> tuple[bool, str]:
    """开写前校验闸的唯一裁决点。两种臂只在 GATE_ARM 上分叉，这里固定为硬拒臂。"""
    state = fw_row["verify_state"]
    if state == VERIFIED:
        return True, ""
    reason = f"固件 {fw_row['version']} 校验态为「{state}」，未过校验，按硬拒臂整笔拒绝落槽"
    return False, reason


def build_receipt(
    *,
    arm: str,
    gate: str,
    verify_state: str | None,
    landed: bool,
    reason: str = "",
    slot_before: dict | None = None,
    slot_after: dict | None = None,
    at: str = "",
) -> dict:
    return {
        "arm": arm,
        "arm_label": GATE_ARM_LABEL,
        "gate": gate,
        "verify_state": verify_state,
        "landed": landed,
        "reason": reason,
        "slot_before": slot_before,
        "slot_after": slot_after,
        "at": at,
    }


def slot_verdict(slot: dict, fw_verify: str | None, order: dict | None) -> dict:
    """读侧可重放的落成判定。

    只依赖三样事实：槽写态、槽上固件的当前校验态、以及关联写闪单的回执。
    未校验的包无论槽写态如何，都不得被判成「落成」。
    """
    write_state = slot.get("write_state")
    verify_ok = fw_verify == VERIFIED
    write_ok = write_state == INTACT
    landed = bool(write_ok and verify_ok)
    if landed:
        verdict, gap = "落成", None
    elif write_state == WRITING:
        verdict = "闪中未落成"
        gap = None if verify_ok else "校验缺口：开写时包未校验"
    elif write_ok and not verify_ok:
        verdict, gap = "未落成", "校验缺口：槽虽完好但包未校验"
    elif write_state in (None, "空"):
        verdict, gap = "未落成", None
    else:
        verdict, gap = "未落成", None
    return {
        "landed": landed,
        "verdict": verdict,
        "gap": gap,
        "facts": {
            "write_state": write_state,
            "firmware_verify_state": fw_verify,
            "write_ok": write_ok,
            "verify_ok": verify_ok,
            "order_id": order["id"] if order else None,
            "order_status": order["status"] if order else None,
            "order_gate": order["gate_result"] if order else None,
            "order_slot_landed": bool(order["slot_landed"]) if order else None,
        },
    }
