"""Copia el core (Postgres local) a Neon usando la API SQL de Neon por HTTPS.

Para entornos donde el puerto 5432 está bloqueado y solo sale HTTPS (sandboxes, redes corporativas).
Aplica infra/postgres/01_schema.sql y copia cada tabla en lotes con json_populate_recordset.

    PG_DSN=<origen> NEON_DSN=<destino> python infra/postgres/neon_http_copy.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from andes_credito.sqlfile import split_statements  # noqa: E402

TABLES = ["core.clients", "core.applications", "core.loans", "core.installments", "core.deleted_records",
          "cobranzas.collectors", "cobranzas.actions", "buro.query_log", "sim.payment_plan", "sim.state"]
BATCH = 4000


def enc(o):
    if isinstance(o, Decimal):
        return format(o, "f")
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    raise TypeError(type(o))


class NeonHTTP:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.url = f"https://{urllib.parse.urlparse(dsn).hostname}/sql"
        self.http = httpx.Client(timeout=120)

    def sql(self, query: str, params: list | None = None) -> dict:
        for attempt in range(5):
            r = self.http.post(self.url, headers={"Neon-Connection-String": self.dsn},
                               json={"query": query, "params": params or []})
            if r.status_code < 500:
                if r.status_code >= 400:
                    raise RuntimeError(f"{r.status_code}: {r.text[:500]}")
                return r.json()
            time.sleep(2 ** attempt)
        raise RuntimeError(f"Neon no respondió: {r.status_code} {r.text[:300]}")


def main() -> None:
    src, neon = os.environ["PG_DSN"], NeonHTTP(os.environ["NEON_DSN"])
    neon.sql("DROP SCHEMA IF EXISTS core, cobranzas, buro, sim CASCADE")
    for stmt in split_statements((ROOT / "infra/postgres/01_schema.sql").read_text(encoding="utf-8")):
        neon.sql(stmt)
    print("esquema aplicado")
    with psycopg.connect(src) as conn:
        for table in TABLES:
            t0, n = time.time(), 0
            with conn.cursor(name=f"c_{table.replace('.', '_')}", row_factory=dict_row) as cur:
                cur.itersize = BATCH
                cur.execute(f"SELECT * FROM {table}")
                while rows := cur.fetchmany(BATCH):
                    neon.sql(f"INSERT INTO {table} SELECT * FROM json_populate_recordset(NULL::{table}, $1::json)",
                             [json.dumps(rows, default=enc)])
                    n += len(rows)
            print(f"{table:24s} {n:>8,} filas  ({time.time() - t0:.0f}s)")
    for seq_table, col in [("core.deleted_records", "id"), ("buro.query_log", "id")]:
        neon.sql(f"SELECT setval(pg_get_serial_sequence('{seq_table}', '{col}'), coalesce((SELECT max({col}) FROM {seq_table}), 1))")
    check = neon.sql("SELECT (SELECT count(*) FROM core.loans) loans, (SELECT count(*) FROM core.installments) inst, "
                     "(SELECT sum(paid_amount) FROM core.installments)::text pagado")
    print("verificación en Neon:", check["rows"][0])


if __name__ == "__main__":
    main()
