"""Job: snapshot diario de cartera (gold.portfolio_snapshot).

Por defecto recalcula los últimos ``--lookback-days`` días (7): así los
reversos que llegan tarde (incidente #2) corrigen los días afectados sin
intervención manual. Para backfill: ``--start-date 2025-08-01``.

Es idempotente: ``INSERT ... REPLACE WHERE snapshot_date BETWEEN ...``.
Los backfills largos se procesan por mes para acotar el join fecha × cuota.
"""

import argparse
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from andes_credito import sqlfile

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("snapshot")

SQL_REL = Path("sql") / "snapshot" / "portfolio_snapshot.sql"


def month_chunks(start: date, end: date):
    cur = start
    while cur <= end:
        nxt = (cur.replace(day=1) + timedelta(days=32)).replace(day=1)
        yield cur, min(end, nxt - timedelta(days=1))
        cur = nxt


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--start-date", default="")
    ap.add_argument("--end-date", default="")
    ap.add_argument("--lookback-days", type=int, default=7)
    ap.add_argument("--base-dir", default=str(Path(globals().get("__file__", sys.argv[0])).resolve().parents[1]))
    a = ap.parse_args()

    from databricks.sdk.runtime import spark  # type: ignore

    today_ar = datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date()
    end = date.fromisoformat(a.end_date) if a.end_date else today_ar
    start = date.fromisoformat(a.start_date) if a.start_date else end - timedelta(days=a.lookback_days)

    for s, e in month_chunks(start, end):
        query = sqlfile.render((Path(a.base_dir) / SQL_REL).read_text(encoding="utf-8"),
                               {"catalog": a.catalog, "start_date": s.isoformat(), "end_date": e.isoformat()})
        spark.sql(
            f"INSERT INTO {a.catalog}.gold.portfolio_snapshot "
            f"REPLACE WHERE snapshot_date BETWEEN DATE'{s}' AND DATE'{e}' {query}"
        )
        n = spark.sql(f"SELECT count(*) AS n FROM {a.catalog}.gold.portfolio_snapshot "
                      f"WHERE snapshot_date BETWEEN DATE'{s}' AND DATE'{e}'").first().n
        log.info("snapshot %s → %s: %s filas", s, e, n)
