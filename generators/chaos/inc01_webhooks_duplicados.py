"""Incidente #1 — El procesador reenvía webhooks (entrega "al menos una vez").

Sube la tasa de reenvío del 2 % al 40 % durante el próximo período del simulador.
Con el código viejo (append + SUM de todos los 'approved') las cuotas quedan
pagadas dos veces y la mora baja artificialmente.

    python -m generators.chaos.inc01_webhooks_duplicados [--rate 0.4] [--revert]
"""

import argparse

import psycopg

from generators.chaos.common import open_ticket
from generators.config import CONFIG
from generators.db import set_state

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=0.4)
    ap.add_argument("--revert", action="store_true")
    a = ap.parse_args()
    with psycopg.connect(CONFIG.pg_dsn) as conn:
        set_state(conn, "chaos.duplicate_rate", "0.02" if a.revert else str(a.rate))
    if a.revert:
        print("tasa de reenvío restaurada a 2 %")
    else:
        print(f"tasa de reenvío de webhooks = {a.rate:.0%}. Dejá correr generators.live unos ticks.")
        open_ticket("Riesgo", "ALTA", "La mora de ayer bajó 2 puntos de golpe",
                    "El tablero muestra que la mora pasó de 9 % a 7 % en un día y no hubo ninguna campaña de "
                    "cobranza. Además hay clientes con cuotas pagadas dos veces según el lakehouse.", incident="1")
