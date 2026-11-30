"""Simulación en vivo: cada ``--interval`` segundos avanza la empresa hasta "ahora".

    python -m generators.live --interval 300

En cada tick:
1. Nuevas solicitudes y préstamos (según el ritmo mensual de originación).
2. Ejecuta el plan de pagos vencido: débitos rechazados, pagos aprobados y
   reversos → eventos al procesador (webhook / Event Hubs / archivos) y
   actualización del core.
3. Gestiones de cobranza sobre préstamos con cuotas vencidas.
4. Algunos clientes actualizan sus datos (para que el CDC tenga updates).
"""

from __future__ import annotations

import argparse
import logging
import random
import time
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import dict_row

from generators.config import CONFIG
from generators.db import copy_rows, get_state, set_state
from generators.escenario import cargar
from generators.model import AR_OFFSET, Batch, Ids, Simulator, make_event, monthly_originations
from generators.sinks import build_payment_sink

log = logging.getLogger("live")


def load_simulator(conn: psycopg.Connection, seed: int) -> Simulator:
    row = conn.execute(
        "SELECT (SELECT coalesce(max(client_id), 100000) FROM core.clients),"
        " (SELECT coalesce(max(application_id), 500000) FROM core.applications),"
        " (SELECT coalesce(max(loan_id), 900000) FROM core.loans),"
        " (SELECT greatest(coalesce(max(installment_id), 10000000), (SELECT coalesce(max(installment_id), 0) FROM sim.payment_plan)) FROM core.installments),"
        " (SELECT coalesce(max(action_id), 1) FROM cobranzas.actions)"
    ).fetchone()
    ids = Ids(*row)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM core.clients ORDER BY random() LIMIT 5000")
        clients = cur.fetchall()
    sim = Simulator(seed, ids=ids, existing_clients=clients, escenario=cargar(get_state(conn, "escenario", "historia")))
    # Evita colisiones de DNI con clientes que no están en la muestra
    sim._dnis |= {r[0] for r in conn.execute("SELECT dni FROM core.clients").fetchall()}
    return sim


def originate(conn, sim: Simulator, last: datetime, now: datetime, scale: float) -> int:
    days = (now - last).total_seconds() / 86400
    rate = monthly_originations((now - AR_OFFSET).date().replace(day=1), scale) / 30
    expected = rate * days
    # Solo en horario comercial (8 a 21 hs AR) se originan préstamos
    hour = (now - AR_OFFSET).hour
    if not 8 <= hour <= 21:
        return 0
    n = int(expected * 24 / 13) + (1 if sim.rng.random() < (expected * 24 / 13) % 1 else 0)
    batch = Batch()
    for _ in range(n):
        ts = last + (now - last) * sim.rng.random()
        sim.originate(ts, batch)
    for table, rows in [("core.clients", batch.clients), ("core.applications", batch.applications),
                        ("core.loans", batch.loans), ("core.installments", batch.installments),
                        ("sim.payment_plan", batch.plan)]:
        for r in rows:
            if "updated_at" in r:
                r["updated_at"] = now  # updated_at = momento del commit (si no, el CDC por watermark se los pierde)
        copy_rows(conn, table, rows)
    return len(batch.loans)


def execute_plan(conn, sink, now: datetime, rng: random.Random) -> dict:
    stats = {"rechazados": 0, "aprobados": 0, "revertidos": 0}
    base_cols = "installment_id, loan_id, client_id, amount, bank, attempt_ts, attempt_reason, planned_ts, pay_channel, reverse_ts"
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(f"SELECT {base_cols} FROM sim.payment_plan WHERE NOT attempt_done AND attempt_ts <= %s", (now,))
        for p in cur.fetchall():
            sink.send(make_event(_base(p), f"P{p['installment_id']}A", "payment.rejected", p["attempt_ts"], p["amount"],
                                 "DEBITO_AUTOMATICO", p["bank"], p["attempt_reason"], rng))
            conn.execute("UPDATE sim.payment_plan SET attempt_done = true WHERE installment_id = %s", (p["installment_id"],))
            stats["rechazados"] += 1

        cur.execute(f"SELECT {base_cols} FROM sim.payment_plan WHERE NOT pay_done AND planned_ts <= %s", (now,))
        for p in cur.fetchall():
            sink.send(make_event(_base(p), f"P{p['installment_id']}", "payment.approved", p["planned_ts"], p["amount"],
                                 p["pay_channel"], p["bank"], None, rng))
            conn.execute("UPDATE core.installments SET paid_amount = total_amount, status = 'PAGADA', paid_at = %s "
                         "WHERE installment_id = %s", (p["planned_ts"], p["installment_id"]))
            conn.execute("UPDATE sim.payment_plan SET pay_done = true WHERE installment_id = %s", (p["installment_id"],))
            stats["aprobados"] += 1

        cur.execute(f"SELECT {base_cols} FROM sim.payment_plan WHERE pay_done AND NOT reverse_done AND reverse_ts <= %s",
                    (now,))
        for p in cur.fetchall():
            sink.send(make_event(_base(p), f"P{p['installment_id']}", "payment.reversed", p["reverse_ts"], p["amount"],
                                 p["pay_channel"], p["bank"], "DEBITO_DESCONOCIDO_POR_CLIENTE", rng))
            conn.execute("UPDATE core.installments SET paid_amount = 0, status = 'PENDIENTE', paid_at = NULL "
                         "WHERE installment_id = %s", (p["installment_id"],))
            conn.execute("UPDATE sim.payment_plan SET reverse_done = true WHERE installment_id = %s", (p["installment_id"],))
            stats["revertidos"] += 1

    # Préstamos que quedaron totalmente pagos
    conn.execute("""
        UPDATE core.loans l SET status = 'CANCELADO'
        WHERE l.status = 'ACTIVO'
          AND NOT EXISTS (SELECT 1 FROM core.installments i WHERE i.loan_id = l.loan_id AND i.status <> 'PAGADA')
    """)
    stats["enviados"] = sink.flush()
    return stats


def _base(p: dict) -> dict:
    return {"loan_id": p["loan_id"], "installment_id": p["installment_id"], "client_id": p["client_id"], "currency": "ARS"}


def collections(conn, sim: Simulator, now: datetime, max_actions: int = 400) -> int:
    today = (now - AR_OFFSET).date()
    hour = (now - AR_OFFSET).hour
    if not 9 <= hour <= 19:
        return 0
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            WITH overdue AS (
                SELECT i.loan_id, l.client_id, sum(i.total_amount) AS amount_due
                FROM core.installments i JOIN core.loans l USING (loan_id)
                WHERE i.status = 'PENDIENTE' AND i.due_date < %s - 3 AND i.due_date > %s - 150
                GROUP BY i.loan_id, l.client_id
            ), last_action AS (
                SELECT loan_id, max(action_ts) AS last_ts FROM cobranzas.actions GROUP BY loan_id
            )
            SELECT o.*, (SELECT min(planned_ts) FROM sim.payment_plan p
                         WHERE p.loan_id = o.loan_id AND NOT p.pay_done AND p.planned_ts IS NOT NULL) AS next_pay
            FROM overdue o LEFT JOIN last_action a USING (loan_id)
            WHERE a.last_ts IS NULL OR a.last_ts < %s
            ORDER BY random() LIMIT %s
        """, (today, today, now - timedelta(days=4), max_actions))
        rows = cur.fetchall()
    actions = [sim.make_action(r, now - timedelta(minutes=sim.rng.randint(0, 50)), r["next_pay"], r["amount_due"])
               for r in rows]
    for a in actions:
        a["updated_at"] = now  # la gestión se registra en el sistema después de la llamada
    copy_rows(conn, "cobranzas.actions", actions)
    return len(actions)


def client_updates(conn, sim: Simulator) -> int:
    n = sim.rng.randint(0, 15)
    ids = conn.execute("SELECT client_id FROM core.clients ORDER BY random() LIMIT %s", (n,)).fetchall()
    for (cid,) in ids:
        conn.execute("UPDATE core.clients SET phone = %s WHERE client_id = %s",
                     (f"+54 9 11 {sim.rng.randint(2000, 6999)}-{sim.rng.randint(1000, 9999)}", cid))
    return len(ids)


def tick(scale: float, sink_kind: str) -> dict:
    now = datetime.now(UTC)
    with psycopg.connect(CONFIG.pg_dsn) as conn:
        last = datetime.fromisoformat(get_state(conn, "last_tick", (now - timedelta(minutes=5)).isoformat()))
        dup = float(get_state(conn, "chaos.duplicate_rate", "0.02"))
        sim = load_simulator(conn, int(now.timestamp()))
        sink = build_payment_sink(sink_kind, CONFIG, sim.rng, dup)
        stats = {"nuevos_prestamos": originate(conn, sim, last, now, scale)}
        stats.update(execute_plan(conn, sink, now, sim.rng))
        stats["duplicados_enviados"] = sink.duplicates
        stats["gestiones"] = collections(conn, sim, now)
        stats["clientes_actualizados"] = client_updates(conn, sim)
        set_state(conn, "last_tick", now.isoformat())
        conn.commit()
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=300, help="segundos entre ticks")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--scale", type=float, default=CONFIG.scale)
    ap.add_argument("--sink", default=CONFIG.payments_sink, choices=["webhook", "eventhubs", "files"])
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    while True:
        try:
            log.info("tick: %s", tick(args.scale, args.sink))
        except Exception:  # el simulador no se cae por un error transitorio
            log.exception("tick falló")
            if args.once:
                raise
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
