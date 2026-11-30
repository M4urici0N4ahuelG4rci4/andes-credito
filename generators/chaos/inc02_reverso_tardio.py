"""Incidente #2 — Pagos revertidos que llegan 3 días después.

Toma N pagos aprobados hace ~3 días y emite su ``payment.reversed`` AHORA (con
event_ts = aprobación + 3 días). Actualiza el core (la cuota vuelve a PENDIENTE).
Si el snapshot no se recalcula hacia atrás, esos clientes figuran al día.

    python -m generators.chaos.inc02_reverso_tardio [--n 60]
"""

import argparse
import random
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import dict_row

from generators.chaos.common import open_ticket
from generators.config import CONFIG
from generators.model import make_event
from generators.sinks import build_payment_sink

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    a = ap.parse_args()
    rng = random.Random()
    now = datetime.now(UTC)
    sink = build_payment_sink(CONFIG.payments_sink, CONFIG, rng, 0.0)
    with psycopg.connect(CONFIG.pg_dsn) as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT * FROM sim.payment_plan
                       WHERE pay_done AND reverse_ts IS NULL AND planned_ts BETWEEN %s AND %s
                       ORDER BY random() LIMIT %s""", (now - timedelta(days=5), now - timedelta(days=3), a.n))
        rows = cur.fetchall()
        for p in rows:
            rev_ts = p["planned_ts"] + timedelta(days=3)
            base = {"loan_id": p["loan_id"], "installment_id": p["installment_id"], "client_id": p["client_id"],
                    "currency": "ARS"}
            ev = make_event(base, f"P{p['installment_id']}", "payment.reversed", rev_ts, p["amount"], p["pay_channel"],
                            p["bank"], "CONTRACARGO_TARDIO", rng)
            ev["sent_at"] = now.isoformat()
            sink.send(ev)
            conn.execute("UPDATE sim.payment_plan SET reverse_ts = %s, reverse_done = true WHERE installment_id = %s",
                         (rev_ts, p["installment_id"]))
            conn.execute("UPDATE core.installments SET paid_amount = 0, status = 'PENDIENTE', paid_at = NULL "
                         "WHERE installment_id = %s", (p["installment_id"],))
        conn.commit()
    print(f"enviados {sink.flush()} reversos tardíos")
    open_ticket("Cobranzas", "MEDIA", "Clientes que figuran al día pero el banco nos debitó el reverso",
                "El banco nos informó contracargos de la semana pasada. En la lista de cobranza esos clientes no "
                "aparecen y en el tablero figuran al día.", incident="2")
