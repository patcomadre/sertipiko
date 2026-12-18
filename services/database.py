"""Database connection helpers: SQLite locally, PostgreSQL when hosted.

`connect(target)` takes either a file path (SQLite) or a postgresql:// URL
(PostgreSQL). Both connections offer the same small interface the rest of
the code uses: execute(), executemany(), commit(), rollback(), close(),
and rows that work as row["name"] and row[0].

Every query in the system uses ? placeholders so user input is never pasted
into SQL text (this blocks SQL injection). For PostgreSQL the adapter turns
each ? into the driver's %s placeholder; the values still travel separately.
"""
import sqlite3
from pathlib import Path

try:  # psycopg is only needed when DATABASE_URL points at PostgreSQL
    import psycopg
except ImportError:  # pragma: no cover - local installs without psycopg
    psycopg = None

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
PG_SCHEMA_PATH = Path(__file__).with_name("schema_pg.sql")

# Catch these instead of sqlite3.* so the same code works on both databases.
IntegrityError = (sqlite3.IntegrityError,) + ((psycopg.IntegrityError,) if psycopg else ())
DatabaseError = (sqlite3.Error,) + ((psycopg.Error,) if psycopg else ())

TABLES = (
    "users", "seminars", "certificate_templates", "attendees",
    "certificates", "deliveries", "payments", "pipeline_runs", "rejected_rows",
)


def is_postgres_url(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


# ---- PostgreSQL adapter -------------------------------------------------

class Row(dict):
    """A dict row that also allows row[0], like sqlite3.Row."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    names = [column.name for column in cursor.description or []]

    def make_row(values):
        return Row(zip(names, values))

    return make_row


class PgCursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


class PgConnection:
    """Makes a psycopg connection look like the sqlite3 one we already use."""

    is_postgres = True

    def __init__(self, url: str):
        if psycopg is None:
            raise RuntimeError("DATABASE_URL is PostgreSQL but psycopg is not installed.")
        self._conn = psycopg.connect(url, row_factory=_row_factory)

    @staticmethod
    def _convert(sql: str) -> str:
        return sql.replace("%", "%%").replace("?", "%s")

    def execute(self, sql: str, params=()):
        query = self._convert(sql)
        wants_id = query.lstrip().upper().startswith("INSERT") and "RETURNING" not in query.upper()
        if wants_id:
            query += " RETURNING id"
        try:
            cursor = self._conn.execute(query, tuple(params))
        except psycopg.Error:
            # PostgreSQL aborts the whole transaction after an error; roll back
            # so the request can keep using the connection (SQLite does not need this).
            self._conn.rollback()
            raise
        lastrowid = None
        if wants_id:
            returned = cursor.fetchone()
            lastrowid = returned["id"] if returned else None
        return PgCursor(cursor, lastrowid)

    def executemany(self, sql: str, seq):
        with self._conn.cursor() as cursor:
            cursor.executemany(self._convert(sql), [tuple(p) for p in seq])

    def executescript(self, script: str):
        self._conn.execute(script)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


# ---- public helpers -----------------------------------------------------

def connect(target: str):
    """Open SQLite (file path) or PostgreSQL (postgresql:// URL)."""
    if is_postgres_url(target):
        return PgConnection(target)
    if target != ":memory:":
        Path(target).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if target != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")    # readers do not block the writer
        conn.execute("PRAGMA synchronous = NORMAL")  # safe with WAL, far fewer disk flushes
    return conn


def is_postgres(conn) -> bool:
    return getattr(conn, "is_postgres", False)


def init_db(conn) -> None:
    """Create the tables (file input: reads the schema file for this database)."""
    path = PG_SCHEMA_PATH if is_postgres(conn) else SCHEMA_PATH
    with open(path, encoding="utf-8") as fh:
        conn.executescript(fh.read())
    add_missing_columns(conn)
    conn.commit()


# Columns added after the first release. CREATE TABLE IF NOT EXISTS leaves an
# existing table alone, so a database made before then gets them here.
LATER_COLUMNS = (
    ("certificate_templates", "signature_png", "TEXT NOT NULL DEFAULT ''"),
)


def add_missing_columns(conn) -> None:
    for table, column, definition in LATER_COLUMNS:
        if is_postgres(conn):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")
        else:
            existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def wipe(conn) -> None:
    """Delete every row and restart the id counters (used by the seed --reset)."""
    if is_postgres(conn):
        conn.execute("TRUNCATE " + ", ".join(TABLES) + " RESTART IDENTITY CASCADE")
    else:
        for table in reversed(TABLES):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM sqlite_sequence")
    conn.commit()


def count_rows(conn, table: str) -> int:
    """Count rows in one of our own tables (table name checked against a set)."""
    if table not in set(TABLES):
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
