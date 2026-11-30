"""Publicación de eventos de pago en Event Hubs (o archivo local si no hay EH)."""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger(__name__)


class EventPublisher:
    def __init__(self, conn_str: str | None, hub: str, local_dir: str):
        self._lock = threading.Lock()
        self.local_dir = Path(local_dir)
        self.producer = None
        if conn_str:
            from azure.eventhub import EventHubProducerClient

            self.producer = EventHubProducerClient.from_connection_string(conn_str, eventhub_name=hub)
            log.info("publicando eventos en Event Hubs '%s'", hub)
        else:
            log.warning("EVENTHUB_CONNECTION_STRING no configurado: eventos a %s", self.local_dir)

    def publish(self, event: dict) -> None:
        payload = json.dumps(event, sort_keys=True)
        if self.producer is not None:
            from azure.eventhub import EventData

            batch = self.producer.create_batch(partition_key=str(event.get("loan_id")))
            batch.add(EventData(payload))
            self.producer.send_batch(batch)
            return
        with self._lock:
            self.local_dir.mkdir(parents=True, exist_ok=True)
            day = datetime.now(UTC).strftime("%Y%m%d")
            with open(self.local_dir / f"pagos-{day}-{os.getpid()}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(payload + "\n")
