from __future__ import annotations

import json

import aio_pika
from aio_pika.abc import AbstractRobustConnection
from aio_pika.abc import AbstractChannel, AbstractQueue
from pydantic import BaseModel


class JobQueue:
    delivery_limit = 5

    def __init__(self, url: str, queue_name: str) -> None:
        self.url = url
        self.queue_name = queue_name
        self._connection: AbstractRobustConnection | None = None

    async def connect(self) -> AbstractRobustConnection:
        if self._connection is None or self._connection.is_closed:
            self._connection = await aio_pika.connect_robust(self.url)
        return self._connection

    async def publish(self, job_id: str) -> None:
        await self.publish_message({"version": 1, "kind": "scrape.requested", "job_id": job_id}, job_id)

    async def publish_message(
        self,
        payload: BaseModel | dict,
        message_id: str,
    ) -> None:
        connection = await self.connect()
        channel = await connection.channel(publisher_confirms=True)
        try:
            await self.declare(channel)
            body = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
            await channel.default_exchange.publish(
                aio_pika.Message(
                    body=json.dumps(body, ensure_ascii=False).encode(),
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    message_id=message_id,
                ),
                routing_key=self.queue_name,
                mandatory=True,
            )
        finally:
            await channel.close()

    async def declare(self, channel: AbstractChannel) -> AbstractQueue:
        dead_letter_queue = f"{self.queue_name}.dead"
        await channel.declare_queue(dead_letter_queue, durable=True)
        return await channel.declare_queue(
            self.queue_name,
            durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-delivery-limit": self.delivery_limit,
                "x-dead-letter-exchange": "",
                "x-dead-letter-routing-key": dead_letter_queue,
            },
        )

    async def close(self) -> None:
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()
