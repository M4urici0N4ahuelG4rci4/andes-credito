"""Abre / actualiza / cierra tickets de negocio (llegan a ops.tickets vía el pipeline).

    python scripts/ticket.py open --area Directorio --priority ALTA --title "..." --description "..." [--incident 6]
    python scripts/ticket.py close TCK-... --resolution "..."
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from generators.sinks import make_writer  # noqa: E402


def write(event: dict) -> None:
    writer = make_writer(os.getenv("LANDING_TARGET", "./data/landing"))
    writer.write_json("ops/tickets", f"{event['ticket_id']}-{event['status']}-{uuid.uuid4().hex[:6]}.json", event)


def open_ticket(area: str, priority: str, title: str, description: str, opened_by: str = "",
                incident: str | None = None) -> str:
    tid = f"TCK-{datetime.now(UTC).strftime('%Y%m%d')}-{uuid.uuid4().hex[:4].upper()}"
    write({"ticket_id": tid, "opened_by": opened_by or f"{area.lower()}@andescredito.com.ar", "area": area,
           "priority": priority, "title": title, "description": description, "status": "ABIERTO",
           "related_incident": incident, "resolution": None, "event_ts": datetime.now(UTC)})
    print(f"ticket abierto: {tid}")
    return tid


def update_ticket(tid: str, status: str, resolution: str | None) -> None:
    write({"ticket_id": tid, "status": status, "resolution": resolution, "event_ts": datetime.now(UTC)})
    print(f"ticket {tid} → {status}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open")
    o.add_argument("--area", required=True)
    o.add_argument("--priority", default="MEDIA", choices=["BAJA", "MEDIA", "ALTA", "URGENTE"])
    o.add_argument("--title", required=True)
    o.add_argument("--description", default="")
    o.add_argument("--incident")
    for name, status in [("progress", "EN_CURSO"), ("close", "RESUELTO")]:
        p = sub.add_parser(name)
        p.add_argument("ticket_id")
        p.add_argument("--resolution")
        p.set_defaults(status=status)
    a = ap.parse_args()
    if a.cmd == "open":
        open_ticket(a.area, a.priority, a.title, a.description, incident=a.incident)
    else:
        update_ticket(a.ticket_id, a.status, a.resolution)
