from __future__ import annotations
import sqlite3
import threading
from contextlib import contextmanager
from app.config import DB_PATH

# 单进程内串行化写事务；跨进程由 SQLite 的 BEGIN IMMEDIATE + busy_timeout 兜底。
_WRITE_LOCK = threading.RLock()


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # 显式接管事务边界：读用 BEGIN，写用 BEGIN IMMEDIATE。
    conn.isolation_level = None
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 20000")
    return conn


@contextmanager
def db():
    """一致性读事务：一个请求内的多次 SELECT 看到同一快照。"""
    conn = connect()
    try:
        conn.execute("BEGIN")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


@contextmanager
def db_write():
    """写事务：BEGIN IMMEDIATE 立刻取写锁，把校验态读取与状态落库绑在同一笔。"""
    with _WRITE_LOCK:
        conn = connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()


# 写闪单在功能题里新增的列。老库通过 ALTER TABLE 补齐，避免只认新库。
_ORDER_COLUMNS = {
    "gate_arm": "TEXT",
    "gate_result": "TEXT",
    "reject_reason": "TEXT",
    "verify_state_at_open": "TEXT",
    "snapshot": "TEXT",
    "slot_landed": "INTEGER NOT NULL DEFAULT 0",
    "receipt": "TEXT",
    "closed_at": "TEXT",
    "rolled_back_at": "TEXT",
    # 未校验开写的持久标记。硬件/审计旁读据此确认这笔单是「未校验被硬拒」，
    # 而不是靠回执颜色或面板涂色来判断。
    "unverified_marker": "INTEGER NOT NULL DEFAULT 0",
}

# 旧版本「假绿灯」面板写进 settings 的键。升级时清掉，避免绿灯残影。
_LEGACY_FAKE_SURFACE_KEYS = (
    "veil_snap_uv20",
    "veil_ok_uv20",
    "veil_ord_uv20",
    "surface_ok",
    "surface_last",
    "mask_last_uv20",
    "mask_ok_uv20",
    "facade_last_uv20",
    "facade_ok_uv20",
    "panel_last_uv20",
    "panel_ok_uv20",
    "ledger_tag",
)


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, ddl in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS firmwares (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          version TEXT NOT NULL,
          digest TEXT NOT NULL,
          verify_state TEXT NOT NULL,
          size_kb INTEGER NOT NULL DEFAULT 0,
          ready_at TEXT
        );
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          active_slot TEXT NOT NULL,
          watchdog_sec INTEGER NOT NULL DEFAULT 30
        );
        CREATE TABLE IF NOT EXISTS slots (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          slot_key TEXT NOT NULL,
          role TEXT NOT NULL,
          firmware_id INTEGER,
          write_state TEXT NOT NULL,
          boot_color TEXT NOT NULL DEFAULT '灰',
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id),
          UNIQUE(board_id, slot_key)
        );
        CREATE TABLE IF NOT EXISTS flash_orders (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          target_slot TEXT NOT NULL,
          firmware_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id)
        );
        CREATE TABLE IF NOT EXISTS boot_chain (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL UNIQUE,
          pending_slot TEXT,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS rollback_policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL,
          hold_sec INTEGER NOT NULL DEFAULT 20
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_flash_orders_board_slot
          ON flash_orders(board_id, target_slot);
        """
    )
    _ensure_columns(conn, "flash_orders", _ORDER_COLUMNS)
    # 假绿灯面板遗留的 settings 键一律清掉：证据只从单据/槽/审计可核事实里读。
    for key in _LEGACY_FAKE_SURFACE_KEYS:
        conn.execute("DELETE FROM settings WHERE key=?", (key,))
