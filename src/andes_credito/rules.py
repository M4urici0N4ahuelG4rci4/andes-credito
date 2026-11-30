"""Reglas de negocio oficiales de AndesCrédito.

Estas funciones son la "fuente de verdad" en Python de las mismas reglas que
están en SQL (snapshot de cartera y Metric View de mora). Los tests de
``tests/test_rules.py`` y ``tests/test_snapshot_sql.py`` verifican que ambas
implementaciones coinciden.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

CENT = Decimal("0.01")

# Buckets de mora (días de atraso). "0" = al día.
BUCKETS: list[tuple[str, int, int | None]] = [
    ("AL_DIA", 0, 0),
    ("1-30", 1, 30),
    ("31-60", 31, 60),
    ("61-90", 61, 90),
    ("90+", 91, None),
]

# Mora oficial (definida por Riesgo, ver docs/contratos-de-datos/metricas.yml):
#   saldo de capital con MÁS de 30 días de atraso / saldo de capital total.
MORA_DPD_THRESHOLD = 30


def money(value: object) -> Decimal:
    """Convierte a Decimal con 2 decimales. Nunca usar float para plata (incidente #3)."""
    if isinstance(value, float):
        raise TypeError("No se aceptan float para montos: usá str o Decimal")
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_EVEN)


def bucket_for_dpd(dpd: int) -> str:
    if dpd < 0:
        raise ValueError("dpd no puede ser negativo")
    for name, low, high in BUCKETS:
        if dpd >= low and (high is None or dpd <= high):
            return name
    raise AssertionError("bucket no encontrado")  # pragma: no cover


def days_past_due(oldest_unpaid_due_date: date | None, as_of: date) -> int:
    """Días de atraso = días desde el vencimiento impago más antiguo (0 si no venció)."""
    if oldest_unpaid_due_date is None or oldest_unpaid_due_date >= as_of:
        return 0
    return (as_of - oldest_unpaid_due_date).days


def mora_ratio(rows: list[tuple[Decimal, int]]) -> Decimal:
    """rows = [(saldo_capital, dpd)]. Devuelve la mora oficial (ponderada por saldo)."""
    total = sum((r[0] for r in rows), Decimal("0"))
    if total == 0:
        return Decimal("0")
    vencido = sum((r[0] for r in rows if r[1] > MORA_DPD_THRESHOLD), Decimal("0"))
    return vencido / total


def mora_por_cantidad(rows: list[tuple[Decimal, int]]) -> Decimal:
    """La definición INCORRECTA que usaba Genie (incidente #6): cuenta préstamos."""
    if not rows:
        return Decimal("0")
    return Decimal(sum(1 for r in rows if r[1] > MORA_DPD_THRESHOLD)) / Decimal(len(rows))


def payment_probability(
    on_time_ratio: float, promises_kept_ratio: float | None, dpd: int, has_open_promise: bool
) -> float:
    """Probabilidad de pago simple y explicable para priorizar cobranza.

    - Parte del historial de pagos en término del cliente.
    - Ajusta por promesas cumplidas (si tiene historial de promesas).
    - Penaliza fuerte el atraso: a más días, menos chance de recupero.
    """
    base = 0.15 + 0.7 * on_time_ratio
    if promises_kept_ratio is not None:
        base = 0.6 * base + 0.4 * promises_kept_ratio
    decay = max(0.1, 1 - dpd / 120)
    p = base * decay
    if has_open_promise:
        p = min(1.0, p + 0.1)
    return round(max(0.0, min(1.0, p)), 4)


def collection_priority(amount_due: Decimal, probability: float) -> Decimal:
    """Score de priorización = monto adeudado × probabilidad de pago (recupero esperado)."""
    return (amount_due * Decimal(str(probability))).quantize(CENT, rounding=ROUND_HALF_EVEN)
