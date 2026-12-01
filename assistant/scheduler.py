import logging
from datetime import time

from assistant.config import TIMEZONE
from assistant.reminder import (
    send_daily_reminders,
    send_recording_reminders,
)


logger = logging.getLogger(__name__)


async def finance_reminder_job(context):
    """Menjalankan pengingat anggaran dan utang/piutang."""
    await send_daily_reminders(context.bot)


async def recording_reminder_job(context):
    """Menjalankan pengingat pencatatan transaksi."""
    await send_recording_reminders(context.bot)


def register_scheduler(application):
    """Mendaftarkan dua jadwal reminder MoneyTrack."""

    if application.job_queue is None:
        raise RuntimeError(
            "JobQueue tidak tersedia. "
            "Pastikan python-telegram-bot[job-queue] terpasang."
        )

    # Pengingat anggaran, utang, dan piutang: 06.00 WIB
    application.job_queue.run_daily(
        callback=finance_reminder_job,
        time=time(6, 0, tzinfo=TIMEZONE),
        name="moneytrack_finance_reminder",
    )

    # Pengingat pencatatan keuangan: 21.00 WIB
    application.job_queue.run_daily(
        callback=recording_reminder_job,
        time=time(21, 0, tzinfo=TIMEZONE),
        name="moneytrack_recording_reminder",
    )

    logger.info(
        "Scheduler MoneyTrack aktif: "
        "pengingat keuangan 06.00 dan pencatatan 21.00 (%s).",
        TIMEZONE.key,
    )

