"""Job: series públicas REALES (INDEC + BCRA) → landing/public/series.

Sin credenciales. Se trae desde 2023 para poder calcular variaciones interanuales.
"""

import argparse
import logging
from datetime import date

from andes_credito.extract.public_data import fetch_all
from andes_credito.landing import LandingWriter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing-root", required=True)
    ap.add_argument("--desde", default="2023-01-01")
    a = ap.parse_args()
    rows = fetch_all(date.fromisoformat(a.desde))
    files = LandingWriter(a.landing_root).write_jsonl("public/series", rows, prefix="series")
    logging.info("%s observaciones en %s archivos", len(rows), len(files))
