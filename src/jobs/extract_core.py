"""Job: extracción incremental del core (Postgres/Neon) → landing/core.

Parámetros: --landing-root /Volumes/<catalogo>/raw/landing [--full]
Secreto:    andes-credito/pg-core-dsn  (local: PG_DSN)
"""

import argparse
import json
import logging

from andes_credito.extract.core import extract_core
from andes_credito.runtime import get_secret

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing-root", required=True)
    ap.add_argument("--secret-scope", default="andes-credito")
    ap.add_argument("--full", action="store_true", help="ignora watermarks (recarga completa)")
    args = ap.parse_args()
    dsn = get_secret(args.secret_scope, "pg-core-dsn", "PG_DSN")
    print(json.dumps(extract_core(dsn, args.landing_root, full=args.full), indent=2, default=str))
