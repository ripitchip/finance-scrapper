from __future__ import annotations

import asyncio
import json
import logging
import signal

from app.broker import JobQueue
from app.config import Settings
from app.connectors.fund_web import FundWebConnector
from app.messages import ScrapeRequested
from app.scraping import CollectionCancelled, CollectionPaused, collect_import
from app.storage import Storage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("finance_advisor.worker")


async def run_worker() -> None:
    settings = Settings.from_env()
    storage = Storage(settings.data_dir, settings.database_url)
    connectors = [
        FundWebConnector(
            headless=settings.scraper_headless,
            timeout_seconds=settings.scraper_timeout_seconds,
            workers=settings.scraper_workers,
            quantalys_url_template=settings.quantalys_url_template,
        )
    ]
    is_stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signal_name, is_stopping.set)

    job_queue = JobQueue(settings.rabbitmq_url, settings.rabbitmq_queue)
    persistence_queue = JobQueue(
        settings.rabbitmq_url,
        settings.rabbitmq_persistence_queue,
    )
    connection = await job_queue.connect()
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=1)
    queue = await job_queue.declare(channel)

    async def recover_jobs() -> None:
        interval = min(60.0, settings.worker_lease_seconds / 2)
        while not is_stopping.is_set():
            for recoverable_job in storage.list_recoverable_jobs(
                lease_seconds=settings.worker_lease_seconds,
            ):
                await job_queue.publish(recoverable_job.id)
            try:
                await asyncio.wait_for(is_stopping.wait(), timeout=interval)
            except TimeoutError:
                continue

    async def consume() -> None:
        while not is_stopping.is_set():
            message = await queue.get(timeout=1, fail=False)
            if message is None:
                continue
            try:
                request = ScrapeRequested.model_validate(json.loads(message.body))
            except Exception as exc:
                logger.error("Rejecting invalid queue message: %s", exc)
                await message.reject(requeue=False)
                continue

            job_id = request.job_id
            try:
                job = storage.claim_job(
                    job_id,
                    lease_seconds=settings.worker_lease_seconds,
                )
            except Exception:
                await message.nack(requeue=True)
                raise
            if job is None:
                logger.info("Ignoring obsolete or duplicate job %s", job_id)
                await message.ack()
                continue

            # PostgreSQL now owns the durable execution lease. RabbitMQ must not
            # wait for a potentially multi-hour Playwright run before receiving
            # its acknowledgement (the broker default timeout is 30 minutes).
            await message.ack()
            logger.info("Processing import %s (%s)", job.id, job.filename)
            try:
                result = await collect_import(storage, connectors, job.id)
                await persistence_queue.publish_message(result, job.id)
            except CollectionPaused:
                storage.update_job(job.id, status="paused", current_fund="")
                storage.append_job_log(
                    job.id,
                    "Collecte arrêtée — le traitement reste en pause",
                )
                logger.info("Paused import %s", job.id)
            except CollectionCancelled as exc:
                logger.info("Stopped obsolete import %s: %s", job.id, exc)
            except Exception as exc:
                storage.update_job(
                    job.id,
                    status="failed",
                    error=str(exc),
                    current_fund="",
                )
                storage.append_job_log(
                    job.id,
                    f"Échec de collecte : {type(exc).__name__}: {exc}",
                )

    logger.info("Worker started, consuming RabbitMQ queue %s", settings.rabbitmq_queue)
    recovery = asyncio.create_task(recover_jobs())
    consumer = asyncio.create_task(consume())
    stop_waiter = asyncio.create_task(is_stopping.wait())
    done, _ = await asyncio.wait(
        {consumer, recovery, stop_waiter},
        return_when=asyncio.FIRST_COMPLETED,
    )
    is_stopping.set()
    try:
        for task in done:
            if task is not stop_waiter:
                task.result()
    finally:
        await asyncio.gather(consumer, recovery, return_exceptions=True)
        stop_waiter.cancel()
        await channel.close()
        await persistence_queue.close()
        await job_queue.close()
    logger.info("Worker stopped")


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
