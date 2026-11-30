"""Carga histórica: simula AndesCrédito desde SIM_START_DATE hasta hoy.

    python -m generators.seed --reset

Escribe:
- Postgres: core (clientes, solicitudes, préstamos, cuotas), cobranzas (gestiones)
  y sim (plan de pagos futuro, que después ejecuta ``generators.live``).
- Landing ``payments/backfill/``: el histórico de eventos del procesador de pagos
  (el procesador lo entrega como export de archivos; lo nuevo llega por webhook).
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import UTC, datetime, timedelta

import psycopg

from generators.config import CONFIG
from generators.db import apply_schema, copy_rows, set_state
from generators.escenario import historia, sellar, sortear, usar_revelado
from generators.model import (
    AR_OFFSET,
    COLLECTORS,
    Batch,
    Simulator,
    apply_plan_to_installment,
    ar_ts,
    monthly_originations,
    payment_events,
)
from generators.sinks import make_writer

log = logging.getLogger("seed")

TEAMS = ["Temprana (1-30)", "Media (31-90)", "Tardía (90+)"]


def simulate(now: datetime, scale: float, seed: int, escenario=None) -> tuple[Simulator, Batch]:
    sim = Simulator(seed, escenario=escenario)
    batch = Batch()
    d = CONFIG.start_date
    today = (now - AR_OFFSET).date()
    while d <= today:
        per_day = monthly_originations(d.replace(day=1), scale) / 30
        n = int(per_day) + (1 if sim.rng.random() < per_day - int(per_day) else 0)
        for _ in range(n):
            ts = ar_ts(d, 8 + sim.rng.random() * 13)
            if ts <= now:
                sim.originate(ts, batch)
        d += timedelta(days=1)
    return sim, batch


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="borra y recrea los esquemas core/cobranzas/buro/sim")
    ap.add_argument("--scale", type=float, default=CONFIG.scale)
    ap.add_argument("--duplicate-rate", type=float, default=0.01, help="duplicados naturales en el export histórico")
    ap.add_argument("--now", help="fecha/hora de corte ISO (default: ahora)")
    ap.add_argument("--escenario", choices=["historia", "ciego", "revelado"], default="historia",
                    help="historia = causas conocidas; ciego = se sortean en secreto y se sellan; revelado = el "
                         "escenario ciego ya publicado (docs/casos/escenario_revelado.json), para recrear los mismos datos")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    now = datetime.fromisoformat(args.now) if args.now else datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    t0 = time.time()
    if args.escenario == "ciego":
        esc = sortear()
        log.info("escenario CIEGO sorteado y sellado: sha256=%s (detalle en data/, no mirar hasta el final)", sellar(esc))
        seed = esc.semilla % (2**31)
    elif args.escenario == "revelado":
        esc = usar_revelado()
        log.info("escenario revelado: sha256=%s (mismos datos que el análisis publicado)", esc.sello())
        seed = esc.semilla % (2**31)
    else:
        esc, seed = historia(), CONFIG.seed
    sim, batch = simulate(now, args.scale, seed, esc)
    log.info("simulados %s préstamos, %s cuotas en %.1fs", len(batch.loans), len(batch.installments), time.time() - t0)

    # Estado del core a "now" + eventos históricos del procesador
    inst_by_id = {i["installment_id"]: i for i in batch.installments}
    events: list[dict] = []
    for p in batch.plan:
        apply_plan_to_installment(inst_by_id[p["installment_id"]], p, now)
        for e in payment_events(p, now, sim.rng):
            events.append(e)
            if sim.rng.random() < args.duplicate_rate:
                events.append(dict(e))
    events.sort(key=lambda e: e["sent_at"])

    # Préstamos con todas las cuotas pagas → CANCELADO (con updated_at = último pago)
    all_paid: dict[int, bool] = {}
    last_paid: dict[int, datetime] = {}
    for i in batch.installments:
        lid = i["loan_id"]
        all_paid[lid] = all_paid.get(lid, True) and i["status"] == "PAGADA"
        if i["paid_at"] is not None and (lid not in last_paid or i["paid_at"] > last_paid[lid]):
            last_paid[lid] = i["paid_at"]
    for loan in batch.loans:
        if all_paid.get(loan["loan_id"]):
            loan["status"] = "CANCELADO"
            loan["updated_at"] = max(last_paid[loan["loan_id"]], loan["updated_at"])

    # Gestiones de cobranza
    plan_by_loan: dict[int, list[dict]] = {}
    for p in batch.plan:
        plan_by_loan.setdefault(p["loan_id"], []).append(p)
    for lp in plan_by_loan.values():
        batch.actions.extend(sim.collection_actions(lp, now))
    log.info("eventos de pago: %s, gestiones: %s", len(events), len(batch.actions))

    with psycopg.connect(CONFIG.pg_dsn, autocommit=False) as conn:
        if args.reset:
            conn.execute("DROP SCHEMA IF EXISTS core, cobranzas, buro, sim CASCADE")
        apply_schema(conn)
        conn.execute("TRUNCATE core.installments, core.loans, core.applications, core.clients, core.deleted_records, "
                     "cobranzas.actions, cobranzas.collectors, sim.payment_plan, sim.state, buro.query_log CASCADE")
        for i in range(1, COLLECTORS + 1):
            conn.execute("INSERT INTO cobranzas.collectors VALUES (%s, %s, %s)",
                         (i, sim.fake.name(), TEAMS[(i - 1) % len(TEAMS)]))
        for table, rows in [("core.clients", batch.clients), ("core.applications", batch.applications),
                            ("core.loans", batch.loans), ("core.installments", batch.installments),
                            ("sim.payment_plan", batch.plan), ("cobranzas.actions", batch.actions)]:
            log.info("COPY %s: %s filas", table, copy_rows(conn, table, rows))
        set_state(conn, "last_tick", now.isoformat())
        set_state(conn, "chaos.duplicate_rate", "0.02")
        set_state(conn, "escenario", esc.modo)
        conn.commit()

    writer = make_writer(CONFIG.landing_target)
    files = writer.write_jsonl("payments/backfill", events, prefix="payments-export", chunk_size=100_000)
    log.info("backfill de pagos: %s archivos en %s/payments/backfill (%.1fs total)", len(files), CONFIG.landing_target,
             time.time() - t0)


if __name__ == "__main__":
    main()
