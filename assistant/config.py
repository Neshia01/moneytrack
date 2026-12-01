import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv


# Project paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATABASE_PATH = PROJECT_ROOT / "database" / "moneytrack.db"

# Load environment variables from project root
load_dotenv(PROJECT_ROOT / ".env")


def get_int_env(name, default):
    """Read an integer environment variable safely."""
    value = os.getenv(name, str(default))

    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(
            f"Environment variable {name} harus berupa angka."
        ) from exc


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

TELEGRAM_ALLOWED_USER_IDS = {
    int(user_id.strip())
    for user_id in os.getenv(
        "TELEGRAM_ALLOWED_USER_IDS", ""
    ).split(",")
    if user_id.strip().isdigit()
}

TIMEZONE_NAME = os.getenv("TIMEZONE", "Asia/Jakarta")
TIMEZONE = ZoneInfo(TIMEZONE_NAME)

REMINDER_HOUR = get_int_env("REMINDER_HOUR", 21)
REMINDER_MINUTE = get_int_env("REMINDER_MINUTE", 0)


def validate_config():
    """Validate required Telegram configuration."""
    if not BOT_TOKEN:
        raise ValueError(
            "BOT_TOKEN belum diisi di file .env."
        )

    if not TELEGRAM_ALLOWED_USER_IDS:
        raise ValueError(
            "TELEGRAM_ALLOWED_USER_IDS belum diisi di file .env."
        )

    if not 0 <= REMINDER_HOUR <= 23:
        raise ValueError("REMINDER_HOUR harus antara 0-23.")

    if not 0 <= REMINDER_MINUTE <= 59:
        raise ValueError("REMINDER_MINUTE harus antara 0-59.")
