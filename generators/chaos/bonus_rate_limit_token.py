"""Bonus — Rate limit agresivo (429) y token OAuth que vence a los 60 s.

El cliente tiene que respetar Retry-After y renovar el token a mitad de la extracción.

    python -m generators.chaos.bonus_rate_limit_token [--revert]
"""

import argparse

from generators.chaos.common import api_chaos, api_chaos_reset

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--revert", action="store_true")
    a = ap.parse_args()
    print(api_chaos_reset() if a.revert else api_chaos(rate_limit_per_min="20", token_ttl_s="60"))
