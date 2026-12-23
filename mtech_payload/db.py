#!/usr/bin/env python3
"""SQLite relational store (MER/DER) and CRUD backend for MTech payloads.

Uses Python standard library sqlite3 (zero external dependencies).
"""

import hashlib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(APP_DIR)
DEFAULT_DB_PATH = os.path.join(REPO_DIR, "data", "mtech.db")

DDL_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS batches (
    complex_entity_no TEXT PRIMARY KEY,
    raw_complex_entity_no TEXT NOT NULL DEFAULT '',
    base_key TEXT NOT NULL DEFAULT '',
    estrutura TEXT NOT NULL DEFAULT '',
    lote TEXT NOT NULL DEFAULT '',
    nucleo TEXT NOT NULL DEFAULT '',
    is_spot_ext INTEGER NOT NULL DEFAULT 0,
    is_matrix INTEGER NOT NULL DEFAULT 0,
    in_batch_route INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT,
    last_seen_at TEXT
);

CREATE TABLE IF NOT EXISTS integration_events (
    id TEXT PRIMARY KEY,
    created_at TEXT,
    route TEXT NOT NULL,
    operation TEXT,
    executed INTEGER NOT NULL DEFAULT 0,
    identifier TEXT,
    irn TEXT,
    complex_entity_no TEXT,
    raw_document TEXT,
    source_file TEXT,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS forecast_accommodations (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    complex_entity_no TEXT NOT NULL,
    date_moved_in TEXT,
    time_moved_in TEXT,
    head_placed REAL,
    FOREIGN KEY (event_id) REFERENCES integration_events(id) ON DELETE SET NULL,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS accommodation_data (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    idempotency_key TEXT UNIQUE,
    complex_entity_no TEXT NOT NULL,
    trans_date TEXT,
    hatchery TEXT,
    breed_name TEXT,
    age REAL,
    head_placed INTEGER,
    mortality INTEGER,
    chick_weight REAL,
    vaccination TEXT,
    FOREIGN KEY (event_id) REFERENCES integration_events(id) ON DELETE SET NULL,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS food_deliveries (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    idempotency_key TEXT UNIQUE,
    complex_entity_no TEXT NOT NULL,
    delivery_date TEXT,
    feed_type_no TEXT,
    feed_type_name TEXT,
    delivered_weight REAL,
    vehicle_no TEXT,
    extra_irn TEXT,
    extra_creation_date TEXT,
    FOREIGN KEY (event_id) REFERENCES integration_events(id) ON DELETE SET NULL,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS vaccination_medications (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    complex_entity_no TEXT NOT NULL,
    product_type TEXT,
    product_sku TEXT,
    lot_no TEXT,
    quantity INTEGER,
    withdrawal_days TEXT,
    treatment_date_range TEXT,
    is_sentinel_1899 INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (event_id) REFERENCES integration_events(id) ON DELETE SET NULL,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS scheduled_slaughters (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    complex_entity_no TEXT NOT NULL,
    date_sold TEXT,
    start_date_catch TEXT,
    date_feeders_raised TEXT,
    gta_number TEXT,
    gta_series TEXT,
    head_count REAL,
    projected_average_weight REAL,
    table_name TEXT,
    FOREIGN KEY (event_id) REFERENCES integration_events(id) ON DELETE SET NULL,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS live_chicken_weights (
    row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    complex_entity_no TEXT NOT NULL,
    fiscal_note TEXT,
    drive_to_farm_vehicle_no TEXT,
    farm_head_count INTEGER,
    doa INTEGER,
    farm_gross_weight REAL,
    farm_net_weight REAL,
    farm_average_weight REAL,
    FOREIGN KEY (event_id) REFERENCES integration_events(id) ON DELETE SET NULL,
    FOREIGN KEY (complex_entity_no) REFERENCES batches(complex_entity_no) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_route ON integration_events(route);
CREATE INDEX IF NOT EXISTS idx_events_ce ON integration_events(complex_entity_no);
CREATE INDEX IF NOT EXISTS idx_forecast_ce ON forecast_accommodations(complex_entity_no);
CREATE INDEX IF NOT EXISTS idx_accomm_ce ON accommodation_data(complex_entity_no);
CREATE INDEX IF NOT EXISTS idx_food_ce ON food_deliveries(complex_entity_no);
CREATE INDEX IF NOT EXISTS idx_vacc_ce ON vaccination_medications(complex_entity_no);
CREATE INDEX IF NOT EXISTS idx_slaughter_ce ON scheduled_slaughters(complex_entity_no);
CREATE INDEX IF NOT EXISTS idx_weight_ce ON live_chicken_weights(complex_entity_no);
"""

TABLE_SPECS = {
    "batches": {
        "label": "Lotes (batches)",
        "route": "/batch",
        "pk": "complex_entity_no",
        "auto_pk": False,
        "columns": [
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "raw_complex_entity_no", "type": "text", "required": False, "editable": True},
            {"name": "base_key", "type": "text", "required": False, "editable": False},
            {"name": "estrutura", "type": "text", "required": False, "editable": False},
            {"name": "lote", "type": "text", "required": False, "editable": False},
            {"name": "nucleo", "type": "text", "required": False, "editable": False},
            {"name": "is_spot_ext", "type": "int", "required": False, "editable": True},
            {"name": "is_matrix", "type": "int", "required": False, "editable": True},
            {"name": "in_batch_route", "type": "int", "required": False, "editable": True},
            {"name": "first_seen_at", "type": "text", "required": False, "editable": True},
            {"name": "last_seen_at", "type": "text", "required": False, "editable": True},
        ],
    },
    "forecast_accommodations": {
        "label": "Previsão Alojamento (forecast_accommodations)",
        "route": "/forecastaccommodation",
        "pk": "row_id",
        "auto_pk": True,
        "columns": [
            {"name": "row_id", "type": "int", "required": False, "editable": False},
            {"name": "event_id", "type": "text", "required": False, "editable": False},
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "date_moved_in", "type": "text", "required": False, "editable": True},
            {"name": "time_moved_in", "type": "text", "required": False, "editable": True},
            {"name": "head_placed", "type": "real", "required": False, "editable": True},
        ],
    },
    "accommodation_data": {
        "label": "Alojamento Real (accommodation_data)",
        "route": "/accommodationdata",
        "pk": "row_id",
        "auto_pk": True,
        "columns": [
            {"name": "row_id", "type": "int", "required": False, "editable": False},
            {"name": "event_id", "type": "text", "required": False, "editable": False},
            {"name": "idempotency_key", "type": "text", "required": False, "editable": False},
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "trans_date", "type": "text", "required": False, "editable": True},
            {"name": "hatchery", "type": "text", "required": False, "editable": True},
            {"name": "breed_name", "type": "text", "required": False, "editable": True},
            {"name": "age", "type": "real", "required": False, "editable": True},
            {"name": "head_placed", "type": "int", "required": False, "editable": True},
            {"name": "mortality", "type": "int", "required": False, "editable": True},
            {"name": "chick_weight", "type": "real", "required": False, "editable": True},
            {"name": "vaccination", "type": "text", "required": False, "editable": True},
        ],
    },
    "food_deliveries": {
        "label": "Entregas de Ração (food_deliveries)",
        "route": "/fooddelivery",
        "pk": "row_id",
        "auto_pk": True,
        "columns": [
            {"name": "row_id", "type": "int", "required": False, "editable": False},
            {"name": "event_id", "type": "text", "required": False, "editable": False},
            {"name": "idempotency_key", "type": "text", "required": False, "editable": False},
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "delivery_date", "type": "text", "required": False, "editable": True},
            {"name": "feed_type_no", "type": "text", "required": False, "editable": True},
            {"name": "feed_type_name", "type": "text", "required": False, "editable": True},
            {"name": "delivered_weight", "type": "real", "required": False, "editable": True},
            {"name": "vehicle_no", "type": "text", "required": False, "editable": True},
            {"name": "extra_irn", "type": "text", "required": False, "editable": True},
            {"name": "extra_creation_date", "type": "text", "required": False, "editable": True},
        ],
    },
    "vaccination_medications": {
        "label": "Vacinação/Medicação (vaccination_medications)",
        "route": "/vaccinationmedication",
        "pk": "row_id",
        "auto_pk": True,
        "columns": [
            {"name": "row_id", "type": "int", "required": False, "editable": False},
            {"name": "event_id", "type": "text", "required": False, "editable": False},
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "product_type", "type": "text", "required": False, "editable": True},
            {"name": "product_sku", "type": "text", "required": False, "editable": True},
            {"name": "lot_no", "type": "text", "required": False, "editable": True},
            {"name": "quantity", "type": "int", "required": False, "editable": True},
            {"name": "withdrawal_days", "type": "text", "required": False, "editable": True},
            {"name": "treatment_date_range", "type": "text", "required": False, "editable": True},
            {"name": "is_sentinel_1899", "type": "int", "required": False, "editable": True},
        ],
    },
    "scheduled_slaughters": {
        "label": "Agendamento Abate (scheduled_slaughters)",
        "route": "/scheduledslaughter",
        "pk": "row_id",
        "auto_pk": True,
        "columns": [
            {"name": "row_id", "type": "int", "required": False, "editable": False},
            {"name": "event_id", "type": "text", "required": False, "editable": False},
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "date_sold", "type": "text", "required": False, "editable": True},
            {"name": "start_date_catch", "type": "text", "required": False, "editable": True},
            {"name": "date_feeders_raised", "type": "text", "required": False, "editable": True},
            {"name": "gta_number", "type": "text", "required": False, "editable": True},
            {"name": "gta_series", "type": "text", "required": False, "editable": True},
            {"name": "head_count", "type": "real", "required": False, "editable": True},
            {"name": "projected_average_weight", "type": "real", "required": False, "editable": True},
            {"name": "table_name", "type": "text", "required": False, "editable": True},
        ],
    },
    "live_chicken_weights": {
        "label": "Pesagem Frango Vivo (live_chicken_weights)",
        "route": "/livechickenweight",
        "pk": "row_id",
        "auto_pk": True,
        "columns": [
            {"name": "row_id", "type": "int", "required": False, "editable": False},
            {"name": "event_id", "type": "text", "required": False, "editable": False},
            {"name": "complex_entity_no", "type": "text", "required": True, "editable": True},
            {"name": "fiscal_note", "type": "text", "required": False, "editable": True},
            {"name": "drive_to_farm_vehicle_no", "type": "text", "required": False, "editable": True},
            {"name": "farm_head_count", "type": "int", "required": False, "editable": True},
            {"name": "doa", "type": "int", "required": False, "editable": True},
            {"name": "farm_gross_weight", "type": "real", "required": False, "editable": True},
            {"name": "farm_net_weight", "type": "real", "required": False, "editable": True},
            {"name": "farm_average_weight", "type": "real", "required": False, "editable": True},
        ],
    },
    "integration_events": {
        "label": "Eventos Brutos (integration_events)",
        "route": "*",
        "pk": "id",
        "auto_pk": False,
        "columns": [
            {"name": "id", "type": "text", "required": True, "editable": True},
            {"name": "created_at", "type": "text", "required": False, "editable": True},
            {"name": "route", "type": "text", "required": True, "editable": True},
            {"name": "operation", "type": "text", "required": False, "editable": True},
            {"name": "executed", "type": "int", "required": False, "editable": True},
            {"name": "identifier", "type": "text", "required": False, "editable": True},
            {"name": "irn", "type": "text", "required": False, "editable": True},
            {"name": "complex_entity_no", "type": "text", "required": False, "editable": True},
            {"name": "source_file", "type": "text", "required": False, "editable": False},
        ],
    },
}


def _clean_str(val):
    """TRIM text, collapse repeated spaces? No: preserve internal spacing only where needed; '' -> None."""
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def parse_complex_entity(raw_ce):
    """Parse business key 'estrutura-lote-nucleo' (e.g. '1002-61-N227').

    Short form '1002-61' produces the same base_key '1002-61' as '1002-61-N227'.
    Detects EXT (frango spot) and Matrix batches (prefix P<num> or R<num>).
    """
    ce = str(raw_ce or "").strip()
    parts = ce.split("-") if ce else []
    estrutura = parts[0] if len(parts) >= 1 else ""
    lote = parts[1] if len(parts) >= 2 else ""
    nucleo = "-".join(parts[2:]) if len(parts) >= 3 else ""
    base_key = f"{estrutura}-{lote}" if (estrutura and lote) else ce
    is_matrix = 1 if re.match(r"^[PR]\d+$", estrutura.upper()) else 0
    return {
        "complex_entity_no": ce,
        "base_key": base_key,
        "estrutura": estrutura,
        "lote": lote,
        "nucleo": nucleo,
        "is_spot_ext": 1 if "EXT" in ce.upper() else 0,
        "is_matrix": is_matrix,
    }


def _ensure_batch_columns(conn):
    existing = {row[1] for row in conn.execute("PRAGMA table_info(batches)").fetchall()}
    added = False
    for col in ("base_key", "estrutura", "lote", "nucleo"):
        if col not in existing:
            conn.execute(f"ALTER TABLE batches ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
            added = True
    if "is_matrix" not in existing:
        conn.execute("ALTER TABLE batches ADD COLUMN is_matrix INTEGER NOT NULL DEFAULT 0")
        added = True
    conn.execute("CREATE INDEX IF NOT EXISTS idx_batches_base_key ON batches(base_key)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_batches_nucleo ON batches(nucleo)")
    if added or conn.execute("SELECT COUNT(*) FROM batches WHERE base_key = ''").fetchone()[0] > 0:
        rows = conn.execute("SELECT complex_entity_no FROM batches").fetchall()
        updates = []
        for (ce,) in rows:
            p = parse_complex_entity(ce)
            updates.append((p["base_key"], p["estrutura"], p["lote"], p["nucleo"], p["is_spot_ext"], p["is_matrix"], ce))
        if updates:
            conn.executemany(
                """
                UPDATE batches
                SET base_key = ?, estrutura = ?, lote = ?, nucleo = ?,
                    is_spot_ext = MAX(is_spot_ext, ?),
                    is_matrix = MAX(is_matrix, ?)
                WHERE complex_entity_no = ?
                """,
                updates,
            )


def _normalize_text_columns(conn):
    """Apply TRIM() and convert empty/blank strings to NULL on all operational text columns.

    Raw payloads remain 100% intact inside integration_events.raw_document.
    """
    table_text_cols = {
        "forecast_accommodations": ("date_moved_in", "time_moved_in"),
        "accommodation_data": ("trans_date", "hatchery", "breed_name", "vaccination"),
        "food_deliveries": ("delivery_date", "feed_type_no", "feed_type_name", "vehicle_no", "extra_irn", "extra_creation_date"),
        "vaccination_medications": ("product_type", "product_sku", "lot_no", "withdrawal_days", "treatment_date_range"),
        "scheduled_slaughters": ("date_sold", "start_date_catch", "date_feeders_raised", "gta_number", "gta_series", "table_name"),
        "live_chicken_weights": ("fiscal_note", "drive_to_farm_vehicle_no"),
    }
    for tbl, cols in table_text_cols.items():
        set_sql = ", ".join(f"{c} = NULLIF(TRIM({c}), '')" for c in cols)
        where_sql = " OR ".join(
            f"({c} IS NOT NULL AND ({c} != TRIM({c}) OR {c} = ''))" for c in cols
        )
        conn.execute(f"UPDATE {tbl} SET {set_sql} WHERE {where_sql}")
    # Also mark any batch that received Matrix feed (RM*) as is_matrix = 1
    conn.execute(
        """
        UPDATE batches SET is_matrix = 1
        WHERE complex_entity_no IN (
            SELECT DISTINCT complex_entity_no FROM food_deliveries
            WHERE UPPER(TRIM(COALESCE(feed_type_no, ''))) LIKE 'RM%'
        )
        """
    )


def get_conn(db_path=DEFAULT_DB_PATH):
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def compute_food_idempotency_key(complex_entity_no, delivery_date, feed_type_no, delivered_weight, vehicle_no):
    """Deterministic natural idempotency key for /fooddelivery.

    Uses normalized base_key (estrutura-lote) + date (empty if NULL/1899) + feed_type_no +
    weight rounded to 3 decimals + vehicle_no.
    """
    bk = parse_complex_entity(complex_entity_no)["base_key"]
    dt = str(delivery_date or "").strip()[:10]
    if "1899" in dt:
        dt = ""
    ft = str(feed_type_no or "").strip().upper()
    wt = f"{round(float(delivered_weight or 0), 3):.3f}"
    veh = str(vehicle_no or "").strip().upper()
    raw = f"{bk}|{dt}|{ft}|{wt}|{veh}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def _normalize_sentinel_1899(conn):
    """Treat Delphi/SQL 1899 sentinel dates as SQL NULL in existing rows."""
    conn.execute(
        "UPDATE vaccination_medications SET is_sentinel_1899 = 1, treatment_date_range = NULL WHERE treatment_date_range LIKE '%1899%'"
    )
    conn.execute(
        "UPDATE food_deliveries SET delivery_date = NULL WHERE delivery_date LIKE '%1899%'"
    )


def _dedupe_and_enforce_food_idempotency(conn):
    """Add idempotency_key to food_deliveries, remove duplicates, and enforce UNIQUE index.

    Raw audit events in integration_events remain 100% preserved.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(food_deliveries)").fetchall()}
    if "idempotency_key" not in existing:
        conn.execute("ALTER TABLE food_deliveries ADD COLUMN idempotency_key TEXT")

    rows = conn.execute(
        """
        SELECT row_id, complex_entity_no, delivery_date, feed_type_no, delivered_weight, vehicle_no, idempotency_key
        FROM food_deliveries
        ORDER BY row_id ASC
        """
    ).fetchall()

    seen = {}
    to_delete = []
    to_update = []
    for r in rows:
        rid = r[0]
        ikey = compute_food_idempotency_key(r[1], r[2], r[3], r[4], r[5])
        if ikey in seen:
            to_delete.append((rid,))
        else:
            seen[ikey] = rid
            if r[6] != ikey:
                to_update.append((ikey, rid))

    if to_delete:
        conn.executemany("DELETE FROM food_deliveries WHERE row_id = ?", to_delete)
    if to_update:
        conn.executemany("UPDATE food_deliveries SET idempotency_key = ? WHERE row_id = ?", to_update)

    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_food_idempotency ON food_deliveries(idempotency_key)")
    return {"before": len(rows), "after": len(seen), "removed": len(to_delete)}


def compute_accommodation_idempotency_key(complex_entity_no, trans_date, hatchery, breed_name, age, head_placed, mortality, chick_weight):
    """Deterministic natural idempotency key for /accommodationdata."""
    bk = parse_complex_entity(complex_entity_no)["base_key"]
    dt = str(trans_date or "").strip()[:10]
    if "1899" in dt:
        dt = ""
    hat = str(hatchery or "").strip().upper()
    br = str(breed_name or "").strip().upper()
    ag = f"{round(float(age or 0), 2):.2f}"
    hp = str(int(head_placed or 0))
    mt = str(int(mortality or 0))
    cw = f"{round(float(chick_weight or 0), 4):.4f}"
    raw = f"{bk}|{dt}|{hat}|{br}|{ag}|{hp}|{mt}|{cw}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def _dedupe_and_enforce_accommodation_idempotency(conn):
    """Add idempotency_key to accommodation_data, remove duplicates, and enforce UNIQUE index.

    Raw audit events in integration_events remain 100% preserved.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(accommodation_data)").fetchall()}
    if "idempotency_key" not in existing:
        conn.execute("ALTER TABLE accommodation_data ADD COLUMN idempotency_key TEXT")

    rows = conn.execute(
        """
        SELECT row_id, complex_entity_no, trans_date, hatchery, breed_name, age,
               head_placed, mortality, chick_weight, idempotency_key
        FROM accommodation_data
        ORDER BY row_id ASC
        """
    ).fetchall()

    seen = {}
    to_delete = []
    to_update = []
    for r in rows:
        rid = r[0]
        ikey = compute_accommodation_idempotency_key(r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8])
        if ikey in seen:
            to_delete.append((rid,))
        else:
            seen[ikey] = rid
            if r[9] != ikey:
                to_update.append((ikey, rid))

    if to_delete:
        conn.executemany("DELETE FROM accommodation_data WHERE row_id = ?", to_delete)
    if to_update:
        conn.executemany("UPDATE accommodation_data SET idempotency_key = ? WHERE row_id = ?", to_update)

    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_accomm_idempotency ON accommodation_data(idempotency_key)")
    return {"before": len(rows), "after": len(seen), "removed": len(to_delete)}


def init_db(db_path=DEFAULT_DB_PATH):
    with get_conn(db_path) as conn:
        conn.executescript(DDL_SQL)
        _ensure_batch_columns(conn)
        _normalize_sentinel_1899(conn)
        _normalize_text_columns(conn)
        _dedupe_and_enforce_food_idempotency(conn)
        _dedupe_and_enforce_accommodation_idempotency(conn)
    return db_path


def _upsert_batch(conn, raw_ce, ts, from_batch_route):
    ce_raw = "" if raw_ce is None else str(raw_ce)
    parsed = parse_complex_entity(ce_raw)
    ce_clean = parsed["complex_entity_no"]
    if not ce_clean:
        return None
    is_ext = parsed["is_spot_ext"]
    is_matrix = parsed["is_matrix"]
    in_batch = 1 if from_batch_route else 0
    now_ts = ts or datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO batches (
            complex_entity_no, raw_complex_entity_no, base_key, estrutura, lote, nucleo,
            is_spot_ext, is_matrix, in_batch_route, first_seen_at, last_seen_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(complex_entity_no) DO UPDATE SET
            base_key = excluded.base_key,
            estrutura = excluded.estrutura,
            lote = excluded.lote,
            nucleo = CASE WHEN batches.nucleo = '' THEN excluded.nucleo ELSE batches.nucleo END,
            is_spot_ext = MAX(batches.is_spot_ext, excluded.is_spot_ext),
            is_matrix = MAX(batches.is_matrix, excluded.is_matrix),
            in_batch_route = MAX(batches.in_batch_route, excluded.in_batch_route),
            raw_complex_entity_no = CASE WHEN batches.in_batch_route = 0 AND excluded.in_batch_route = 1 THEN excluded.raw_complex_entity_no ELSE batches.raw_complex_entity_no END,
            first_seen_at = CASE WHEN excluded.first_seen_at IS NOT NULL AND (batches.first_seen_at IS NULL OR excluded.first_seen_at < batches.first_seen_at) THEN excluded.first_seen_at ELSE batches.first_seen_at END,
            last_seen_at = CASE WHEN excluded.last_seen_at IS NOT NULL AND (batches.last_seen_at IS NULL OR excluded.last_seen_at > batches.last_seen_at) THEN excluded.last_seen_at ELSE batches.last_seen_at END
        """,
        (
            ce_clean, ce_raw, parsed["base_key"], parsed["estrutura"], parsed["lote"], parsed["nucleo"],
            is_ext, is_matrix, in_batch, now_ts, now_ts,
        ),
    )
    return ce_clean


def import_json_to_db(json_path, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    with open(json_path, "r", encoding="utf-8-sig") as f:
        root_data = json.load(f)

    if isinstance(root_data, list):
        raw_list = root_data
    elif isinstance(root_data, dict):
        raw_list = root_data.get("integration_mtech")
        if not isinstance(raw_list, list):
            for v in root_data.values():
                if isinstance(v, list):
                    raw_list = v
                    break
    else:
        return {"ok": False, "err": "Estrutura JSON não reconhecida."}

    source_file = os.path.basename(json_path)
    inserted_events = 0
    skipped_events = 0

    with get_conn(db_path) as conn:
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            eid = str(item.get("id") or uuid.uuid4())
            created_at = item.get("created_at")
            route = str(item.get("route") or "")
            operation = item.get("operation")
            executed = 1 if item.get("executed") else 0
            identifier = item.get("identifier")
            irn = item.get("irn")
            raw_doc = item.get("document")
            if isinstance(raw_doc, dict):
                doc = raw_doc
                raw_doc_str = json.dumps(raw_doc, ensure_ascii=False)
            elif isinstance(raw_doc, str):
                raw_doc_str = raw_doc
                try:
                    doc = json.loads(raw_doc)
                except Exception:
                    doc = {}
            else:
                doc = {}
                raw_doc_str = ""

            ce_clean = None
            if isinstance(doc, dict) and "complexEntityNo" in doc:
                ce_clean = _upsert_batch(conn, doc.get("complexEntityNo"), created_at, route == "/batch")

            cur = conn.execute(
                """
                INSERT OR IGNORE INTO integration_events
                    (id, created_at, route, operation, executed, identifier, irn, complex_entity_no, raw_document, source_file)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, created_at, route, operation, executed, identifier, irn, ce_clean, raw_doc_str, source_file),
            )
            if cur.rowcount == 0:
                skipped_events += 1
                continue
            inserted_events += 1

            if not ce_clean or not isinstance(doc, dict):
                continue

            if route == "/forecastaccommodation":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO forecast_accommodations
                        (event_id, complex_entity_no, date_moved_in, time_moved_in, head_placed)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (eid, ce_clean, _clean_str(doc.get("dateMovedIn")), _clean_str(doc.get("timeMovedIn")), doc.get("headPlaced")),
                )
            elif route == "/accommodationdata":
                hat = _clean_str(doc.get("hatchery"))
                br = _clean_str(doc.get("breedName"))
                td = _clean_str(doc.get("transDate"))
                ikey = compute_accommodation_idempotency_key(
                    ce_clean, td, hat, br,
                    doc.get("age"), doc.get("headPlaced"), doc.get("mortality"), doc.get("chickWeight"),
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO accommodation_data
                        (event_id, idempotency_key, complex_entity_no, trans_date, hatchery, breed_name, age, head_placed, mortality, chick_weight, vaccination)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid, ikey, ce_clean, td, hat,
                        br, doc.get("age"), doc.get("headPlaced"),
                        doc.get("mortality"), doc.get("chickWeight"), _clean_str(doc.get("vaccination")),
                    ),
                )
            elif route == "/fooddelivery":
                dd_raw = _clean_str(doc.get("deliveryDate"))
                dd_val = None if (dd_raw is not None and "1899" in dd_raw) else dd_raw
                ft_no = _clean_str(doc.get("feedTypeNo"))
                ft_name = _clean_str(doc.get("feedTypeName"))
                veh = _clean_str(doc.get("vehicleNo"))
                if ft_no and ft_no.upper().startswith("RM"):
                    conn.execute("UPDATE batches SET is_matrix = 1 WHERE complex_entity_no = ?", (ce_clean,))
                ikey = compute_food_idempotency_key(
                    ce_clean, dd_val, ft_no, doc.get("deliveredWeight"), veh
                )
                conn.execute(
                    """
                    INSERT OR IGNORE INTO food_deliveries
                        (event_id, idempotency_key, complex_entity_no, delivery_date, feed_type_no, feed_type_name, delivered_weight, vehicle_no, extra_irn, extra_creation_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid, ikey, ce_clean, dd_val, ft_no,
                        ft_name, doc.get("deliveredWeight"), veh,
                        _clean_str(doc.get("irn")), _clean_str(doc.get("creationDate")),
                    ),
                )
            elif route == "/vaccinationmedication":
                tdr_raw = _clean_str(doc.get("treatmentDateRange")) or ""
                is_1899 = 1 if "1899" in tdr_raw else 0
                tdr_val = None if is_1899 else (tdr_raw or None)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO vaccination_medications
                        (event_id, complex_entity_no, product_type, product_sku, lot_no, quantity, withdrawal_days, treatment_date_range, is_sentinel_1899)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid, ce_clean, _clean_str(doc.get("productType")), _clean_str(doc.get("productSKU")),
                        _clean_str(doc.get("lotNo")), doc.get("quantity"), _clean_str(doc.get("withdrawalDays")),
                        tdr_val, is_1899,
                    ),
                )
            elif route == "/scheduledslaughter":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO scheduled_slaughters
                        (event_id, complex_entity_no, date_sold, start_date_catch, date_feeders_raised, gta_number, gta_series, head_count, projected_average_weight, table_name)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid, ce_clean, _clean_str(doc.get("dateSold")), _clean_str(doc.get("startDateCatch")),
                        _clean_str(doc.get("dateFeedersRaised")), _clean_str(doc.get("gtaNumber")), _clean_str(doc.get("gtaSeries")),
                        doc.get("headCount"), doc.get("projectedAverageWeight"), _clean_str(doc.get("tableName")),
                    ),
                )
            elif route == "/livechickenweight":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO live_chicken_weights
                        (event_id, complex_entity_no, fiscal_note, drive_to_farm_vehicle_no, farm_head_count, doa, farm_gross_weight, farm_net_weight, farm_average_weight)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        eid, ce_clean, _clean_str(doc.get("fiscalNote")), _clean_str(doc.get("driveToFarmVehicleNo")),
                        doc.get("farmHeadCount"), doc.get("doa"), doc.get("farmGrossWeight"),
                        doc.get("farmNetWeight"), doc.get("farmAverageWeight"),
                    ),
                )

    stats = get_mer_stats(db_path)
    return {
        "ok": True,
        "db_path": db_path,
        "source_file": source_file,
        "inserted_events": inserted_events,
        "skipped_events": skipped_events,
        "message": f"Importação concluída: {inserted_events} novo(s), {skipped_events} já existente(s).",
        "stats": stats,
    }


def _coerce_value(val, col_type):
    if val is None or val == "":
        return None
    if col_type == "int":
        return int(float(val))
    if col_type == "real":
        return float(val)
    return str(val)


def get_mer_stats(db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    tables_info = []
    with get_conn(db_path) as conn:
        for tname, spec in TABLE_SPECS.items():
            cnt = conn.execute(f"SELECT COUNT(*) FROM {tname}").fetchone()[0]
            info = {
                "name": tname,
                "label": spec["label"],
                "route": spec["route"],
                "pk": spec["pk"],
                "auto_pk": spec["auto_pk"],
                "columns": spec["columns"],
                "count": cnt,
            }
            if tname == "batches":
                info["in_batch_route"] = conn.execute("SELECT COUNT(*) FROM batches WHERE in_batch_route = 1").fetchone()[0]
                info["auto_created"] = conn.execute("SELECT COUNT(*) FROM batches WHERE in_batch_route = 0").fetchone()[0]
                info["ext_count"] = conn.execute("SELECT COUNT(*) FROM batches WHERE is_spot_ext = 1").fetchone()[0]
                info["ext_in_batch_route"] = conn.execute("SELECT COUNT(*) FROM batches WHERE in_batch_route = 1 AND is_spot_ext = 1").fetchone()[0]
            elif tname != "integration_events":
                uniq = conn.execute(f"SELECT COUNT(DISTINCT complex_entity_no) FROM {tname}").fetchone()[0]
                in_b = conn.execute(
                    f"SELECT COUNT(DISTINCT t.complex_entity_no) FROM {tname} t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE b.in_batch_route = 1"
                ).fetchone()[0]
                info["unique_batches"] = uniq
                info["in_batch_overlap"] = in_b
                info["overlap_pct"] = round(in_b * 100.0 / uniq, 1) if uniq else 0.0
            tables_info.append(info)

    db_size = os.path.getsize(db_path) if os.path.isfile(db_path) else 0
    return {
        "ok": True,
        "db_path": db_path,
        "db_size_bytes": db_size,
        "tables": tables_info,
        "ddl_sql": DDL_SQL.strip(),
    }


def list_rows(table, q="", page=1, per_page=25, exclude_batch_ext=True, exclude_matrix=False, db_path=DEFAULT_DB_PATH):
    if table not in TABLE_SPECS:
        return {"ok": False, "err": f"Tabela desconhecida: {table}"}
    init_db(db_path)
    spec = TABLE_SPECS[table]
    col_names = [c["name"] for c in spec["columns"]]
    pk = spec["pk"]

    where_clauses = []
    params = []

    if table == "batches" and exclude_batch_ext:
        where_clauses.append("NOT (in_batch_route = 1 AND is_spot_ext = 1)")
    if table == "batches" and exclude_matrix:
        where_clauses.append("is_matrix = 0")

    q = (q or "").strip()
    if q:
        like_val = f"%{q}%"
        or_parts = [f"CAST({c} AS TEXT) LIKE ?" for c in col_names if c != "raw_document"]
        where_clauses.append("(" + " OR ".join(or_parts) + ")")
        params.extend([like_val] * len(or_parts))

    where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    order_sql = f"ORDER BY {pk} DESC" if spec["auto_pk"] else f"ORDER BY {pk} ASC"

    page = max(1, int(page))
    per_page = min(200, max(10, int(per_page)))
    offset = (page - 1) * per_page

    with get_conn(db_path) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM {table}{where_sql}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT {', '.join(col_names)} FROM {table}{where_sql} {order_sql} LIMIT ? OFFSET ?",
            params + [per_page, offset],
        ).fetchall()

    pages = max(1, (total + per_page - 1) // per_page)
    return {
        "ok": True,
        "table": table,
        "spec": spec,
        "rows": [dict(r) for r in rows],
        "pagination": {
            "page": min(page, pages),
            "pages": pages,
            "per_page": per_page,
            "total": total,
            "start": offset + 1 if total else 0,
            "end": min(offset + len(rows), total),
        },
    }


def get_row(table, pk_value, db_path=DEFAULT_DB_PATH):
    if table not in TABLE_SPECS:
        return {"ok": False, "err": f"Tabela desconhecida: {table}"}
    init_db(db_path)
    spec = TABLE_SPECS[table]
    pk = spec["pk"]
    with get_conn(db_path) as conn:
        row = conn.execute(f"SELECT * FROM {table} WHERE {pk} = ?", (pk_value,)).fetchone()
    if not row:
        return {"ok": False, "err": "Registro não encontrado."}
    return {"ok": True, "table": table, "row": dict(row)}


def create_row(table, data, db_path=DEFAULT_DB_PATH):
    if table not in TABLE_SPECS:
        return {"ok": False, "err": f"Tabela desconhecida: {table}"}
    init_db(db_path)
    spec = TABLE_SPECS[table]
    insert_cols = []
    insert_vals = []
    for col in spec["columns"]:
        if not col["editable"]:
            continue
        cname = col["name"]
        raw_val = data.get(cname)
        if col["required"] and (raw_val is None or str(raw_val).strip() == ""):
            return {"ok": False, "err": f"Campo obrigatório ausente: {cname}"}
        if cname in data:
            try:
                val = _coerce_value(raw_val, col["type"])
            except Exception as exc:
                return {"ok": False, "err": f"Valor inválido para {cname}: {exc}"}
            if cname == "complex_entity_no" and isinstance(val, str):
                val = val.strip()
            insert_cols.append(cname)
            insert_vals.append(val)

    if not insert_cols:
        return {"ok": False, "err": "Nenhum campo válido enviado."}

    try:
        with get_conn(db_path) as conn:
            # Ensure referenced batch exists for child tables
            if table not in ("batches", "integration_events") and "complex_entity_no" in insert_cols:
                ce = insert_vals[insert_cols.index("complex_entity_no")]
                if ce:
                    _upsert_batch(conn, ce, None, False)
            if table == "accommodation_data" and "idempotency_key" not in insert_cols:
                dmap = dict(zip(insert_cols, insert_vals))
                ikey = compute_accommodation_idempotency_key(
                    dmap.get("complex_entity_no"), dmap.get("trans_date"), dmap.get("hatchery"),
                    dmap.get("breed_name"), dmap.get("age"), dmap.get("head_placed"),
                    dmap.get("mortality"), dmap.get("chick_weight"),
                )
                insert_cols.append("idempotency_key")
                insert_vals.append(ikey)
            if table == "food_deliveries" and "idempotency_key" not in insert_cols:
                dmap = dict(zip(insert_cols, insert_vals))
                ikey = compute_food_idempotency_key(
                    dmap.get("complex_entity_no"), dmap.get("delivery_date"),
                    dmap.get("feed_type_no"), dmap.get("delivered_weight"), dmap.get("vehicle_no"),
                )
                insert_cols.append("idempotency_key")
                insert_vals.append(ikey)
            if table == "batches" and "raw_complex_entity_no" not in insert_cols:
                ce = insert_vals[insert_cols.index("complex_entity_no")]
                p = parse_complex_entity(ce)
                insert_cols.extend(["raw_complex_entity_no", "base_key", "estrutura", "lote", "nucleo"])
                insert_vals.extend([ce, p["base_key"], p["estrutura"], p["lote"], p["nucleo"]])
            placeholders = ", ".join(["?"] * len(insert_cols))
            cur = conn.execute(
                f"INSERT INTO {table} ({', '.join(insert_cols)}) VALUES ({placeholders})",
                insert_vals,
            )
            pk_val = cur.lastrowid if spec["auto_pk"] else data.get(spec["pk"])
            if table == "batches" and pk_val:
                pk_val = str(pk_val).strip()
            row = conn.execute(f"SELECT * FROM {table} WHERE {spec['pk']} = ?", (pk_val,)).fetchone()
        return {"ok": True, "table": table, "pk": pk_val, "row": dict(row) if row else {}, "message": "Registro criado com sucesso."}
    except sqlite3.IntegrityError as exc:
        return {"ok": False, "err": f"Violação de integridade: {exc}"}


def update_row(table, pk_value, data, db_path=DEFAULT_DB_PATH):
    if table not in TABLE_SPECS:
        return {"ok": False, "err": f"Tabela desconhecida: {table}"}
    init_db(db_path)
    spec = TABLE_SPECS[table]
    pk = spec["pk"]
    set_parts = []
    set_vals = []
    for col in spec["columns"]:
        cname = col["name"]
        if not col["editable"] or cname == pk:
            continue
        if cname not in data:
            continue
        try:
            val = _coerce_value(data.get(cname), col["type"])
        except Exception as exc:
            return {"ok": False, "err": f"Valor inválido para {cname}: {exc}"}
        if cname == "complex_entity_no" and isinstance(val, str):
            val = val.strip()
        set_parts.append(f"{cname} = ?")
        set_vals.append(val)

    if not set_parts:
        return {"ok": False, "err": "Nenhum campo editável enviado."}

    try:
        with get_conn(db_path) as conn:
            if table not in ("batches", "integration_events") and "complex_entity_no" in data:
                ce = (str(data.get("complex_entity_no") or "")).strip()
                if ce:
                    _upsert_batch(conn, ce, None, False)
            cur = conn.execute(
                f"UPDATE {table} SET {', '.join(set_parts)} WHERE {pk} = ?",
                set_vals + [pk_value],
            )
            if cur.rowcount == 0:
                return {"ok": False, "err": "Registro não encontrado para atualização."}
            row = conn.execute(f"SELECT * FROM {table} WHERE {pk} = ?", (pk_value,)).fetchone()
        return {"ok": True, "table": table, "pk": pk_value, "row": dict(row) if row else {}, "message": "Registro atualizado com sucesso."}
    except sqlite3.IntegrityError as exc:
        return {"ok": False, "err": f"Violação de integridade: {exc}"}


def delete_row(table, pk_value, db_path=DEFAULT_DB_PATH):
    if table not in TABLE_SPECS:
        return {"ok": False, "err": f"Tabela desconhecida: {table}"}
    init_db(db_path)
    spec = TABLE_SPECS[table]
    pk = spec["pk"]
    with get_conn(db_path) as conn:
        cur = conn.execute(f"DELETE FROM {table} WHERE {pk} = ?", (pk_value,))
    if cur.rowcount == 0:
        return {"ok": False, "err": "Registro não encontrado para exclusão."}
    return {"ok": True, "table": table, "pk": pk_value, "message": "Registro excluído com sucesso."}


def _count_by_base_key(conn, table):
    rows = conn.execute(
        f"""
        SELECT b.base_key, COUNT(*) AS cnt
        FROM {table} t
        JOIN batches b ON b.complex_entity_no = t.complex_entity_no
        GROUP BY b.base_key
        """
    ).fetchall()
    return {r[0]: r[1] for r in rows}


def format_time_hhmm(raw_time):
    """Convert SQL Server TIME(7) like '14:00:00.0000000' -> '14:00'."""
    s = str(raw_time or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{2}):(\d{2})", s)
    return f"{m.group(1)}:{m.group(2)}" if m else s


def format_treatment_period(raw_range):
    """Convert 'Dec  9 2026 12:00AM/Dec 13 2026 12:00AM' -> '09/12/2026 a 13/12/2026'; 1899 -> '' (NULL)."""
    s = str(raw_range or "").strip()
    if not s or "1899" in s:
        return ""
    parts = [p.strip() for p in s.split("/") if p.strip()]
    out = []
    for p in parts:
        norm = re.sub(r"\s+", " ", p)
        try:
            dt = datetime.strptime(norm, "%b %d %Y %I:%M%p")
            out.append(dt.strftime("%d/%m/%Y"))
        except ValueError:
            out.append(norm)
    return " a ".join(out) if out else s


def _health_tier(score):
    if score >= 80:
        return "SAUDÁVEL", "#059669"
    if score >= 55:
        return "ATENÇÃO", "#B8860B"
    return "CRÍTICO", "#DC2626"


def _lifecycle_label(c_f, c_a, c_r, c_s, c_w):
    if c_w > 0:
        return "Pesagem / Encerramento"
    if c_s > 0:
        return "Abate Agendado"
    if c_r > 0 and c_a > 0:
        return "Alojado / Em Engorda"
    if c_a > 0:
        return "Alojamento Real"
    if c_r > 0:
        return "Entrega de Ração"
    if c_f > 0:
        return "Previsão de Alojamento"
    return "Cadastro /batch"


def _compute_batch_health_summary(in_batch_route, c_f, c_a, c_r, c_v, c_s, c_w, has_padding=False, issues=None):
    issues = issues or []
    routes_present = sum(1 for x in (c_f, c_a, c_r, c_v, c_s, c_w) if x > 0)

    # Completeness (0..50)
    cad_pts = 15 if in_batch_route else 0
    prev_pts = 10 if c_f > 0 else 0
    op_pts = min(25, round(routes_present * 6.25))
    completeness = cad_pts + prev_pts + op_pts

    # Integrity (50 base minus concrete penalties)
    # Note: CHAR_PAD is auto-normalized via TRIM() on ingestion and documented for devs,
    # so it does NOT penalize the batch health score.
    penalty = 0
    for code, _msg, pen in issues:
        penalty += pen
    integrity = max(0, 50 - penalty)
    score = max(0, min(100, completeness + integrity))
    label, color = _health_tier(score)
    return {
        "score": score,
        "label": label,
        "color": color,
        "completeness": completeness,
        "integrity": integrity,
        "penalty": penalty,
        "lifecycle": _lifecycle_label(c_f, c_a, c_r, c_s, c_w),
    }


def list_canonical_batches(
    q="",
    nucleo="",
    min_routes=1,
    exclude_batch_ext=True,
    exclude_matrix=True,
    sort_by="health",
    min_health=0,
    page=1,
    per_page=25,
    db_path=DEFAULT_DB_PATH,
):
    """Aggregate batches by composite business key 'estrutura-lote'."""
    init_db(db_path)
    with get_conn(db_path) as conn:
        batch_rows = conn.execute(
            """
            SELECT complex_entity_no, raw_complex_entity_no, base_key, estrutura, lote, nucleo,
                   is_spot_ext, is_matrix, in_batch_route, first_seen_at, last_seen_at
            FROM batches
            ORDER BY base_key ASC, length(complex_entity_no) DESC
            """
        ).fetchall()

        cnt_forecast = _count_by_base_key(conn, "forecast_accommodations")
        cnt_accomm = _count_by_base_key(conn, "accommodation_data")
        cnt_food = _count_by_base_key(conn, "food_deliveries")
        cnt_vacc = _count_by_base_key(conn, "vaccination_medications")
        cnt_slaughter = _count_by_base_key(conn, "scheduled_slaughters")
        cnt_weight = _count_by_base_key(conn, "live_chicken_weights")

        # Fast per-base_key quality issue sets for accurate health scoring
        def _flag_set(sql):
            return {r[0] for r in conn.execute(sql).fetchall()}

        f_vacc_1899 = _flag_set("SELECT DISTINCT b.base_key FROM vaccination_medications t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE t.is_sentinel_1899 = 1")
        f_vacc_lot = _flag_set("SELECT DISTINCT b.base_key FROM vaccination_medications t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE TRIM(COALESCE(t.lot_no,'')) = ''")
        f_gross_zero = _flag_set("SELECT DISTINCT b.base_key FROM live_chicken_weights t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE COALESCE(t.farm_gross_weight,0) = 0")
        f_blank_nf = _flag_set("SELECT DISTINCT b.base_key FROM live_chicken_weights t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE TRIM(COALESCE(t.fiscal_note,'')) = ''")
        f_blank_gta = _flag_set("SELECT DISTINCT b.base_key FROM scheduled_slaughters t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE TRIM(COALESCE(t.gta_number,'')) = ''")
        f_chick_zero = _flag_set("SELECT DISTINCT b.base_key FROM accommodation_data t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE COALESCE(t.chick_weight,0) <= 0")
        f_food_veh = _flag_set("SELECT DISTINCT b.base_key FROM food_deliveries t JOIN batches b ON b.complex_entity_no = t.complex_entity_no WHERE TRIM(COALESCE(t.vehicle_no,'')) = ''")

    grouped = {}
    all_nucleos = set()
    for r in batch_rows:
        bk = r["base_key"] or r["complex_entity_no"]
        nuc = r["nucleo"] or ""
        if nuc:
            all_nucleos.add(nuc)
        g = grouped.get(bk)
        if not g:
            g = {
                "base_key": bk,
                "estrutura": r["estrutura"] or "",
                "lote": r["lote"] or "",
                "nucleo": nuc,
                "display_key": f"{bk}-{nuc}" if nuc else bk,
                "variants": [],
                "has_padding": False,
                "is_spot_ext": False,
                "is_matrix": False,
                "in_batch_route": False,
                "first_seen_at": r["first_seen_at"],
                "last_seen_at": r["last_seen_at"],
            }
            grouped[bk] = g
        g["variants"].append(r["complex_entity_no"])
        raw_ce = r["raw_complex_entity_no"] or ""
        if raw_ce != raw_ce.strip():
            g["has_padding"] = True
        if not g["nucleo"] and nuc:
            g["nucleo"] = nuc
            g["display_key"] = f"{bk}-{nuc}"
        if r["is_spot_ext"]:
            g["is_spot_ext"] = True
        if r["is_matrix"]:
            g["is_matrix"] = True
        if r["in_batch_route"]:
            g["in_batch_route"] = True
        if r["first_seen_at"] and (not g["first_seen_at"] or r["first_seen_at"] < g["first_seen_at"]):
            g["first_seen_at"] = r["first_seen_at"]
        if r["last_seen_at"] and (not g["last_seen_at"] or r["last_seen_at"] > g["last_seen_at"]):
            g["last_seen_at"] = r["last_seen_at"]

    items = []
    q_low = (q or "").strip().lower()
    nuc_flt = (nucleo or "").strip().upper()
    min_routes = max(0, int(min_routes or 0))
    min_health = max(0, int(min_health or 0))
    excluded_ext = 0
    excluded_matrix = 0

    for bk, g in grouped.items():
        if exclude_batch_ext and g["in_batch_route"] and g["is_spot_ext"]:
            excluded_ext += 1
            continue
        if exclude_matrix and g["is_matrix"]:
            excluded_matrix += 1
            continue
        c_f = cnt_forecast.get(bk, 0)
        c_a = cnt_accomm.get(bk, 0)
        c_r = cnt_food.get(bk, 0)
        c_v = cnt_vacc.get(bk, 0)
        c_s = cnt_slaughter.get(bk, 0)
        c_w = cnt_weight.get(bk, 0)
        routes_present = sum(1 for x in (c_f, c_a, c_r, c_v, c_s, c_w) if x > 0)
        if routes_present < min_routes:
            continue
        if nuc_flt and nuc_flt != "ALL" and (g["nucleo"] or "").upper() != nuc_flt:
            continue

        issues = []
        if bk in f_vacc_1899:
            issues.append(("VAC_1899", "Data sentinela 1899 em vacinação", 15))
        if bk in f_vacc_lot:
            issues.append(("VAC_LOT", "lotNo em branco em vacinação", 5))
        if bk in f_gross_zero:
            issues.append(("GROSS_0", "farmGrossWeight zerado", 10))
        if bk in f_blank_nf:
            issues.append(("NF_VAZIA", "fiscalNote vazia em pesagem", 8))
        if bk in f_blank_gta:
            issues.append(("GTA_VAZIA", "gtaNumber vazia em abate", 8))
        if bk in f_chick_zero:
            issues.append(("CHICK_0", "chickWeight <= 0 em alojamento", 8))
        if bk in f_food_veh:
            issues.append(("VEH_VAZIO", "vehicleNo vazio em ração", 5))

        health = _compute_batch_health_summary(
            g["in_batch_route"], c_f, c_a, c_r, c_v, c_s, c_w,
            has_padding=g["has_padding"], issues=issues,
        )
        if health["score"] < min_health:
            continue

        if q_low:
            hay = " ".join([
                g["display_key"], g["base_key"], g["estrutura"],
                g["lote"], g["nucleo"], health["lifecycle"], " ".join(g["variants"]),
            ]).lower()
            if q_low not in hay:
                continue

        g["counts"] = {
            "forecast": c_f,
            "accommodation": c_a,
            "food": c_r,
            "vaccination": c_v,
            "slaughter": c_s,
            "weight": c_w,
        }
        g["routes_present"] = routes_present
        g["total_ops"] = c_f + c_a + c_r + c_v + c_s + c_w
        g["health"] = health
        g["issues_count"] = len(issues)
        items.append(g)

    if sort_by == "routes":
        items.sort(key=lambda x: (-x["routes_present"], -x["health"]["score"], -x["total_ops"], x["display_key"]))
    else:
        items.sort(key=lambda x: (-x["health"]["score"], -x["routes_present"], -x["total_ops"], x["display_key"]))

    total = len(items)
    page = max(1, int(page))
    per_page = min(100, max(10, int(per_page)))
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    start = (page - 1) * per_page
    end = start + per_page

    return {
        "ok": True,
        "total_canonical": len(grouped),
        "excluded_ext": excluded_ext,
        "excluded_matrix": excluded_matrix,
        "nucleos": sorted(all_nucleos),
        "items": items[start:end],
        "pagination": {
            "page": page,
            "pages": pages,
            "per_page": per_page,
            "total": total,
            "start": start + 1 if total else 0,
            "end": min(end, total),
        },
    }


def get_batch_dossier(key, db_path=DEFAULT_DB_PATH):
    """Return full 360-degree dossier for a composite batch key (short or full)."""
    init_db(db_path)
    parsed = parse_complex_entity(key)
    bk = parsed["base_key"]
    if not bk:
        return {"ok": False, "err": "Chave de lote inválida."}

    with get_conn(db_path) as conn:
        b_rows = conn.execute(
            """
            SELECT complex_entity_no, raw_complex_entity_no, base_key, estrutura, lote, nucleo,
                   is_spot_ext, is_matrix, in_batch_route, first_seen_at, last_seen_at
            FROM batches
            WHERE base_key = ? OR complex_entity_no = ?
            ORDER BY length(complex_entity_no) DESC
            """,
            (bk, str(key).strip()),
        ).fetchall()

        if not b_rows:
            return {"ok": False, "err": f"Lote '{key}' não encontrado no SQLite."}

        variants = [r["complex_entity_no"] for r in b_rows]
        ph = ", ".join(["?"] * len(variants))

        def fetch_tbl(table, order_col):
            return [
                dict(row)
                for row in conn.execute(
                    f"SELECT * FROM {table} WHERE complex_entity_no IN ({ph}) ORDER BY {order_col}",
                    variants,
                ).fetchall()
            ]

        forecast = fetch_tbl("forecast_accommodations", "date_moved_in ASC, row_id ASC")
        accommodation = fetch_tbl("accommodation_data", "trans_date ASC, row_id ASC")
        food = fetch_tbl("food_deliveries", "delivery_date ASC, row_id ASC")
        vaccination = fetch_tbl("vaccination_medications", "row_id ASC")
        slaughter = fetch_tbl("scheduled_slaughters", "date_sold ASC, row_id ASC")
        weight = fetch_tbl("live_chicken_weights", "row_id ASC")
        events = [
            dict(row)
            for row in conn.execute(
                f"SELECT id, created_at, route, operation, executed, identifier, irn, complex_entity_no, source_file FROM integration_events WHERE complex_entity_no IN ({ph}) ORDER BY created_at DESC",
                variants,
            ).fetchall()
        ]

    nucleo = next((r["nucleo"] for r in b_rows if r["nucleo"]), "")
    estrutura = next((r["estrutura"] for r in b_rows if r["estrutura"]), parsed["estrutura"])
    lote = next((r["lote"] for r in b_rows if r["lote"]), parsed["lote"])
    display_key = f"{bk}-{nucleo}" if nucleo else bk

    total_food_kg = round(sum(float(x.get("delivered_weight") or 0) for x in food), 2)
    total_slaughter_heads = int(sum(float(x.get("head_count") or 0) for x in slaughter))
    total_weight_heads = int(sum(int(x.get("farm_head_count") or 0) for x in weight))
    total_net_weight = round(sum(float(x.get("farm_net_weight") or 0) for x in weight), 2)
    total_doa = int(sum(int(x.get("doa") or 0) for x in weight))
    avg_weight = round(total_net_weight / total_weight_heads, 3) if total_weight_heads > 0 else 0.0
    forecast_heads = int(sum(float(x.get("head_placed") or 0) for x in forecast))
    accomm_heads = int(sum(int(x.get("head_placed") or 0) for x in accommodation))
    accomm_mort = int(sum(int(x.get("mortality") or 0) for x in accommodation))
    vacc_1899 = sum(1 for x in vaccination if x.get("is_sentinel_1899"))

    # Apply display-friendly formatting without losing raw values
    for row in forecast:
        row["time_moved_in_fmt"] = format_time_hhmm(row.get("time_moved_in"))
    for row in accommodation:
        cw = row.get("chick_weight")
        if cw is not None:
            cw_f = float(cw)
            row["chick_weight_g_fmt"] = f"{cw_f * 1000:.1f} g ({cw_f:.3f} kg)".replace(".", ",")
        else:
            row["chick_weight_g_fmt"] = ""
    for row in vaccination:
        row["treatment_date_range_fmt"] = format_treatment_period(row.get("treatment_date_range"))
    for row in slaughter:
        pw = row.get("projected_average_weight")
        row["projected_average_weight_fmt"] = f"{float(pw):.3f}" if pw is not None else ""
    for row in weight:
        aw = row.get("farm_average_weight")
        row["farm_average_weight_fmt"] = f"{float(aw):.3f}" if aw is not None else ""

    has_padding = any((r["raw_complex_entity_no"] or "") != (r["raw_complex_entity_no"] or "").strip() for r in b_rows)
    in_batch_route = any(bool(r["in_batch_route"]) for r in b_rows)
    issues = []
    if any(x.get("is_sentinel_1899") for x in vaccination):
        issues.append(("VAC_1899", "Data sentinela 1899 em /vaccinationmedication", 15))
    if any(not str(x.get("lot_no") or "").strip() for x in vaccination):
        issues.append(("VAC_LOT", "lotNo em branco em /vaccinationmedication", 5))
    if any(float(x.get("farm_gross_weight") or 0) == 0.0 for x in weight):
        issues.append(("GROSS_0", "farmGrossWeight zerado em /livechickenweight", 10))
    if any(not str(x.get("fiscal_note") or "").strip() for x in weight):
        issues.append(("NF_VAZIA", "fiscalNote vazia em /livechickenweight", 8))
    if any(not str(x.get("gta_number") or "").strip() for x in slaughter):
        issues.append(("GTA_VAZIA", "gtaNumber vazia em /scheduledslaughter", 8))
    if any(float(x.get("chick_weight") or 0) <= 0 for x in accommodation):
        issues.append(("CHICK_0", "chickWeight <= 0 em /accommodationdata", 8))
    if any(not str(x.get("vehicle_no") or "").strip() for x in food):
        issues.append(("VEH_VAZIO", "vehicleNo vazio em /fooddelivery", 5))

    health = _compute_batch_health_summary(
        in_batch_route, len(forecast), len(accommodation), len(food),
        len(vaccination), len(slaughter), len(weight),
        has_padding=has_padding, issues=issues,
    )
    health["issues"] = [{"code": c, "message": m, "penalty": p} for c, m, p in issues]
    if has_padding:
        health["issues"].append({
            "code": "CHAR_PAD",
            "message": "Espaços à direita (padding CHAR) em complexEntityNo — normalizado com TRIM() (sem penalidade)",
            "penalty": 0,
        })

    return {
        "ok": True,
        "batch": {
            "base_key": bk,
            "display_key": display_key,
            "estrutura": estrutura,
            "lote": lote,
            "nucleo": nucleo,
            "variants": variants,
            "is_spot_ext": any(bool(r["is_spot_ext"]) for r in b_rows),
            "is_matrix": any(bool(r["is_matrix"]) for r in b_rows),
            "in_batch_route": in_batch_route,
            "first_seen_at": min((r["first_seen_at"] for r in b_rows if r["first_seen_at"]), default=""),
            "last_seen_at": max((r["last_seen_at"] for r in b_rows if r["last_seen_at"]), default=""),
        },
        "health": health,
        "field_fill": _compute_batch_field_fill(forecast, accommodation, food, vaccination, slaughter, weight),
        "kpis": {
            "forecast_count": len(forecast),
            "forecast_heads": forecast_heads,
            "accommodation_count": len(accommodation),
            "accommodation_heads": accomm_heads,
            "accommodation_mortality": accomm_mort,
            "food_deliveries_count": len(food),
            "food_delivered_kg": total_food_kg,
            "vaccination_count": len(vaccination),
            "vaccination_sentinel_1899": vacc_1899,
            "slaughter_count": len(slaughter),
            "slaughter_heads": total_slaughter_heads,
            "weight_count": len(weight),
            "weight_heads": total_weight_heads,
            "weight_net_kg": total_net_weight,
            "weight_avg_kg": avg_weight,
            "weight_doa": total_doa,
            "events_count": len(events),
        },
        "routes": {
            "forecast_accommodations": forecast,
            "accommodation_data": accommodation,
            "food_deliveries": food,
            "vaccination_medications": vaccination,
            "scheduled_slaughters": slaughter,
            "live_chicken_weights": weight,
            "integration_events": events,
        },
    }


COMPLETENESS_RULES = {
    "integration_events": [
        ("id", "TRIM(COALESCE(id, '')) != ''"),
        ("created_at", "TRIM(COALESCE(created_at, '')) != ''"),
        ("route", "TRIM(COALESCE(route, '')) != ''"),
        ("operation", "TRIM(COALESCE(operation, '')) != ''"),
        ("executed=true", "executed = 1"),
        ("identifier", "identifier IS NOT NULL AND TRIM(identifier) != ''"),
        ("irn", "irn IS NOT NULL AND TRIM(irn) != ''"),
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
    ],
    "forecast_accommodations": [
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
        ("date_moved_in", "TRIM(COALESCE(date_moved_in, '')) != ''"),
        ("time_moved_in", "TRIM(COALESCE(time_moved_in, '')) != ''"),
        ("head_placed>0", "COALESCE(head_placed, 0) > 0"),
    ],
    "accommodation_data": [
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
        ("trans_date", "TRIM(COALESCE(trans_date, '')) != ''"),
        ("hatchery", "TRIM(COALESCE(hatchery, '')) != ''"),
        ("breed_name", "TRIM(COALESCE(breed_name, '')) != ''"),
        ("age", "age IS NOT NULL"),
        ("head_placed>0", "COALESCE(head_placed, 0) > 0"),
        ("mortality", "mortality IS NOT NULL"),
        ("chick_weight>0", "COALESCE(chick_weight, 0) > 0"),
        ("vaccination", "TRIM(COALESCE(vaccination, '')) != ''"),
    ],
    "food_deliveries": [
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
        ("delivery_date", "TRIM(COALESCE(delivery_date, '')) != ''"),
        ("feed_type_no", "TRIM(COALESCE(feed_type_no, '')) != ''"),
        ("feed_type_name", "TRIM(COALESCE(feed_type_name, '')) != ''"),
        ("delivered_weight>0", "COALESCE(delivered_weight, 0) > 0"),
        ("vehicle_no", "TRIM(COALESCE(vehicle_no, '')) != ''"),
    ],
    "vaccination_medications": [
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
        ("product_type", "TRIM(COALESCE(product_type, '')) != ''"),
        ("product_sku", "TRIM(COALESCE(product_sku, '')) != ''"),
        ("lot_no", "TRIM(COALESCE(lot_no, '')) != ''"),
        ("quantity>0", "COALESCE(quantity, 0) > 0"),
        ("withdrawal_days", "TRIM(COALESCE(withdrawal_days, '')) != ''"),
        ("treatment_date_range (real)", "is_sentinel_1899 = 0 AND TRIM(COALESCE(treatment_date_range, '')) != ''"),
    ],
    "scheduled_slaughters": [
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
        ("date_sold", "TRIM(COALESCE(date_sold, '')) != ''"),
        ("start_date_catch", "TRIM(COALESCE(start_date_catch, '')) != ''"),
        ("date_feeders_raised", "TRIM(COALESCE(date_feeders_raised, '')) != ''"),
        ("gta_number", "TRIM(COALESCE(gta_number, '')) != ''"),
        ("gta_series", "TRIM(COALESCE(gta_series, '')) != ''"),
        ("head_count>0", "COALESCE(head_count, 0) > 0"),
        ("projected_average_weight>0", "COALESCE(projected_average_weight, 0) > 0"),
    ],
    "live_chicken_weights": [
        ("complex_entity_no", "TRIM(COALESCE(complex_entity_no, '')) != ''"),
        ("fiscal_note", "TRIM(COALESCE(fiscal_note, '')) != ''"),
        ("drive_to_farm_vehicle_no", "TRIM(COALESCE(drive_to_farm_vehicle_no, '')) != ''"),
        ("farm_head_count>0", "COALESCE(farm_head_count, 0) > 0"),
        ("doa", "doa IS NOT NULL"),
        ("farm_gross_weight>0", "COALESCE(farm_gross_weight, 0) > 0"),
        ("farm_net_weight>0", "COALESCE(farm_net_weight, 0) > 0"),
        ("farm_average_weight>0", "COALESCE(farm_average_weight, 0) > 0"),
    ],
}


def _compute_batch_field_fill(forecast, accommodation, food, vaccination, slaughter, weight):
    """Exact cell-level completeness (% of expected fields actually filled/valid) for a single batch."""
    specs = [
        (forecast, [("date_moved_in", "str"), ("time_moved_in", "str"), ("head_placed", "pos")]),
        (accommodation, [("trans_date", "str"), ("hatchery", "str"), ("breed_name", "str"), ("age", "nn"), ("head_placed", "pos"), ("mortality", "nn"), ("chick_weight", "pos"), ("vaccination", "str")]),
        (food, [("delivery_date", "str"), ("feed_type_no", "str"), ("feed_type_name", "str"), ("delivered_weight", "pos"), ("vehicle_no", "str")]),
        (vaccination, [("product_type", "str"), ("product_sku", "str"), ("lot_no", "str"), ("quantity", "pos"), ("withdrawal_days", "str"), ("treatment_date_range", "date_real")]),
        (slaughter, [("date_sold", "str"), ("start_date_catch", "str"), ("date_feeders_raised", "str"), ("gta_number", "str"), ("gta_series", "str"), ("head_count", "pos"), ("projected_average_weight", "pos")]),
        (weight, [("fiscal_note", "str"), ("drive_to_farm_vehicle_no", "str"), ("farm_head_count", "pos"), ("doa", "nn"), ("farm_gross_weight", "pos"), ("farm_net_weight", "pos"), ("farm_average_weight", "pos")]),
    ]
    filled = 0
    total = 0
    missing = {}
    for rows, cols in specs:
        for r in rows:
            for cname, kind in cols:
                total += 1
                v = r.get(cname)
                ok = False
                if kind == "str":
                    ok = bool(str(v or "").strip())
                elif kind == "pos":
                    ok = (v is not None) and float(v or 0) > 0
                elif kind == "nn":
                    ok = v is not None
                elif kind == "date_real":
                    ok = bool(str(v or "").strip()) and ("1899" not in str(v))
                if ok:
                    filled += 1
                else:
                    missing[cname] = missing.get(cname, 0) + 1
    pct = round(filled * 100.0 / total, 1) if total else 0.0
    return {"filled": filled, "total": total, "pct": pct, "missing_fields": missing}


def compute_dataset_completeness(db_path=DEFAULT_DB_PATH):
    """Exact field-level fill-rate report across all tables (case for devs & stakeholders)."""
    init_db(db_path)
    tables = []
    tot_filled = 0
    tot_cells = 0
    with get_conn(db_path) as conn:
        for tname, rules in COMPLETENESS_RULES.items():
            row_cnt = conn.execute(f"SELECT COUNT(*) FROM {tname}").fetchone()[0]
            fields = []
            t_filled = 0
            t_cells = row_cnt * len(rules)
            for lbl, expr in rules:
                ok_cnt = conn.execute(f"SELECT COUNT(*) FROM {tname} WHERE {expr}").fetchone()[0] if row_cnt else 0
                pct = round(ok_cnt * 100.0 / row_cnt, 1) if row_cnt else 0.0
                fields.append({
                    "field": lbl,
                    "filled": ok_cnt,
                    "total": row_cnt,
                    "missing": row_cnt - ok_cnt,
                    "pct": pct,
                })
                t_filled += ok_cnt
            t_pct = round(t_filled * 100.0 / t_cells, 1) if t_cells else 0.0
            tot_filled += t_filled
            tot_cells += t_cells
            tables.append({
                "table": tname,
                "rows": row_cnt,
                "filled_cells": t_filled,
                "total_cells": t_cells,
                "pct": t_pct,
                "gaps": [f for f in fields if f["pct"] < 100.0],
                "fields": fields,
            })
    return {
        "ok": True,
        "overall_filled": tot_filled,
        "overall_cells": tot_cells,
        "overall_pct": round(tot_filled * 100.0 / tot_cells, 1) if tot_cells else 0.0,
        "tables": tables,
    }
