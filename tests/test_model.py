from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from generators.model import Batch, Simulator, apply_plan_to_installment, french_schedule, payment_events
from source_apis.app.bureau_model import bureau_profile, bureau_score


def test_sistema_frances_devuelve_el_capital_exacto():
    sched = french_schedule(Decimal("500000.00"), Decimal("0.85"), 12, date(2026, 1, 31))
    assert sum(r["principal_amount"] for r in sched) == Decimal("500000.00")
    assert all(r["total_amount"] == r["principal_amount"] + r["interest_amount"] for r in sched)
    assert sched[0]["due_date"] == date(2026, 2, 28)  # fin de mes
    cuotas = {r["total_amount"] for r in sched[:-1]}
    assert len(cuotas) == 1  # cuota constante


def test_buro_deterministico():
    assert bureau_score("30123456") == bureau_score("30123456")
    assert 300 <= bureau_profile("20999888")["score"] <= 900


def test_simulacion_es_reproducible_y_coherente():
    def run():
        sim, b = Simulator(7), Batch()
        start = datetime(2026, 1, 5, 13, tzinfo=UTC)
        for k in range(300):
            sim.originate(start + timedelta(hours=k), b)
        return b

    b1, b2 = run(), run()
    assert [x["loan_id"] for x in b1.loans] == [x["loan_id"] for x in b2.loans]
    assert len(b1.installments) == len(b1.plan)
    now = datetime(2026, 9, 1, tzinfo=UTC)
    rng = Simulator(1).rng
    insts = {i["installment_id"]: i for i in b1.installments}
    for p in b1.plan:
        apply_plan_to_installment(insts[p["installment_id"]], p, now)
        for e in payment_events(p, now, rng):
            assert e["event_id"].startswith("evt_") and Decimal(e["amount"]) > 0
            if e["event_type"] == "payment.reversed":
                assert insts[p["installment_id"]]["status"] == "PENDIENTE"
    pagadas = [i for i in b1.installments if i["status"] == "PAGADA"]
    assert pagadas and all(i["paid_amount"] == i["total_amount"] for i in pagadas)
