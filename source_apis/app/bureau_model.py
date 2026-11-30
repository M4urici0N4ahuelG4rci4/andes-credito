"""Modelo determinístico del buró de crédito simulado.

El informe de una persona depende solo de su DNI (hash), así el generador de
datos y la API del buró coinciden sin compartir base de datos.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal


def _u(dni: str, salt: str) -> float:
    h = hashlib.sha256(f"{salt}:{dni}".encode()).hexdigest()
    return int(h[:12], 16) / float(0xFFFFFFFFFFFF)


def bureau_score(dni: str) -> int:
    # Distribución aproximadamente normal (media 640, desvío ~90), recortada a 300-900.
    s = sum(_u(dni, f"s{i}") for i in range(6)) / 6  # Irwin-Hall
    score = int(640 + (s - 0.5) / 0.118 * 90)
    return max(300, min(900, score))


def bureau_profile(dni: str) -> dict:
    score = bureau_score(dni)
    risk = (900 - score) / 600
    n_debts = int(_u(dni, "n") * 4 + risk * 4)
    total_debt = Decimal(int(_u(dni, "d") * 3_000_000 * (0.3 + risk))).quantize(Decimal("1"))
    situacion = 1 if score >= 620 else 2 if score >= 540 else 3 if score >= 460 else 4
    return {
        "dni": dni,
        "score": score,
        "situacion_bcra": situacion,
        "cantidad_deudas": n_debts,
        "deuda_total": format(total_debt, "f") + ".00",
        "cheques_rechazados_12m": int(risk * _u(dni, "c") * 5),
        "consultas_ultimos_90d": int(_u(dni, "q") * 6),
    }
