"""
BeePower Stok Takip Sistemi - Veritabanı Katmanı
Database layer for BeePower Stock Tracking System
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import sqlite3
import threading
from datetime import datetime
from typing import Optional


DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "beepower_stock.db")
DB_TIMEOUT_SECONDS = 30.0
BUSY_TIMEOUT_MS = 5000
SCHEMA_VERSION = 1
_WRITE_LOCK = threading.Lock()


class StockError(Exception):
    """Raised when an installed module is missing from stock or has 0 quantity."""

    def __init__(self, key: str, module_id: str):
        self.key = key
        self.module_id = module_id
        super().__init__(f"{key}: {module_id}")


def _decrement_inventory_stock(cursor: sqlite3.Cursor, module_id: str, now: str):
    row = cursor.execute(
        "SELECT id, quantity FROM inventory WHERE module_id = ?",
        (module_id,),
    ).fetchone()
    if row is None:
        raise StockError("stock_not_found", module_id)
    if row["quantity"] <= 0:
        raise StockError("stock_insufficient", module_id)
    cursor.execute(
        """UPDATE inventory
           SET quantity = quantity - 1, updated_at = ?
           WHERE id = ? AND quantity > 0""",
        (now, row["id"]),
    )
    if cursor.rowcount != 1:
        raise StockError("stock_insufficient", module_id)


def _normalize_optional_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=DB_TIMEOUT_SECONDS)
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _db_session(write: bool = False):
    """Manage connection/cursor lifecycle and serialize writes cleanly."""
    if write:
        with _WRITE_LOCK:
            conn = get_connection()
            cursor = conn.cursor()
            try:
                conn.execute("BEGIN IMMEDIATE")
                yield conn, cursor
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
            finally:
                cursor.close()
                conn.close()
    else:
        conn = get_connection()
        cursor = conn.cursor()
        try:
            yield conn, cursor
        finally:
            cursor.close()
            conn.close()


def _migrate_schema_if_needed(conn: sqlite3.Connection, cursor: sqlite3.Cursor):
    """Migrate existing tables to nullable module_id and drop location/cost columns."""
    inv_cols = {
        row["name"]: row
        for row in cursor.execute("PRAGMA table_info(inventory)").fetchall()
    }
    rec_cols = {
        row["name"]: row
        for row in cursor.execute("PRAGMA table_info(records)").fetchall()
    }

    needs_inv_migration = (
        "location" in inv_cols
        or (inv_cols.get("module_id") is not None and inv_cols["module_id"]["notnull"] == 1)
    )
    needs_rec_migration = "cost" in rec_cols

    if not needs_inv_migration and not needs_rec_migration:
        return

    # PRAGMA foreign_keys must be toggled outside an active transaction.
    if conn.in_transaction:
        conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN IMMEDIATE")

        if needs_inv_migration:
            cursor.execute("""
                CREATE TABLE inventory_new (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    module_id    TEXT    UNIQUE,
                    name         TEXT    NOT NULL,
                    category_id  INTEGER REFERENCES module_categories(id),
                    quantity     INTEGER NOT NULL DEFAULT 0,
                    status       TEXT    NOT NULL DEFAULT 'available'
                                         CHECK(status IN ('available','faulty','unusable')),
                    description  TEXT,
                    supplier     TEXT,
                    unit_cost    REAL,
                    created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                    updated_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
                )
            """)
            cursor.execute("""
                INSERT INTO inventory_new
                    (id, module_id, name, category_id, quantity, status,
                     description, supplier, unit_cost, created_at, updated_at)
                SELECT
                    id, NULLIF(TRIM(module_id), ''), name, category_id, quantity, status,
                    description, supplier, unit_cost, created_at, updated_at
                FROM inventory
            """)
            cursor.execute("DROP TABLE inventory")
            cursor.execute("ALTER TABLE inventory_new RENAME TO inventory")

        if needs_rec_migration:
            cursor.execute("""
                CREATE TABLE records_new (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    robot_id            INTEGER NOT NULL REFERENCES robots(id),
                    module_category     TEXT,
                    old_module_id       TEXT,
                    old_module_name     TEXT,
                    reason              TEXT    NOT NULL,
                    solution            TEXT    NOT NULL,
                    new_module_id       TEXT    REFERENCES inventory(module_id),
                    record_date         TEXT    NOT NULL,
                    technician          TEXT,
                    duration_minutes    INTEGER,
                    description         TEXT,
                    status              TEXT    NOT NULL DEFAULT 'completed'
                                                CHECK(status IN ('completed','pending','in_progress')),
                    created_at          TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
                )
            """)
            cursor.execute("""
                INSERT INTO records_new
                    (id, robot_id, module_category, old_module_id, old_module_name,
                     reason, solution, new_module_id, record_date, technician,
                     duration_minutes, description, status, created_at)
                SELECT
                    id, robot_id, module_category, old_module_id, old_module_name,
                    reason, solution, NULLIF(TRIM(new_module_id), ''), record_date, technician,
                    duration_minutes, description, status, created_at
                FROM records
            """)
            cursor.execute("DROP TABLE records")
            cursor.execute("ALTER TABLE records_new RENAME TO records")

        conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")

    fk_errors = cursor.execute("PRAGMA foreign_key_check").fetchall()
    if fk_errors:
        raise sqlite3.IntegrityError(f"Foreign key check failed after migration: {len(fk_errors)} error(s)")


def initialize_db():
    """Create all tables if they don't exist and apply one-time migration + WAL."""
    with _WRITE_LOCK:
        conn = get_connection()
        cursor = conn.cursor()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")

            current_version = cursor.execute("PRAGMA user_version").fetchone()[0]

            conn.execute("BEGIN IMMEDIATE")
            # ── Robots table ──────────────────────────────────────────────────
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS robots (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    name        TEXT    NOT NULL UNIQUE,
                    model       TEXT,
                    serial_no   TEXT,
                    description TEXT,
                    created_at  TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
                )
            """)

            # ── Module categories ─────────────────────────────────────────────
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS module_categories (
                    id   INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT    NOT NULL UNIQUE
                )
            """)

            # ── Inventory modules ─────────────────────────────────────────────
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS inventory (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    module_id    TEXT    UNIQUE,
                    name         TEXT    NOT NULL,
                    category_id  INTEGER REFERENCES module_categories(id),
                    quantity     INTEGER NOT NULL DEFAULT 0,
                    status       TEXT    NOT NULL DEFAULT 'available'
                                         CHECK(status IN ('available','faulty','unusable')),
                    description  TEXT,
                    supplier     TEXT,
                    unit_cost    REAL,
                    created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
                    updated_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
                )
            """)

            # ── Maintenance / change records ──────────────────────────────────
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS records (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    robot_id            INTEGER NOT NULL REFERENCES robots(id),
                    module_category     TEXT,
                    old_module_id       TEXT,
                    old_module_name     TEXT,
                    reason              TEXT    NOT NULL,
                    solution            TEXT    NOT NULL,
                    new_module_id       TEXT    REFERENCES inventory(module_id),
                    record_date         TEXT    NOT NULL,
                    technician          TEXT,
                    duration_minutes    INTEGER,
                    description         TEXT,
                    status              TEXT    NOT NULL DEFAULT 'completed'
                                                CHECK(status IN ('completed','pending','in_progress')),
                    created_at          TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
                )
            """)

            # ── Seed some default module categories ───────────────────────────
            default_categories = [
                "Tekerlek / Wheel",
                "Motor / Motor",
                "Sensör / Sensor",
                "Kontrol Kartı / Control Board",
                "Pil / Battery",
                "Kablo / Cable",
                "Yapı / Frame",
                "Diğer / Other",
            ]
            cursor.executemany(
                "INSERT OR IGNORE INTO module_categories(name) VALUES(?)",
                [(cat,) for cat in default_categories],
            )
            conn.commit()

            if current_version < SCHEMA_VERSION:
                _migrate_schema_if_needed(conn, cursor)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            cursor.close()
            conn.close()


# ═══════════════════════════════════════════════════════════════════════════════
#  ROBOTS
# ═══════════════════════════════════════════════════════════════════════════════

def get_all_robots() -> list[dict]:
    with _db_session() as (_, cursor):
        rows = cursor.execute("SELECT * FROM robots ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def add_robot(name: str, model: Optional[str] = None, serial_no: Optional[str] = None, description: Optional[str] = None) -> int:
    with _db_session(write=True) as (_, cursor):
        cursor.execute(
            "INSERT INTO robots(name, model, serial_no, description) VALUES(?,?,?,?)",
            (
                name.strip(),
                _normalize_optional_text(model),
                _normalize_optional_text(serial_no),
                _normalize_optional_text(description),
            ),
        )
        return cursor.lastrowid


def update_robot(robot_id: int, name: str, model: Optional[str], serial_no: Optional[str], description: Optional[str]):
    with _db_session(write=True) as (_, cursor):
        cursor.execute(
            "UPDATE robots SET name=?, model=?, serial_no=?, description=? WHERE id=?",
            (
                name.strip(),
                _normalize_optional_text(model),
                _normalize_optional_text(serial_no),
                _normalize_optional_text(description),
                robot_id,
            ),
        )


def delete_robot(robot_id: int):
    with _db_session(write=True) as (_, cursor):
        cursor.execute("DELETE FROM robots WHERE id=?", (robot_id,))


# ═══════════════════════════════════════════════════════════════════════════════
#  INVENTORY
# ═══════════════════════════════════════════════════════════════════════════════

def get_all_inventory(status: Optional[str] = None) -> list[dict]:
    with _db_session() as (_, cursor):
        if status:
            rows = cursor.execute(
                """SELECT i.*, mc.name as category_name
                   FROM inventory i
                   LEFT JOIN module_categories mc ON i.category_id = mc.id
                   WHERE i.status = ?
                   ORDER BY i.name""",
                (status,),
            ).fetchall()
        else:
            rows = cursor.execute(
                """SELECT i.*, mc.name as category_name
                   FROM inventory i
                   LEFT JOIN module_categories mc ON i.category_id = mc.id
                   ORDER BY i.name"""
            ).fetchall()
        return [dict(r) for r in rows]


def get_inventory_by_module_id(module_id: Optional[str]) -> Optional[dict]:
    normalized_id = _normalize_optional_text(module_id)
    if normalized_id is None:
        return None
    with _db_session() as (_, cursor):
        row = cursor.execute(
            "SELECT * FROM inventory WHERE module_id=?", (normalized_id,)
        ).fetchone()
        return dict(row) if row else None


def add_inventory(
    module_id: Optional[str],
    name: str,
    category_id: Optional[int],
    quantity: int,
    status: str,
    description: Optional[str] = None,
    supplier: Optional[str] = None,
    unit_cost: Optional[float] = None,
) -> int:
    normalized_id = _normalize_optional_text(module_id)
    normalized_desc = _normalize_optional_text(description)
    normalized_supplier = _normalize_optional_text(supplier)
    with _db_session(write=True) as (_, cursor):
        cursor.execute(
            """INSERT INTO inventory
               (module_id, name, category_id, quantity, status, description, supplier, unit_cost)
               VALUES(?,?,?,?,?,?,?,?)""",
            (normalized_id, name.strip(), category_id, quantity, status, normalized_desc, normalized_supplier, unit_cost),
        )
        return cursor.lastrowid


def update_inventory(
    inv_id: int,
    module_id: Optional[str],
    name: str,
    category_id: Optional[int],
    quantity: int,
    status: str,
    description: Optional[str] = None,
    supplier: Optional[str] = None,
    unit_cost: Optional[float] = None,
):
    normalized_id = _normalize_optional_text(module_id)
    normalized_desc = _normalize_optional_text(description)
    normalized_supplier = _normalize_optional_text(supplier)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _db_session(write=True) as (_, cursor):
        cursor.execute(
            """UPDATE inventory SET
               module_id=?, name=?, category_id=?, quantity=?, status=?,
               description=?, supplier=?, unit_cost=?, updated_at=?
               WHERE id=?""",
            (normalized_id, name.strip(), category_id, quantity, status, normalized_desc, normalized_supplier, unit_cost, now, inv_id),
        )


def update_inventory_status(identifier: int | str, new_status: str):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _db_session(write=True) as (_, cursor):
        if isinstance(identifier, int) and not isinstance(identifier, bool):
            cursor.execute(
                "UPDATE inventory SET status=?, updated_at=? WHERE id=?",
                (new_status, now, identifier),
            )
        else:
            normalized_id = _normalize_optional_text(identifier)
            if normalized_id is None:
                return
            cursor.execute(
                "UPDATE inventory SET status=?, updated_at=? WHERE module_id=?",
                (new_status, now, normalized_id),
            )


def delete_inventory(inv_id: int):
    with _db_session(write=True) as (_, cursor):
        cursor.execute("DELETE FROM inventory WHERE id=?", (inv_id,))


def search_inventory(query: str) -> list[dict]:
    like = f"%{query}%"
    with _db_session() as (_, cursor):
        rows = cursor.execute(
            """SELECT i.*, mc.name as category_name
               FROM inventory i
               LEFT JOIN module_categories mc ON i.category_id = mc.id
               WHERE i.module_id LIKE ? OR i.name LIKE ? OR i.description LIKE ?
               ORDER BY i.name""",
            (like, like, like),
        ).fetchall()
        return [dict(r) for r in rows]


# ═══════════════════════════════════════════════════════════════════════════════
#  RECORDS
# ═══════════════════════════════════════════════════════════════════════════════

def get_all_records(robot_id: Optional[int] = None) -> list[dict]:
    with _db_session() as (_, cursor):
        if robot_id:
            rows = cursor.execute(
                """SELECT r.*, rb.name as robot_name
                   FROM records r
                   JOIN robots rb ON r.robot_id = rb.id
                   WHERE r.robot_id = ?
                   ORDER BY r.record_date DESC""",
                (robot_id,),
            ).fetchall()
        else:
            rows = cursor.execute(
                """SELECT r.*, rb.name as robot_name
                   FROM records r
                   JOIN robots rb ON r.robot_id = rb.id
                   ORDER BY r.record_date DESC"""
            ).fetchall()
        return [dict(r) for r in rows]


def add_record(
    robot_id: int,
    module_category: Optional[str],
    old_module_id: Optional[str],
    old_module_name: Optional[str],
    reason: str,
    solution: str,
    new_module_id: Optional[str],
    record_date: str,
    technician: Optional[str] = None,
    duration_minutes: Optional[int] = None,
    description: Optional[str] = None,
    status: str = "completed",
) -> int:
    normalized_cat = _normalize_optional_text(module_category)
    normalized_old_id = _normalize_optional_text(old_module_id)
    normalized_old_name = _normalize_optional_text(old_module_name)
    normalized_new_id = _normalize_optional_text(new_module_id)
    normalized_tech = _normalize_optional_text(technician)
    normalized_desc = _normalize_optional_text(description)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _db_session(write=True) as (_, cursor):
        if normalized_new_id is not None:
            _decrement_inventory_stock(cursor, normalized_new_id, now)
        cursor.execute(
            """INSERT INTO records
               (robot_id, module_category, old_module_id, old_module_name, reason, solution,
                new_module_id, record_date, technician, duration_minutes, description, status)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                robot_id, normalized_cat, normalized_old_id, normalized_old_name, reason.strip(), solution.strip(),
                normalized_new_id, record_date, normalized_tech, duration_minutes, normalized_desc, status,
            ),
        )
        return cursor.lastrowid


def update_record(
    rec_id: int,
    robot_id: int,
    module_category: Optional[str],
    old_module_id: Optional[str],
    old_module_name: Optional[str],
    reason: str,
    solution: str,
    new_module_id: Optional[str],
    record_date: str,
    technician: Optional[str] = None,
    duration_minutes: Optional[int] = None,
    description: Optional[str] = None,
    status: str = "completed",
):
    normalized_cat = _normalize_optional_text(module_category)
    normalized_old_id = _normalize_optional_text(old_module_id)
    normalized_old_name = _normalize_optional_text(old_module_name)
    normalized_new_id = _normalize_optional_text(new_module_id)
    normalized_tech = _normalize_optional_text(technician)
    normalized_desc = _normalize_optional_text(description)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _db_session(write=True) as (_, cursor):
        existing = cursor.execute(
            "SELECT new_module_id FROM records WHERE id = ?", (rec_id,)
        ).fetchone()
        prev_new_id = existing["new_module_id"] if existing else None

        if normalized_new_id != prev_new_id:
            if prev_new_id is not None:
                cursor.execute(
                    "UPDATE inventory SET quantity = quantity + 1, updated_at = ? WHERE module_id = ?",
                    (now, prev_new_id),
                )
            if normalized_new_id is not None:
                _decrement_inventory_stock(cursor, normalized_new_id, now)

        cursor.execute(
            """UPDATE records SET
               robot_id=?, module_category=?, old_module_id=?, old_module_name=?,
               reason=?, solution=?, new_module_id=?, record_date=?, technician=?,
               duration_minutes=?, description=?, status=?
               WHERE id=?""",
            (
                robot_id, normalized_cat, normalized_old_id, normalized_old_name, reason.strip(), solution.strip(),
                normalized_new_id, record_date, normalized_tech, duration_minutes, normalized_desc, status,
                rec_id,
            ),
        )


def delete_record(rec_id: int):
    with _db_session(write=True) as (_, cursor):
        cursor.execute("DELETE FROM records WHERE id=?", (rec_id,))


def search_records(query: str) -> list[dict]:
    like = f"%{query}%"
    with _db_session() as (_, cursor):
        rows = cursor.execute(
            """SELECT r.*, rb.name as robot_name
               FROM records r
               JOIN robots rb ON r.robot_id = rb.id
               WHERE rb.name LIKE ? OR r.module_category LIKE ? OR r.old_module_id LIKE ?
                  OR r.reason LIKE ? OR r.description LIKE ? OR r.technician LIKE ?
               ORDER BY r.record_date DESC""",
            (like, like, like, like, like, like),
        ).fetchall()
        return [dict(r) for r in rows]


# ═══════════════════════════════════════════════════════════════════════════════
#  CATEGORIES
# ═══════════════════════════════════════════════════════════════════════════════

def get_all_categories() -> list[dict]:
    with _db_session() as (_, cursor):
        rows = cursor.execute("SELECT * FROM module_categories ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def add_category(name: str) -> int:
    with _db_session(write=True) as (_, cursor):
        cursor.execute("INSERT OR IGNORE INTO module_categories(name) VALUES(?)", (name,))
        return cursor.lastrowid


# ═══════════════════════════════════════════════════════════════════════════════
#  STATS / DASHBOARD
# ═══════════════════════════════════════════════════════════════════════════════

def get_problematic_modules_summary() -> dict:
    """Return faulty module counts grouped by category and item details,
    matching get_dashboard_stats()['faulty_count'] logic."""
    with _db_session() as (_, cursor):
        total_faulty = cursor.execute(
            "SELECT COUNT(*) FROM inventory WHERE status='faulty'"
        ).fetchone()[0]
        by_category = [
            dict(r) for r in cursor.execute(
                """SELECT i.category_id,
                          mc.name AS category_name,
                          COUNT(*) AS faulty_count
                   FROM inventory i
                   LEFT JOIN module_categories mc ON i.category_id = mc.id
                   WHERE i.status = 'faulty'
                   GROUP BY i.category_id, mc.name
                   ORDER BY faulty_count DESC, COALESCE(mc.name, '') ASC"""
            ).fetchall()
        ]
        items = [
            dict(r) for r in cursor.execute(
                """SELECT i.*, mc.name AS category_name
                   FROM inventory i
                   LEFT JOIN module_categories mc ON i.category_id = mc.id
                   WHERE i.status = 'faulty'
                   ORDER BY COALESCE(mc.name, ''), i.name"""
            ).fetchall()
        ]
        return {
            "total_faulty": total_faulty,
            "by_category": by_category,
            "items": items,
        }


def get_dashboard_stats() -> dict:
    with _db_session() as (_, cursor):
        stats = {}
        stats["total_robots"]    = cursor.execute("SELECT COUNT(*) FROM robots").fetchone()[0]
        stats["total_records"]   = cursor.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        stats["total_modules"]   = cursor.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
        stats["available_count"] = cursor.execute("SELECT COUNT(*) FROM inventory WHERE status='available'").fetchone()[0]
        stats["faulty_count"]    = cursor.execute("SELECT COUNT(*) FROM inventory WHERE status='faulty'").fetchone()[0]
        stats["unusable_count"]  = cursor.execute("SELECT COUNT(*) FROM inventory WHERE status='unusable'").fetchone()[0]
        stats["recent_records"]  = [
            dict(r) for r in cursor.execute(
                """SELECT r.*, rb.name as robot_name
                   FROM records r JOIN robots rb ON r.robot_id=rb.id
                   ORDER BY r.record_date DESC LIMIT 5"""
            ).fetchall()
        ]
        return stats
