"""SQLite connection helpers.

Every query in the system uses ? placeholders so user input is never pasted
into SQL text (this blocks SQL injection).
"""
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(db_path: str) -> sqlite3.Connection:
    """Open a connection with dict-like rows and foreign keys switched on."""
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if db_path != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")    # readers do not block the writer
        conn.execute("PRAGMA synchronous = NORMAL")  # safe with WAL, far fewer disk flushes
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create the tables (file input: reads schema.sql)."""
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        conn.executescript(fh.read())
    conn.commit()


def count_rows(conn: sqlite3.Connection, table: str) -> int:
    """Count rows in one of our own tables (table name checked against a set)."""
    allowed = {
        "users", "seminars", "certificate_templates", "attendees",
        "certificates", "deliveries", "payments", "pipeline_runs", "rejected_rows",
    }
    if table not in allowed:
        raise ValueError(f"Unknown table: {table}")
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---- Flask integration -------------------------------------------------

def get_db():
    """Return the connection for the current request (one per request)."""
    from flask import current_app, g

    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None) -> None:
    from flask import g

    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
