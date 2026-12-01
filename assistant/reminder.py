import logging
from datetime import date, datetime

from assistant.config import TIMEZONE
from assistant.database import get_connection, get_readonly_connection
from assistant.services import get_budget_status
from assistant.chatbot.engine import format_rupiah


logger = logging.getLogger(__name__)


# ==========================================
# SUBSCRIBER MANAGEMENT
# ==========================================

def get_active_subscribers():
    connection = get_connection()

    try:
        rows = connection.execute("""
            SELECT chat_id
            FROM telegram_subscribers
            WHERE is_active = 1
        """).fetchall()

        return [row["chat_id"] for row in rows]

    finally:
        connection.close()


# ==========================================
# REMINDER LOG MANAGEMENT
# ==========================================

def reminder_already_sent(reminder_key):
    connection = get_connection()

    try:
        row = connection.execute("""
            SELECT 1
            FROM reminder_logs
            WHERE reminder_key = ?
            LIMIT 1
        """, (reminder_key,)).fetchone()

        return row is not None

    finally:
        connection.close()


def record_reminder(
    reminder_key,
    reminder_type,
    reference_id=None,
    period=None,
):
    connection = get_connection()

    try:
        connection.execute("""
            INSERT OR IGNORE INTO reminder_logs (
                reminder_key,
                reminder_type,
                reference_id,
                period
            )
            VALUES (?, ?, ?, ?)
        """, (
            reminder_key,
            reminder_type,
            reference_id,
            period,
        ))

        connection.commit()

    finally:
        connection.close()


async def send_once(
    bot,
    chat_id,
    reminder_key,
    reminder_type,
    message,
    reference_id=None,
    period=None,
):
    if reminder_already_sent(reminder_key):
        logger.info(
            "Reminder sudah pernah dikirim: %s",
            reminder_key,
        )
        return

    try:
        await bot.send_message(
            chat_id=chat_id,
            text=message,
            parse_mode="Markdown",
        )

        record_reminder(
            reminder_key,
            reminder_type,
            reference_id,
            period,
        )

        logger.info(
            "Reminder %s berhasil dikirim ke chat %s.",
            reminder_type,
            chat_id,
        )

    except Exception:
        logger.exception(
            "Gagal mengirim reminder %s ke chat %s.",
            reminder_type,
            chat_id,
        )


# ==========================================
# BUDGET REMINDERS
# ==========================================

async def send_budget_reminders(bot, subscribers, today):
    month = today.strftime("%Y-%m")
    result = get_budget_status(month)

    for item in result["categories"]:
        status = item["status"]

        if status not in ("warning", "exceeded"):
            continue

        category_id = item["category_id"]
        category_name = item["category_name"]
        percentage = item["percentage"]

        if status == "warning":
            heading = "\u26A0\uFE0F Anggaran Mendekati Batas"
            description = (
                "Pengeluaran sudah mencapai minimal 80% "
                "dari anggaran."
            )
        else:
            heading = "\U0001F6A8 Anggaran Terlampaui"
            description = (
                "Pengeluaran sudah mencapai atau melebihi "
                "anggaran yang ditetapkan."
            )

        message = (
            f"{heading}\n\n"
            f"Kategori: *{category_name}*\n"
            f"Pengeluaran: {format_rupiah(item['spent_amount'])}\n"
            f"Anggaran: {format_rupiah(item['budget_amount'])}\n"
            f"Penggunaan: {percentage:.1f}%\n\n"
            f"{description}"
        )

        for chat_id in subscribers:
            reminder_key = (
                f"budget:{chat_id}:{month}:"
                f"{category_id}:{status}"
            )

            await send_once(
                bot=bot,
                chat_id=chat_id,
                reminder_key=reminder_key,
                reminder_type=f"budget_{status}",
                message=message,
                reference_id=category_id,
                period=month,
            )


# ==========================================
# DEBT AND RECEIVABLE REMINDERS
# ==========================================

async def send_due_date_reminders(bot, subscribers, today):
    connection = get_readonly_connection()

    try:
        rows = connection.execute("""
            SELECT
                id,
                person_name,
                remaining_amount,
                type,
                due_date
            FROM debts
            WHERE status = 'active'
              AND remaining_amount > 0
              AND due_date IS NOT NULL
              AND TRIM(due_date) != ''
            ORDER BY due_date ASC
        """).fetchall()

    finally:
        connection.close()

    for row in rows:
        try:
            due_date = date.fromisoformat(row["due_date"][:10])

        except (ValueError, TypeError):
            logger.warning(
                "Format due_date tidak valid untuk data ID %s.",
                row["id"],
            )
            continue

        days_left = (due_date - today).days

        if days_left > 3:
            continue

        if row["type"] == "debt":
            label = "Utang"
            emoji = "\U0001F534"

        elif row["type"] == "receivable":
            label = "Piutang"
            emoji = "\U0001F7E2"

        else:
            continue

        if days_left < 0:
            status_text = f"Terlambat {abs(days_left)} hari"
            heading = f"\U0001F6A8 {label} Sudah Jatuh Tempo"

        elif days_left == 0:
            status_text = "Jatuh tempo hari ini"
            heading = f"\u23F0 {label} Jatuh Tempo Hari Ini"

        else:
            status_text = f"Jatuh tempo dalam {days_left} hari"
            heading = f"\U0001F514 Pengingat {label}"

        message = (
            f"{heading}\n\n"
            f"Nama: *{row['person_name']}*\n"
            f"Sisa: {format_rupiah(row['remaining_amount'])}\n"
            f"Jatuh tempo: {due_date.strftime('%d-%m-%Y')}\n"
            f"Status: {status_text}\n\n"
            f"{emoji} Periksa kembali catatan {label.lower()} "
            f"di MoneyTrack."
        )

        for chat_id in subscribers:
            reminder_key = (
                f"due:{chat_id}:{row['id']}:"
                f"{today.isoformat()}"
            )

            await send_once(
                bot=bot,
                chat_id=chat_id,
                reminder_key=reminder_key,
                reminder_type=f"{row['type']}_due",
                message=message,
                reference_id=row["id"],
                period=today.isoformat(),
            )


# ==========================================
# FINANCIAL REMINDER
# ==========================================

async def send_daily_reminders(bot):
    """
    Mengirim pengingat anggaran dan utang/piutang
    setiap hari pukul 06.00 WIB.
    """
    subscribers = get_active_subscribers()

    if not subscribers:
        logger.info("Belum ada subscriber Telegram aktif.")
        return

    today = datetime.now(TIMEZONE).date()

    try:
        await send_budget_reminders(
            bot,
            subscribers,
            today,
        )

        await send_due_date_reminders(
            bot,
            subscribers,
            today,
        )

    except Exception:
        logger.exception(
            "Gagal menjalankan pengingat anggaran "
            "dan jatuh tempo."
        )


# ==========================================
# DAILY RECORDING REMINDER
# ==========================================

async def send_recording_reminders(bot):
    """
    Mengirim pengingat pencatatan transaksi
    setiap hari pukul 21.00 WIB.
    """
    subscribers = get_active_subscribers()

    if not subscribers:
        logger.info("Belum ada subscriber Telegram aktif.")
        return

    today = datetime.now(TIMEZONE).date()
    today_text = today.strftime("%d-%m-%Y")

    message = (
        "\U0001F319 *Pengingat Pencatatan Keuangan*\n\n"
        "Jangan lupa catat keuangan hari ini di MoneyTrack!\n\n"
        "Sudah mencatat semua:\n"
        "\U0001F4B0 Pemasukan hari ini?\n"
        "\U0001F6CD\uFE0F Pengeluaran hari ini?\n\n"
        "Yuk, periksa kembali catatanmu agar tidak ada "
        "transaksi yang terlewat.\n\n"
        f"\U0001F4C5 {today_text}"
    )

    for chat_id in subscribers:
        reminder_key = (
            f"daily_record:{chat_id}:{today.isoformat()}"
        )

        await send_once(
            bot=bot,
            chat_id=chat_id,
            reminder_key=reminder_key,
            reminder_type="daily_recording",
            message=message,
            period=today.isoformat(),
        )
