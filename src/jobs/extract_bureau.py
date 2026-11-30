"""Job: informes del buró para clientes sin informe vigente → landing/bureau.

Corre en Databricks (usa Spark para saber a quién consultar). Controla costo:
caché de 180 días, tope de consultas y de pesos por corrida.
"""

import argparse
import logging
from decimal import Decimal

from andes_credito.clients.bureau import BureauClient
from andes_credito.landing import LandingWriter
from andes_credito.runtime import get_secret

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("extract_bureau")

PENDING_SQL = """
SELECT c.dni
FROM {catalog}.silver.clients c
LEFT JOIN (
  SELECT dni, max(queried_at) AS last_query FROM {catalog}.silver.bureau_reports GROUP BY dni
) b ON b.dni = c.dni
WHERE b.last_query IS NULL OR b.last_query < current_timestamp() - INTERVAL {ttl_days} DAYS
ORDER BY c.created_at DESC
LIMIT {limit}
"""

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--landing-root", required=True)
    ap.add_argument("--secret-scope", default="andes-credito")
    ap.add_argument("--max-queries", type=int, default=2000)
    ap.add_argument("--max-cost", default="800000")
    ap.add_argument("--ttl-days", type=int, default=180)
    a = ap.parse_args()

    try:
        base_url = get_secret(a.secret_scope, "api-base-url", "API_URL")
    except Exception as exc:
        log.warning("API del buró no configurada en este entorno (%s): se omite esta corrida", exc)
        return

    from databricks.sdk.runtime import spark  # type: ignore

    try:
        dnis = [r.dni for r in spark.sql(PENDING_SQL.format(catalog=a.catalog, ttl_days=a.ttl_days,
                                                            limit=a.max_queries)).collect()]
    except Exception as exc:  # primera corrida: todavía no existen las tablas silver
        log.warning("no se pudo calcular pendientes (%s); se omite esta corrida", exc)
        dnis = []

    masked = [d for d in dnis if not d.isdigit()]
    if masked:
        # silver.clients tiene máscara de PII: la identidad del job tiene que estar en pii_readers.
        raise RuntimeError(f"{len(masked)} DNIs llegan enmascarados: agregá la identidad del job al grupo pii_readers")

    client = BureauClient(
        base_url,
        get_secret(a.secret_scope, "bureau-api-key", "BUREAU_API_KEY"),
        max_queries=a.max_queries,
        max_cost=Decimal(a.max_cost),
    )
    reports = client.fetch_many(dnis, already_cached=set())
    LandingWriter(a.landing_root).write_jsonl("bureau/reports", reports, prefix="bureau")
    s = client.stats
    LandingWriter(a.landing_root).write_jsonl("bureau/runs", [{
        "pending": len(dnis), "queried": s.queried, "attempts": s.attempts, "failures": s.failures,
        "not_found": s.not_found, "cost_ars": str(s.cost),
    }], prefix="run")
    log.info("buró: %s pendientes, %s consultados, %s intentos, %s fallas, costo $%s",
             len(dnis), s.queried, s.attempts, s.failures, s.cost)


if __name__ == "__main__":
    main()
