import os
import re
from pathlib import Path

import psycopg2
import psycopg2.extras

# The schema file lives next to this file (inside the project folder).
BASE_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = BASE_DIR / "schema.sql"


def _database_url():
    """Read the PostgreSQL connection URL from the environment.

    Supports the common DATABASE_URL name. Also accepts postgres:// and
    normalizes it to postgresql:// (some platforms still provide the old form).
    """
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        # Sensible local default for development.
        url = "postgresql://postgres:postgres@localhost:5432/billbuddy"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def _translate_sql(sql):
    """Translate small SQLite-isms used by this app to PostgreSQL.

    This keeps app.py simple and makes the migration explicit in one place.
    """
    # qmark -> pyformat param style
    sql = sql.replace("?", "%s")

    # INSERT OR IGNORE ... (group_members has UNIQUE(group_id, user_id))
    if re.search(r"\bINSERT\s+OR\s+IGNORE\s+INTO\s+group_members\b", sql, re.IGNORECASE):
        sql = re.sub(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT INTO", sql, flags=re.IGNORECASE)
        # add ON CONFLICT only if not present
        if "ON CONFLICT" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT (group_id, user_id) DO NOTHING"

    # INSERT OR REPLACE for item_shares (UNIQUE(item_id, participant_id))
    m = re.search(r"\bINSERT\s+OR\s+REPLACE\s+INTO\s+item_shares\b", sql, re.IGNORECASE)
    if m:
        sql = re.sub(r"\bINSERT\s+OR\s+REPLACE\s+INTO\b", "INSERT INTO", sql, flags=re.IGNORECASE)
        if "ON CONFLICT" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + (
                " ON CONFLICT (item_id, participant_id) DO UPDATE SET "
                "share_amount = EXCLUDED.share_amount"
            )

    return sql


class _CursorWrapper:
    def __init__(self, cursor):
        self._cursor = cursor
        self.lastrowid = None

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor)


class DB:
    """Small wrapper that mimics the sqlite3 API used by this app."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=None):
        sql = _translate_sql(sql)
        cur = self._conn.cursor()

        is_insert = bool(re.match(r"\s*INSERT\b", sql, re.IGNORECASE))
        has_returning = "RETURNING" in sql.upper()
        wants_id = is_insert and not has_returning and "ON CONFLICT" not in sql.upper()

        if wants_id:
            # Append RETURNING id so we can expose lastrowid like sqlite3.
            sql_to_run = sql.rstrip().rstrip(";") + " RETURNING id"
        else:
            sql_to_run = sql

        cur.execute(sql_to_run, params)

        wrapped = _CursorWrapper(cur)
        if wants_id:
            # We appended RETURNING id and consumed that one row.
            row = cur.fetchone()
            wrapped.lastrowid = row["id"] if row is not None and "id" in row.keys() else None
            # Make future fetchone() calls return None (the row was consumed here).
            wrapped.fetchone = lambda: None
        return wrapped

    def executescript(self, sql):
        # psycopg2 can execute multi-statement SQL in a single execute call.
        cur = self._conn.cursor()
        cur.execute(sql)

    def commit(self):
        self._conn.commit()

    def close(self):
        self._conn.close()


def get_db():
    """Open a PostgreSQL connection.

    RealDictCursor makes rows behave like dictionaries (row["name"]),
    which matches how the rest of the app reads query results.
    """
    conn = psycopg2.connect(_database_url(), cursor_factory=psycopg2.extras.RealDictCursor)
    return DB(conn)


def init_db():
    """Create the tables if they do not exist yet.

    We read schema.sql and run it. This is safe to run on every start because
    the schema uses CREATE TABLE IF NOT EXISTS.
    """
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    connection = get_db()
    try:
        connection.executescript(schema)

        # Older databases may be missing preferred_currency. Add it safely.
        row = connection.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'users' AND column_name = 'preferred_currency'
            """
        ).fetchone()
        if row is None:
            connection.execute(
                "ALTER TABLE users ADD COLUMN preferred_currency TEXT NOT NULL DEFAULT 'INR'"
            )

        connection.commit()
    finally:
        connection.close()
