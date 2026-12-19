import sqlite3
from pathlib import Path

# The database file lives next to this file (inside the project folder).
BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "billbuddy.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"


def get_db():
    """Open a SQLite connection for the current request/task.

    row_factory makes rows behave like dictionaries (row["name"]).
    foreign_keys are turned on so the database enforces our relationships.
    """
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    """Create the tables if they do not exist yet.

    We read schema.sql and run it as a script. This is safe to run on every
    start because the schema uses CREATE TABLE IF NOT EXISTS.
    """
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    connection = get_db()
    try:
        connection.executescript(schema)

        # Older databases were created before preferred_currency existed.
        # Add the column instead of deleting the database or losing accounts.
        columns = connection.execute("PRAGMA table_info(users)").fetchall()
        column_names = {column["name"] for column in columns}
        if "preferred_currency" not in column_names:
            connection.execute(
                "ALTER TABLE users ADD COLUMN preferred_currency "
                "TEXT NOT NULL DEFAULT 'INR'"
            )

        connection.commit()
    finally:
        connection.close()
