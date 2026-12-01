import logging

from telegram.ext import Application

from assistant.config import BOT_TOKEN, validate_config
from assistant.database import init_assistant_tables
from assistant.handlers import register_handlers
from assistant.scheduler import register_scheduler


def main():
    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.INFO,
    )

    logger = logging.getLogger(__name__)

    try:
        validate_config()
        init_assistant_tables()

        application = (
            Application.builder()
            .token(BOT_TOKEN)
            .build()
        )

        register_handlers(application)
        register_scheduler(application)

        logger.info("MoneyTrack Telegram Assistant sedang dijalankan.")

        application.run_polling(
            allowed_updates=["message"],
        )

    except KeyboardInterrupt:
        logger.info("MoneyTrack Telegram Assistant dihentikan.")

    except Exception:
        logger.exception(
            "MoneyTrack Telegram Assistant gagal dijalankan."
        )
        raise


if __name__ == "__main__":
    main()
