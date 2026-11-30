"""Incidente #5 — El core borra (hard delete) préstamos anulados.

Anula N préstamos recientes con DELETE (en cascada las cuotas). Sin el outbox
de borrados, la extracción por updated_at nunca se entera y quedan "préstamos
fantasma" en silver/gold. Con --no-outbox se simula el core viejo (sin trigger).

    python -m generators.chaos.inc05_hard_delete [--n 15] [--no-outbox]
"""

import argparse

import psycopg

from generators.chaos.common import open_ticket
from generators.config import CONFIG

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=15)
    ap.add_argument("--no-outbox", action="store_true", help="desactiva el trigger durante el borrado (core viejo)")
    a = ap.parse_args()
    with psycopg.connect(CONFIG.pg_dsn) as conn:
        ids = [r[0] for r in conn.execute(
            "SELECT loan_id FROM core.loans WHERE disbursed_at >= current_date - 20 ORDER BY random() LIMIT %s",
            (a.n,)).fetchall()]
        if a.no_outbox:
            conn.execute("ALTER TABLE core.loans DISABLE TRIGGER trg_log_delete")
            conn.execute("ALTER TABLE core.installments DISABLE TRIGGER trg_log_delete")
        conn.execute("DELETE FROM sim.payment_plan WHERE loan_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM core.loans WHERE loan_id = ANY(%s)", (ids,))
        if a.no_outbox:
            conn.execute("ALTER TABLE core.loans ENABLE TRIGGER trg_log_delete")
            conn.execute("ALTER TABLE core.installments ENABLE TRIGGER trg_log_delete")
        conn.commit()
    print(f"anulados (DELETE) {len(ids)} préstamos: {ids}")
    open_ticket("Operaciones", "MEDIA", "Préstamos anulados siguen apareciendo en la cartera",
                f"Anulamos {len(ids)} préstamos por error de originación y siguen figurando en el tablero y en la "
                "lista de cobranza.", incident="5")
