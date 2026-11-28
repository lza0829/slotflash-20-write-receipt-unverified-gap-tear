import os
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

_tmpdir = tempfile.mkdtemp(prefix="slotflash-test-")
os.environ["SLOTFLASH_DB"] = str(Path(_tmpdir) / "test.db")

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.db import db_write, db  # noqa: E402


@pytest.fixture()
def client():
    with TestClient(app) as c:
        # 每个用例回到干净的种子形态：清掉单据与事件，槽恢复。
        with db_write() as conn:
            conn.execute("DELETE FROM flash_orders")
            conn.execute("DELETE FROM events")
            conn.execute("UPDATE firmwares SET verify_state='已校验', ready_at='seed' WHERE id=1")
            conn.execute("UPDATE firmwares SET verify_state='校验中', ready_at=NULL WHERE id=2")
            conn.execute("UPDATE slots SET role='现运行', firmware_id=1, write_state='完好', boot_color='绿' WHERE board_id=1 AND slot_key='A'")
            conn.execute("UPDATE slots SET role='空闲', firmware_id=NULL, write_state='空', boot_color='灰' WHERE board_id=1 AND slot_key='B'")
            conn.execute("UPDATE slots SET role='空闲', firmware_id=NULL, write_state='空', boot_color='灰' WHERE board_id=2 AND slot_key='A'")
            conn.execute("UPDATE slots SET role='现运行', firmware_id=1, write_state='完好', boot_color='绿' WHERE board_id=2 AND slot_key='B'")
        yield c


def slot(client, board_id, key):
    for s in client.get("/api/闪槽").json():
        if s["board_id"] == board_id and s["slot_key"] == key:
            return s
    raise AssertionError("槽不存在")


def orders(client):
    return client.get("/api/写闪单").json()
