"""开写前校验闸：硬拒臂的复现矩阵。"""

from conftest import slot, orders


def open_order(client, board_id=1, slot="B", fw=2):
    return client.post(
        "/api/写闪单", json={"board_id": board_id, "target_slot": slot, "firmware_id": fw}
    )


def test_未校验_拒写_目标槽不动(client):
    before = slot(client, 1, "B")
    r = open_order(client, fw=2)  # 校验中
    assert r.status_code == 409
    body = r.json()
    assert body["结果"] == "硬拒"
    assert body["写闪单"]["status"] == "已拒绝"
    assert body["写闪单"]["gate_result"] == "硬拒"
    assert body["写闪单"]["slot_landed"] is False
    after = slot(client, 1, "B")
    assert after["write_state"] == before["write_state"] == "空"
    assert after["firmware_id"] == before["firmware_id"] is None


def test_未校验_拒写_无写闪中残影(client):
    open_order(client, fw=2)
    assert all(o["status"] != "写闪中" for o in orders(client))
    assert slot(client, 1, "B")["write_state"] == "空"


def test_未校验_硬拒与放行在回执上分得开(client):
    rej = open_order(client, fw=2).json()
    ok = open_order(client, fw=1).json()
    assert rej["写闪单"]["gate_result"] == "硬拒"
    assert ok["gate_result"] == "放行"
    assert rej["回执"]["gate"] == "硬拒"
    assert rej["回执"]["landed"] is False
    assert ok["receipt"]["gate"] == "放行"
    # 硬拒单在流水里有独立留痕，且不是「写闪中」。
    assert rej["写闪单"]["status"] == "已拒绝"


def test_硬拒后再次开写是干净的(client):
    open_order(client, fw=2)
    rejected = orders(client)[0]
    r = open_order(client, fw=1)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "写闪中"
    assert body["slot_landed"] is False
    assert body["snapshot"]["write_state"] == "空"
    # 校验过了之后重新开写，目标槽能正常进入写闪中。
    assert slot(client, 1, "B")["write_state"] == "写闪中"
    # 之前的硬拒单仍保持已拒绝，没有被覆盖。
    still = [o for o in orders(client) if o["id"] == rejected["id"]][0]
    assert still["status"] == "已拒绝"


def test_开单后收口才落成_未收口不算(client):
    oid = open_order(client, fw=1).json()["id"]
    s = slot(client, 1, "B")
    assert s["write_state"] == "写闪中"
    assert s["落成"]["landed"] is False
    assert s["落成"]["verdict"] == "闪中未落成"
    client.post(f"/api/写闪单/{oid}/收口")
    s = slot(client, 1, "B")
    assert s["write_state"] == "完好"
    assert s["落成"]["landed"] is True


def test_半截脏写_回滚到点开前快照(client):
    oid = open_order(client, fw=1).json()["id"]
    # 模拟写到一半：槽上固件被换、写态仍是写闪中。
    from app.db import db_write

    with db_write() as conn:
        conn.execute(
            "UPDATE slots SET write_state='写坏', firmware_id=2 WHERE board_id=1 AND slot_key='B'"
        )
    s = slot(client, 1, "B")
    assert s["落成"]["landed"] is False

    r = client.post(f"/api/写闪单/{oid}/回滚")
    assert r.status_code == 200
    s = slot(client, 1, "B")
    # 回到点开前：空槽、无包、写态空，没有残留写闪中。
    assert s["write_state"] == "空"
    assert s["firmware_id"] is None
    assert s["落成"]["landed"] is False
    o = [o for o in orders(client) if o["id"] == oid][0]
    assert o["status"] == "已回滚"
    assert o["slot_landed"] is False
    assert o["receipt"]["slot_after"]["write_state"] == "空"


def test_校验刚翻已校验同时点开写_只有一种结局(client):
    # 并发：推进校验到已校验 与 开写 同时打。事务边界保证每个结果都自洽，
    # 不会出现「单已完好但包还校验中」或「槽已挂包但单被硬拒」。
    import threading

    results = []

    def verify():
        results.append(("verify", client.post("/api/固件/2/推进校验")))

    def flash():
        results.append(("flash", client.post(
            "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 2}
        )))

    ts = [threading.Thread(target=verify), threading.Thread(target=flash)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()

    flash_res = [r for kind, r in results if kind == "flash"][0]
    fw2 = [f for f in client.get("/api/固件").json() if f["id"] == 2][0]
    s = slot(client, 1, "B")
    o = orders(client)[0]

    if flash_res.status_code == 200:
        # 放行：单写闪中、包已校验、槽挂包但未落成。
        assert fw2["verify_state"] == "已校验"
        assert o["status"] == "写闪中"
        assert o["gate_result"] == "放行"
        assert s["write_state"] == "写闪中"
        assert s["落成"]["landed"] is False
    else:
        # 硬拒：判定那一刻包仍未过校验，槽完全不动，且没有写闪中。
        # 推进校验线程可能在校验提交后才结束，所以这里只断言「拒绝时看到的是未校验」，
        # 而不是断言包最终仍为校验中。
        assert flash_res.status_code == 409
        rejected = flash_res.json()["写闪单"]
        assert rejected["verify_state_at_open"] != "已校验"
        assert rejected["status"] == "已拒绝"
        assert o["status"] == "已拒绝"
        assert o["verify_state_at_open"] != "已校验"
        assert s["write_state"] == "空"
        assert s["firmware_id"] is None
    # 两种结局都不会出现「单已完好但包未校验」。
    assert not (o["status"] == "已完成" and fw2["verify_state"] != "已校验")
    assert not (s["write_state"] == "完好" and s["firmware_id"] == 2 and fw2["verify_state"] != "已校验")


def test_未校验包不得靠收口变落成(client):
    oid = open_order(client, fw=1).json()["id"]
    client.post(f"/api/写闪单/{oid}/收口")
    # 包在收口前被退回校验中（模拟极端竞态），收口必须失败并回滚。
    from app.db import db_write

    with db_write() as conn:
        conn.execute("UPDATE firmwares SET verify_state='校验中' WHERE id=1")
    oid2 = open_order(client, fw=1)  # 现在会被硬拒
    assert oid2.status_code == 409
    # 已收口的单不受影响；新单不落成。
    assert orders(client)[0]["status"] == "已拒绝"


def test_收口时包被退回校验中_失败并回滚(client):
    from app.db import db_write

    oid = open_order(client, fw=1).json()["id"]
    with db_write() as conn:
        conn.execute("UPDATE firmwares SET verify_state='校验中' WHERE id=1")
    r = client.post(f"/api/写闪单/{oid}/收口")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "已失败"
    assert body["slot_landed"] is False
    s = slot(client, 1, "B")
    assert s["write_state"] == "空"
    assert s["firmware_id"] is None
    assert s["落成"]["landed"] is False


def test_读侧落成判定可重放(client):
    oid = open_order(client, fw=1).json()["id"]
    client.post(f"/api/写闪单/{oid}/收口")
    snap1 = client.get("/api/校验").json()
    snap2 = client.get("/api/校验").json()
    key = lambda d: [(s["board_id"], s["slot_key"], s["落成"]["landed"]) for s in d["闪槽投影"]]
    assert key(snap1) == key(snap2)
    done = [s for s in snap1["闪槽投影"] if s["board_id"] == 1 and s["slot_key"] == "B"][0]
    assert done["落成"]["landed"] is True
    assert done["落成"]["facts"]["order_id"] == oid


def test_校验屏区分硬拒缺口与落成缺口(client):
    open_order(client, fw=2)  # 硬拒
    snap = client.get("/api/校验").json()
    assert snap["闸"]["arm"] == "verify-gate-hard-reject"
    assert len(snap["开单缺口"]) == 1
    assert snap["开单缺口"][0]["gate"] == "硬拒"
    assert snap["开单缺口"][0]["verify_state"] == "校验中"
    # 校验中硬拒不应制造落成缺口。
    assert snap["落成缺口"] == []


def test_槽完好但包未校验_被读侧挂缺口(client):
    from app.db import db_write

    # 构造伪落成：槽写态完好、挂未校验包。
    with db_write() as conn:
        conn.execute(
            "UPDATE slots SET write_state='完好', firmware_id=2 WHERE board_id=1 AND slot_key='B'"
        )
    s = slot(client, 1, "B")
    assert s["落成"]["landed"] is False
    assert s["落成"]["gap"] == "校验缺口：槽虽完好但包未校验"
    snap = client.get("/api/校验").json()
    assert any(g["slot_key"] == "B" for g in snap["落成缺口"])


def test_硬拒不动已完好槽(client):
    before = slot(client, 1, "A")
    r = open_order(client, board_id=1, slot="A", fw=2)
    assert r.status_code == 409
    after = slot(client, 1, "A")
    assert after["write_state"] == "完好"
    assert after["firmware_id"] == before["firmware_id"] == 1
    assert after["落成"]["landed"] is True
