from __future__ import annotations

import asyncio
import json
import logging
import signal

from app.broker import JobQueue
from app.config import Settings
from app.messages import ScrapeCompleted
from app.persistence import persist_import
from app.storage import Storage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("finance_advisor.db_worker")


async def run_db_worker() -> None:
    settings = Settings.from_env()
    storage = Storage(settings.data_dir, settings.database_url)
    job_queue = JobQueue(settings.rabbitmq_url, settings.rabbitmq_persistence_queue)
    connection = await job_queue.connect()
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=1)
    queue = await job_queue.declare(channel)
    is_stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signal_name, is_stopping.set)

    logger.info(
        "DB worker started, consuming RabbitMQ queue %s",
        settings.rabbitmq_persistence_queue,
    )
    while not is_stopping.is_set():
        raw_message = await queue.get(timeout=1, fail=False)
        if raw_message is None:
            continue
        async with raw_message.process(requeue=True):
            message = ScrapeCompleted.model_validate(json.loads(raw_message.body))
            logger.info("Persisting import %s", message.job_id)
            try:
                persist_import(storage, message)
            except Exception as exc:
                delivery_count = int(
                    raw_message.headers.get("x-delivery-count", 0)
                )
                storage.append_job_log(
                    message.job_id,
                    f"Persistance à retenter : {type(exc).__name__}: {exc}",
                )
                if delivery_count >= job_queue.delivery_limit - 1:
                    storage.update_job(
                        message.job_id,
                        status="failed",
                        error=f"Persistance impossible après plusieurs tentatives : {exc}",
                        current_fund="",
                    )
                raise

    await channel.close()
    await job_queue.close()
    logger.info("DB worker stopped")


def main() -> None:
    asyncio.run(run_db_worker())


if __name__ == "__main__":
    main()
