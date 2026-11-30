"""Bonus — La API de cobranzas cambia la paginación (de cursor a page) sin avisar.

El extractor lee la primera página, no encuentra ``next_cursor`` y termina "bien"
con datos incompletos. El chequeo contra ``X-Total-Count`` lo convierte en un
error explícito (IncompleteExtraction) y el watermark no avanza.

    python -m generators.chaos.bonus_api_paginacion [--revert]
"""

import argparse

from generators.chaos.common import api_chaos

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--revert", action="store_true")
    a = ap.parse_args()
    print(api_chaos(pagination_mode="cursor" if a.revert else "page"))
