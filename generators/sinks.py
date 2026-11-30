"""Destinos de los eventos de pago y de los archivos de landing.

- ``WebhookSink``: como en producción. El "procesador de pagos" llama al webhook
  de nuestra API (firmado con HMAC) y la API publica en Event Hubs.
- ``EventHubsSink``: publica directo en Event Hubs (atajo para pruebas).
- ``FileSink``: escribe JSONL en landing (local o Volume). Lo usa el backfill
  histórico y el modo Free Edition (sin Event Hubs).

Entrega "al menos una vez": con ``duplicate_rate`` > 0 algunos eventos se
reenvían idénticos (mismo ``event_id``), como hace cualquier procesador real.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import random
from datetime import UTC, datetime
from pathlib import Path

import httpx

from andes_credito.landing import LandingWriter, dumps

log = logging.getLogger(__name__)


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class VolumeWriter:
    """Escribe en un Volume de Unity Catalog desde fuera de Databricks (Codespaces) con el SDK."""

    def __init__(self, root: str):
        from databricks.sdk import WorkspaceClient

        self.root = root.removeprefix("dbfs:").rstrip("/")
        self.w = WorkspaceClient()

    def write_jsonl(self, subdir: str, records, prefix: str = "part", chunk_size: int = 50_000) -> list[str]:
        from andes_credito.landing import chunked

        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        out = []
        for i, batch in enumerate(chunked(records, chunk_size)):
            path = f"{self.root}/{subdir}/{prefix}-{ts}-{i:04d}.jsonl"
            data = ("\n".join(dumps(r) for r in batch) + "\n").encode()
            self.w.files.upload(path, io.BytesIO(data), overwrite=True)
            out.append(path)
        return out

    def write_json(self, subdir: str, name: str, payload: dict) -> str:
        path = f"{self.root}/{subdir}/{name}"
        self.w.files.upload(path, io.BytesIO(dumps(payload).encode()), overwrite=True)
        return path


def make_writer(target: str):
    if target.startswith("dbfs:/Volumes") or target.startswith("/Volumes"):
        if Path(target).exists():  # dentro de Databricks el Volume está montado
            return LandingWriter(target)
        return VolumeWriter(target)
    return LandingWriter(target)


class FileSink:
    def __init__(self, target: str, subdir: str = "payments/live"):
        self.writer = make_writer(target)
        self.subdir = subdir
        self.buffer: list[dict] = []

    def send(self, event: dict) -> None:
        self.buffer.append(event)

    def flush(self) -> int:
        n = len(self.buffer)
        if n:
            self.writer.write_jsonl(self.subdir, self.buffer, prefix="payments")
        self.buffer = []
        return n


class WebhookSink:
    def __init__(self, api_url: str, secret: str):
        self.http = httpx.Client(base_url=api_url, timeout=10.0)
        self.secret = secret
        self.sent = 0
        self.failed: list[dict] = []

    def send(self, event: dict) -> None:
        body = json.dumps(event, sort_keys=True).encode()
        try:
            r = self.http.post("/webhooks/pagos", content=body,
                               headers={"Content-Type": "application/json", "X-Andes-Signature": sign(self.secret, body)})
            r.raise_for_status()
            self.sent += 1
        except httpx.HTTPError as exc:
            log.warning("webhook falló (%s), se reintenta en el próximo tick", exc)
            self.failed.append(event)

    def flush(self) -> int:
        retry, self.failed = self.failed, []
        for e in retry:
            self.send(e)
        n, self.sent = self.sent, 0
        return n


class EventHubsSink:
    def __init__(self, conn_str: str, hub: str):
        from azure.eventhub import EventData, EventHubProducerClient

        self._EventData = EventData
        self.producer = EventHubProducerClient.from_connection_string(conn_str, eventhub_name=hub)
        self.buffer: list[dict] = []

    def send(self, event: dict) -> None:
        self.buffer.append(event)

    def flush(self) -> int:
        n = len(self.buffer)
        if not n:
            return 0
        batch = self.producer.create_batch()
        for e in self.buffer:
            data = self._EventData(json.dumps(e, sort_keys=True))
            try:
                batch.add(data)
            except ValueError:
                self.producer.send_batch(batch)
                batch = self.producer.create_batch()
                batch.add(data)
        self.producer.send_batch(batch)
        self.buffer = []
        return n


class DuplicatingSink:
    """Envuelve un sink y reenvía una fracción de eventos (entrega al menos una vez)."""

    def __init__(self, inner, duplicate_rate: float, rng: random.Random):
        self.inner = inner
        self.rate = duplicate_rate
        self.rng = rng
        self.duplicates = 0

    def send(self, event: dict) -> None:
        self.inner.send(event)
        if self.rng.random() < self.rate:
            self.inner.send(dict(event))
            self.duplicates += 1

    def flush(self) -> int:
        return self.inner.flush()


def build_payment_sink(kind: str, cfg, rng: random.Random, duplicate_rate: float):
    if kind == "webhook":
        inner = WebhookSink(cfg.api_url, cfg.webhook_secret)
    elif kind == "eventhubs":
        if not cfg.eventhub_conn:
            raise SystemExit("PAYMENTS_SINK=eventhubs requiere EVENTHUB_CONNECTION_STRING")
        inner = EventHubsSink(cfg.eventhub_conn, cfg.eventhub_name)
    elif kind == "files":
        inner = FileSink(cfg.landing_target)
    else:
        raise SystemExit(f"PAYMENTS_SINK desconocido: {kind}")
    return DuplicatingSink(inner, duplicate_rate, rng)
