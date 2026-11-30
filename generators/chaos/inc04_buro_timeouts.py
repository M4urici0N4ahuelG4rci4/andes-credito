"""Incidente #4 — El buró responde lento y se reintenta sin control.

Hace que el 60 % de las consultas tarde 8 s (el cliente corta a los 5 s). El
buró COBRA igual cada intento. Con reintentos agresivos (versión vieja: 5
intentos + reintentos del job) el costo del día se triplica.

    python -m generators.chaos.inc04_buro_timeouts [--rate 0.6] [--revert]
"""

import argparse

from generators.chaos.common import api_chaos, open_ticket

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rate", type=float, default=0.6)
    ap.add_argument("--revert", action="store_true")
    a = ap.parse_args()
    print(api_chaos(bureau_timeout_rate="0.0" if a.revert else str(a.rate)))
    if not a.revert:
        open_ticket("Finanzas", "ALTA", "La factura del buró de ayer es 3 veces la de un día normal",
                    "El proveedor del buró nos facturó $1.050.000 por un día, el promedio es $350.000.", incident="4")
