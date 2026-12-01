import logging

from telegram import Update
from telegram.ext import (
    ContextTypes,
    CommandHandler,
    MessageHandler,
    filters,
)

from assistant.config import TELEGRAM_ALLOWED_USER_IDS
from assistant.database import get_connection
from assistant.chatbot.engine import (
    generate_response,
    get_help_message,
)


logger = logging.getLogger(__name__)


def is_authorized(update: Update) -> bool:
    user = update.effective_user

    return (
        user is not None
        and user.id in TELEGRAM_ALLOWED_USER_IDS
        and update.effective_chat is not None
        and update.effective_chat.type == "private"
    )


async def reject_unauthorized(update: Update):
    if update.effective_message:
        await update.effective_message.reply_text(
            "Maaf, akun Telegram ini belum memiliki akses "
            "ke MoneyTrack Assistant."
        )


async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if not is_authorized(update):
        await reject_unauthorized(update)
        return

    user = update.effective_user
    chat = update.effective_chat

    connection = get_connection()

    try:
        connection.execute(
            """
            INSERT INTO telegram_subscribers (
                chat_id,
                user_id,
                username,
                first_name,
                is_active,
                updated_at
            )
            VALUES (?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET
                user_id = excluded.user_id,
                username = excluded.username,
                first_name = excluded.first_name,
                is_active = 1,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                chat.id,
                user.id,
                user.username,
                user.first_name,
            ),
        )
        connection.commit()

    except Exception:
        connection.rollback()
        logger.exception("Gagal mendaftarkan subscriber Telegram.")
        await update.effective_message.reply_text(
            "Terjadi kendala saat mengaktifkan bot. Coba lagi nanti."
        )
        return

    finally:
        connection.close()

    await update.effective_message.reply_text(
        "🐱 *MoneyTrack Assistant aktif!*\n\n"
        "Kamu bisa bertanya tentang saldo, pemasukan, "
        "pengeluaran, anggaran, utang, dan piutang.\n\n"
        "Ketik /help untuk melihat panduan.",
        parse_mode="Markdown",
    )


async def help_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if not is_authorized(update):
        await reject_unauthorized(update)
        return

    await update.effective_message.reply_text(
        get_help_message(),
        parse_mode="Markdown",
    )


async def process_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if not is_authorized(update):
        await reject_unauthorized(update)
        return

    message = update.effective_message.text.strip()

    try:
        response = generate_response(message)

        await update.effective_message.reply_text(
            response,
            parse_mode="Markdown",
        )

    except Exception:
        logger.exception("Gagal memproses pesan Telegram.")

        await update.effective_message.reply_text(
            "Maaf, terjadi kendala saat memproses pertanyaanmu."
        )


def register_handlers(application):
    """Daftarkan command dan pesan teks Telegram."""
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))

    command_map = {
        "saldo": "saldo",
        "pengeluaran": "pengeluaran",
        "pemasukan": "pemasukan",
        "kategori": "kategori",
        "anggaran": "anggaran",
        "utang": "utang",
        "piutang": "piutang",
        "ringkasan": "ringkasan",
    }

    for command, message in command_map.items():
        async def command_callback(
            update: Update,
            context: ContextTypes.DEFAULT_TYPE,
            query=message,
        ):
            if not is_authorized(update):
                await reject_unauthorized(update)
                return

            response = generate_response(f"/{query}")

            await update.effective_message.reply_text(
                response,
                parse_mode="Markdown",
            )

        application.add_handler(
            CommandHandler(command, command_callback)
        )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            process_message,
        )
    )
