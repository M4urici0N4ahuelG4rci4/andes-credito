from datetime import date
from decimal import Decimal

import pytest

from andes_credito import rules


@pytest.mark.parametrize("dpd,bucket", [(0, "AL_DIA"), (1, "1-30"), (30, "1-30"), (31, "31-60"), (60, "31-60"),
                                        (61, "61-90"), (90, "61-90"), (91, "90+"), (400, "90+")])
def test_buckets(dpd, bucket):
    assert rules.bucket_for_dpd(dpd) == bucket


def test_dpd():
    assert rules.days_past_due(None, date(2026, 5, 1)) == 0
    assert rules.days_past_due(date(2026, 5, 1), date(2026, 5, 1)) == 0  # vence hoy: no está atrasado
    assert rules.days_past_due(date(2026, 4, 1), date(2026, 5, 1)) == 30


def test_money_rechaza_float():
    with pytest.raises(TypeError):
        rules.money(0.1)
    assert rules.money("10.005") == Decimal("10.00")  # redondeo bancario
    assert rules.money("10.015") == Decimal("10.02")


def test_mora_es_por_saldo_no_por_cantidad():
    # 1 préstamo grande al día y 3 chicos en mora: la diferencia del incidente #6
    rows = [(Decimal("900000"), 0), (Decimal("50000"), 45), (Decimal("30000"), 95), (Decimal("20000"), 10)]
    assert rules.mora_ratio(rows) == Decimal("80000") / Decimal("1000000")
    assert rules.mora_por_cantidad(rows) == Decimal("0.5")


def test_float_no_concilia():
    montos = ["0.10"] * 10 + ["45300.10", "0.20"]
    as_float = sum(float(m) for m in montos)
    as_decimal = sum(Decimal(m) for m in montos)
    assert as_decimal == Decimal("45301.30")
    assert Decimal(repr(as_float)) != as_decimal  # float acumula error: no concilia al centavo exacto


def test_probabilidad_y_prioridad():
    p_bueno = rules.payment_probability(0.95, 0.9, 5, True)
    p_malo = rules.payment_probability(0.2, 0.1, 80, False)
    assert 0 <= p_malo < p_bueno <= 1
    assert rules.collection_priority(Decimal("100000"), 0.5) == Decimal("50000.00")
