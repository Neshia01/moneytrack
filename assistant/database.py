import sqlite3

from assistant.config import DATABASE_PATH


def get_connection():
    """Open a regular connection for assistant-owned table operations."""
    if not DATABASE_PATH.exists():
        raise FileNotFoundError(
            f"Database MoneyTrack tidak ditemukan: {DATABASE_PATH}"
        )

    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=10
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")

    return connection


def get_readonly_connection():
    """Open a read-only connection to the existing MoneyTrack database."""
    if not DATABASE_PATH.exists():
        raise FileNotFoundError(
            f"Database MoneyTrack tidak ditemukan: {DATABASE_PATH}"
        )

    database_uri = DATABASE_PATH.as_uri() + "?mode=ro"

    connection = sqlite3.connect(
        database_uri,
        uri=True,
        timeout=10
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")

    return connection


def init_assistant_tables():
    """Create Telegram-specific tables without modifying finance data."""
    connection = get_connection()

    try:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS telegram_subscribers (
                chat_id INTEGER PRIMARY KEY,
                user_id INTEGER,
                username TEXT,
                first_name TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS reminder_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reminder_key TEXT NOT NULL UNIQUE,
                reminder_type TEXT NOT NULL,
                reference_id INTEGER,
                period TEXT,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
        """)

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()
