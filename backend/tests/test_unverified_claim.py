"""未校验开写口径（可核重放臂）的复现矩阵。

选定臂：未校验开写宣称只有在同一笔事务里「未校验标记 ∪ 写闪回执 ∪ 未校验缺口
∪ 审计旁读」四件都可核时才成立；缺一件整笔退回开写前。
"""

from conftest import slot, orders


def open_order(client, board_id=1, slot="B", fw=2):
    return client.post(
        "/api/写闪单", json={"board_id": board_id, "target_slot": slot, "firmware_id": fw}
    )


def audit(client):
    return client.get("/api/审计").json()


def test_未校验开写绿无缺口_四件证据齐(client):
    """夹具1：未校验开写被硬拒，四件证据齐，不应出现「绿了却无缺口」。"""
    r = open_order(client, fw=2)  # 校验中
    assert r.status_code == 409
    body = r.json()
    assert body["结果"] == "硬拒"
    assert body["证据"]["ok"] is True
    assert body["写闪单"]["unverified_marker"] == 1
    assert all(body["证据"]["pieces"].values())

    snap = client.get("/api/校验").json()
    assert snap["未校验证据缺口"] == []
    assert len(snap["未校验开写格"]) == 1
    assert snap["未校验开写格"][0]["证据齐"] is True
    assert snap["绿无据"] == []


def test_硬拒后写席残留_目标槽干净(client):
    """夹具2：硬拒后不得留下写闪中残态。"""
    open_order(client, fw=2)
    s = slot(client, 1, "B")
    assert s["write_state"] == "空"
    assert s["firmware_id"] is None
    assert s["落成"]["landed"] is False
    assert all(o["status"] != "写闪中" for o in orders(client))


def test_审计有开写未校验格仍空_证据缺口被抓(client):
    """夹具3：审计侧证据被打散（缺审计留痕）时，必须报证据缺口并整笔不可核。"""
    from app.db import db_write

    r = open_order(client, fw=2).json()
    oid = r["写闪单"]["id"]
    # 打散审计旁读：删掉同事务落下的硬拒事件。
    with db_write() as conn:
        conn.execute("DELETE FROM events WHERE kind='校验闸硬拒' AND ref=?", (f"order-{oid}",))

    snap = client.get("/api/校验").json()
    assert len(snap["未校验证据缺口"]) == 1
    gap = snap["未校验证据缺口"][0]
    assert gap["order_id"] == oid
    assert "审计旁读" in gap["缺口"]
    assert snap["未校验开写格"][0]["证据"]["审计旁读"] is False
    # 审计旁读端点同样看得到这道缺口。
    a = audit(client)
    assert a["未校验证据缺口"][0]["order_id"] == oid


def test_未校验开写缺标记_证据缺口被抓(client):
    """夹具3b：未校验标记丢失时，不能靠回执颜色冒充证据齐。"""
    from app.db import db_write

    oid = open_order(client, fw=2).json()["写闪单"]["id"]
    with db_write() as conn:
        conn.execute("UPDATE flash_orders SET unverified_marker=0 WHERE id=?", (oid,))

    snap = client.get("/api/校验").json()
    claims = snap["未校验开写格"]
    assert claims and claims[0]["证据"]["未校验标记"] is False
    assert claims[0]["证据齐"] is False
    assert any(g["order_id"] == oid for g in snap["未校验证据缺口"])


def test_改校验与开写交错_无半截脏态(client):
    """夹具4：改校验（推进校验）与开写交错，结果必须自洽，不留半截。

    每一轮独立重置；在开写后若包被改回校验中，收口必须失败并回滚槽，不能留下
    「单已完成但包未校验」或「槽完好挂未校验包」。
    """
    import threading

    from app.db import db_write

    # 4a：先开写放行，再把包退回校验中，收口必须失败回滚。
    oid = open_order(client, fw=1).json()["id"]
    with db_write() as conn:
        conn.execute("UPDATE firmwares SET verify_state='校验中' WHERE id=1")
    r = client.post(f"/api/写闪单/{oid}/收口")
    assert r.status_code == 200
    assert r.json()["status"] == "已失败"
    s = slot(client, 1, "B")
    assert s["write_state"] == "空"
    assert s["firmware_id"] is None
    assert s["落成"]["landed"] is False

    # 4b：并发推进校验与开写，两种结局都必须自洽。
    with db_write() as conn:
        conn.execute("DELETE FROM flash_orders")
        conn.execute("UPDATE firmwares SET verify_state='校验中' WHERE id=2")

    results = []

    def verify():
        results.append(("verify", client.post("/api/固件/2/推进校验")))

    def flash():
        results.append(
            ("flash", client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2}))
        )

    ts = [threading.Thread(target=verify), threading.Thread(target=flash)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()

    flash_res = [r for kind, r in results if kind == "flash"][0]
    fw2 = [f for f in client.get("/api/固件").json() if f["id"] == 2][0]
    s = slot(client, 1, "B")
    latest = orders(client)[0]
    if flash_res.status_code == 200:
        assert latest["gate_result"] == "放行"
        assert s["write_state"] == "写闪中"
    else:
        assert flash_res.status_code == 409
        assert latest["gate_result"] == "硬拒"
        assert latest["unverified_marker"] == 1
        assert s["write_state"] == "空"
        assert s["firmware_id"] is None
    # 两种结局都不留半截：不会「单已完成但包未校验」，也不会「槽完好挂未校验包」。
    assert not (latest["status"] == "已完成" and fw2["verify_state"] != "已校验")
    assert not (s["write_state"] == "完好" and s["firmware_id"] == 2 and fw2["verify_state"] != "已校验")


def test_板卡旁读带未校验开写计数(client):
    """板卡旁读：未校验开写宣称与证据缺口在 /api/板卡 可核。"""
    open_order(client, board_id=1, fw=2)
    board = [b for b in client.get("/api/板卡").json() if b["id"] == 1][0]
    assert board["未校验开写"] == 1
    assert board["证据缺口"] == 0


def test_假绿灯面板键不被读(client):
    """旧假绿灯面板 settings 键不得影响校验屏判定。"""
    from app.db import db_write

    open_order(client, fw=2)
    with db_write() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES ('surface_ok','1') "
            "ON CONFLICT(key) DO UPDATE SET value='1'"
        )
    snap = client.get("/api/校验").json()
    # 没有 surface_ok / counts 之类的涂色字段，口径只来自真实证据。
    assert "surface_ok" not in snap
    assert snap["未校验证据缺口"] == []
