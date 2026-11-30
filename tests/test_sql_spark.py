"""Tests de la lógica SQL con Spark local.

Ejecutan EXACTAMENTE el SQL versionado del repo (pipeline de pagos, snapshot de
cartera y función de probabilidad) sobre datos chicos armados a mano, y
comparan contra las reglas de ``andes_credito.rules``.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from andes_credito import rules, sqlfile

pytestmark = pytest.mark.spark
ROOT = Path(__file__).resolve().parents[1]


def mv_select(path: Path, name: str) -> str:
    """Saca el SELECT de un `CREATE OR REFRESH MATERIALIZED VIEW <name> ... AS SELECT ...;`."""
    text = path.read_text(encoding="utf-8")
    stmt = next(s for s in sqlfile.split_statements(text) if f"MATERIALIZED VIEW {name}" in s)
    return stmt[re.search(r"\nAS\n", stmt).end():]


def ts(s):
    return datetime.fromisoformat(s)


@pytest.fixture(scope="module")
def events(spark):
    E = "event_id STRING, payment_id STRING, event_type STRING, loan_id BIGINT, installment_id BIGINT, " \
        "client_id BIGINT, amount DECIMAL(18,2), channel STRING, bank STRING, reason STRING, event_ts TIMESTAMP, " \
        "_ingested_at TIMESTAMP"
    rows = [
        # pago normal, entregado 3 veces (webhook reenviado) → debe contar UNA vez
        ("e1", "P1", "payment.approved", 1, 11, 100, Decimal("1000.00"), "DEBITO_AUTOMATICO", "B", None, ts("2026-03-01T10:00:00"), ts("2026-03-01T10:01:00")),
        ("e1", "P1", "payment.approved", 1, 11, 100, Decimal("1000.00"), "DEBITO_AUTOMATICO", "B", None, ts("2026-03-01T10:00:00"), ts("2026-03-01T10:05:00")),
        ("e1", "P1", "payment.approved", 1, 11, 100, Decimal("1000.00"), "DEBITO_AUTOMATICO", "B", None, ts("2026-03-01T10:00:00"), ts("2026-03-01T11:00:00")),
        # pago aprobado y revertido 3 días después (llega tarde)
        ("e2", "P2", "payment.approved", 2, 21, 200, Decimal("500.00"), "TRANSFERENCIA", "B", None, ts("2026-03-01T15:00:00"), ts("2026-03-01T15:00:00")),
        ("e3", "P2", "payment.reversed", 2, 21, 200, Decimal("500.00"), "TRANSFERENCIA", "B", "CONTRACARGO", ts("2026-03-04T15:00:00"), ts("2026-03-07T09:00:00")),
        # débito rechazado
        ("e4", "P3A", "payment.rejected", 3, 31, 300, Decimal("700.00"), "DEBITO_AUTOMATICO", "B", "ERROR_ARCHIVO_DEBITO", ts("2026-03-01T06:00:00"), ts("2026-03-01T06:00:00")),
    ]
    spark.createDataFrame(rows, E).createOrReplaceTempView("payment_events")
    return spark.sql(mv_select(ROOT / "src/pipelines/transformations/silver/payments.sql", "silver.payments"))


def test_pagos_idempotentes(events):
    by_id = {r.payment_id: r for r in events.collect()}
    assert set(by_id) == {"P1", "P2", "P3A"}
    assert by_id["P1"].status == "APROBADO"
    assert by_id["P1"].amount == Decimal("1000.00")
    assert by_id["P1"].duplicate_deliveries == 2
    assert by_id["P2"].status == "REVERTIDO" and by_id["P2"].reversed_at == ts("2026-03-04T15:00:00")
    assert by_id["P3A"].status == "RECHAZADO" and by_id["P3A"].rejection_reason == "ERROR_ARCHIVO_DEBITO"


@pytest.fixture(scope="module")
def snapshot_db(spark, events):
    for db in ("silver", "gold"):
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {db}")
    events.write.mode("overwrite").saveAsTable("silver.payments")
    dim = [
        # loan, client, principal, disbursed, channel, bank, policy, ...
        (1, 100, Decimal("2000.00"), date(2026, 1, 31)),
        (2, 200, Decimal("1000.00"), date(2026, 1, 31)),
        (3, 300, Decimal("1400.00"), date(2026, 1, 31)),
    ]
    spark.createDataFrame(
        [(lid, c, p, d, date(d.year, d.month, 1), "DEBITO_AUTOMATICO", "B", "v1", "APP", "3. 600-659", "1. <300k",
          "MONOTRIBUTISTA", "COMERCIO", "CABA") for lid, c, p, d in dim],
        "loan_id BIGINT, client_id BIGINT, principal DECIMAL(18,2), disbursed_at DATE, cosecha DATE, "
        "collection_channel STRING, bank STRING, policy_version STRING, origin_channel STRING, score_band STRING, "
        "amount_band STRING, segment STRING, activity STRING, province STRING",
    ).write.mode("overwrite").saveAsTable("gold.dim_prestamos")
    inst = [
        # cada préstamo: 2 cuotas (28/02 y 31/03). Solo la 1ra de cada uno tiene evento de pago.
        (11, 1, date(2026, 2, 28), Decimal("950.00"), Decimal("1000.00")),
        (12, 1, date(2026, 3, 31), Decimal("1050.00"), Decimal("1100.00")),
        (21, 2, date(2026, 2, 28), Decimal("480.00"), Decimal("500.00")),
        (22, 2, date(2026, 3, 31), Decimal("520.00"), Decimal("540.00")),
        (31, 3, date(2026, 2, 28), Decimal("680.00"), Decimal("700.00")),
        (32, 3, date(2026, 3, 31), Decimal("720.00"), Decimal("750.00")),
    ]
    spark.createDataFrame(inst, "installment_id BIGINT, loan_id BIGINT, due_date DATE, principal_amount DECIMAL(18,2), "
                                "total_amount DECIMAL(18,2)").write.mode("overwrite").saveAsTable("silver.installments")
    sql = sqlfile.render((ROOT / "src/sql/snapshot/portfolio_snapshot.sql").read_text(encoding="utf-8"),
                         {"catalog": "spark_catalog", "start_date": "2026-03-01", "end_date": "2026-04-15"})
    return {(r.snapshot_date, r.loan_id): r for r in spark.sql(sql).collect()}


def test_snapshot_reconstruye_el_pasado_con_reversos(snapshot_db):
    s = snapshot_db
    # Préstamo 2: pagó el 01/03 (al día), el reverso del 04/03 lo deja con la cuota de febrero impaga.
    assert s[(date(2026, 3, 2), 2)].dpd == 0
    assert s[(date(2026, 3, 3), 2)].dpd == 0
    assert s[(date(2026, 3, 4), 2)].dpd == rules.days_past_due(date(2026, 2, 28), date(2026, 3, 4)) == 4
    assert s[(date(2026, 3, 4), 2)].outstanding_principal == Decimal("1000.00")
    # Préstamo 1: pagó la 1ra (una sola vez aunque llegó 3 veces); la 2da vence el 31/03.
    assert s[(date(2026, 3, 31), 1)].dpd == 0
    assert s[(date(2026, 3, 31), 1)].outstanding_principal == Decimal("1050.00")
    assert s[(date(2026, 4, 1), 1)].dpd == 1 and s[(date(2026, 4, 1), 1)].bucket == "1-30"
    # Préstamo 3: nunca pagó → al 15/04 lleva 46 días → bucket 31-60 y en mora
    r = s[(date(2026, 4, 15), 3)]
    assert r.dpd == 46 and r.bucket == rules.bucket_for_dpd(46) == "31-60" and r.en_mora
    assert r.overdue_amount == Decimal("1450.00") and r.overdue_installments == 2


def test_mora_del_snapshot_coincide_con_la_regla(snapshot_db):
    d = date(2026, 4, 15)
    rows = [(r.outstanding_principal, r.dpd) for (sd, _), r in snapshot_db.items() if sd == d]
    sql_mora = sum(p for p, dpd in rows if dpd > 30) / sum(p for p, _ in rows)
    assert sql_mora == rules.mora_ratio(rows)


def test_prob_pago_sql_igual_a_python(spark):
    text = (ROOT / "src/sql/ops/functions.sql").read_text(encoding="utf-8")
    stmt = next(s for s in sqlfile.split_statements(sqlfile.render(text, {"catalog": "c"})) if "ops.prob_pago(" in s)
    body = stmt[stmt.index("\nRETURN ") + len("\nRETURN "):]
    cases = [(0.9, None, 5, False), (0.9, 0.8, 5, True), (0.1, 0.0, 100, False), (0.5, 1.0, 200, True),
             (1.0, None, 0, True)]
    for on_time, pk, dpd, open_ in cases:
        expr = (body.replace("has_open_promise", str(open_).lower())
                .replace("promises_kept_ratio", "CAST(NULL AS DOUBLE)" if pk is None else str(pk))
                .replace("on_time_ratio", f"CAST({on_time} AS DOUBLE)").replace("dpd", str(dpd)))
        got = spark.sql(f"SELECT {expr} AS p").first().p
        assert float(got) == pytest.approx(rules.payment_probability(on_time, pk, dpd, open_), abs=1e-4)
