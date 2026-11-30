"""Escritura en la zona landing (Volume de Unity Catalog o carpeta local).

En Databricks los Volumes se ven como un filesystem en ``/Volumes/...``, así que
el mismo código escribe en local (tests, Codespaces) y en el workspace.

Los montos se serializan como STRING (``"1234.50"``) para que nunca pasen por
float en el camino (incidente #3).
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterable, Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path


def _default(o: object) -> object:
    if isinstance(o, Decimal):
        return format(o, "f")
    if isinstance(o, datetime):
        if o.tzinfo is None:
            o = o.replace(tzinfo=UTC)
        return o.astimezone(UTC).isoformat()
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, uuid.UUID):
        return str(o)
    raise TypeError(f"No serializable: {type(o)}")


def dumps(record: dict) -> str:
    return json.dumps(record, default=_default, ensure_ascii=False, sort_keys=True)


def chunked(items: Iterable[dict], size: int) -> Iterator[list[dict]]:
    batch: list[dict] = []
    for it in items:
        batch.append(it)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


class LandingWriter:
    """Escribe archivos JSONL de forma atómica (tmp + rename) para que Auto Loader
    nunca lea un archivo a medio escribir."""

    def __init__(self, root: str | os.PathLike):
        self.root = Path(root)

    def write_jsonl(self, subdir: str, records: Iterable[dict], prefix: str = "part", chunk_size: int = 50_000) -> list[Path]:
        target = self.root / subdir
        target.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        written: list[Path] = []
        for i, batch in enumerate(chunked(records, chunk_size)):
            name = f"{prefix}-{ts}-{i:04d}-{uuid.uuid4().hex[:6]}.jsonl"
            tmp = target / f".{name}.tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                for rec in batch:
                    fh.write(dumps(rec) + "\n")
            final = target / name
            os.replace(tmp, final)
            written.append(final)
        return written

    def write_json(self, subdir: str, name: str, payload: dict) -> Path:
        target = self.root / subdir
        target.mkdir(parents=True, exist_ok=True)
        tmp = target / f".{name}.tmp"
        tmp.write_text(dumps(payload), encoding="utf-8")
        final = target / name
        os.replace(tmp, final)
        return final


class StateStore:
    """Guarda watermarks/cursores de ingesta como JSON en ``<root>/_state``."""

    def __init__(self, root: str | os.PathLike, name: str):
        self.path = Path(root) / "_state" / f"{name}.json"

    def load(self) -> dict:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, default=_default, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)
