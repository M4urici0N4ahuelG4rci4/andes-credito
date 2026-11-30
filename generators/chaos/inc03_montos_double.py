"""Incidente #3 — Montos guardados como double.

Demostración reproducible de por qué no se usa float para plata: suma los pagos
del export histórico como float (así lo hacía la primera versión del pipeline,
con schema inference → DOUBLE) y como Decimal, y compara contra el core.

    python -m generators.chaos.inc03_montos_double
"""

import json
from decimal import Decimal
from pathlib import Path

import psycopg

from generators.chaos.common import open_ticket
from generators.config import CONFIG

if __name__ == "__main__":
    files = list(Path(CONFIG.landing_target, "payments").rglob("*.jsonl"))
    seen, f_sum, d_sum = set(), 0.0, Decimal("0")
    approved: dict[str, tuple] = {}
    for f in files:
        for line in f.open(encoding="utf-8"):
            e = json.loads(line)
            if e["event_id"] in seen:
                continue
            seen.add(e["event_id"])
            if e["event_type"] == "payment.approved":
                approved[e["payment_id"]] = (float(e["amount"]), Decimal(e["amount"]))
            elif e["event_type"] == "payment.reversed":
                approved.pop(e["payment_id"], None)
    for fl, dc in approved.values():
        f_sum += fl
        d_sum += dc
    with psycopg.connect(CONFIG.pg_dsn) as conn:
        core = conn.execute("SELECT sum(paid_amount) FROM core.installments").fetchone()[0]
    print(f"pagos netos: {len(approved)}")
    print(f"core (NUMERIC)   : {core}")
    print(f"lakehouse Decimal: {d_sum}")
    print(f"lakehouse float  : {f_sum:.6f}  (diferencia vs Decimal: {f_sum - float(d_sum):+.6f})")
    print("La diferencia en float es chica pero NO es cero: contabilidad concilia al centavo.")
    open_ticket("Contabilidad", "MEDIA", "La cobranza del mes no cierra con el core por centavos",
                "En la conciliación mensual el total cobrado según el tablero difiere del core por $0,03.", incident="3")
