"""Job: controles de calidad después de cada corrida → ops.data_quality_results.

Si algún control da FAIL, el job falla (y llega la notificación). Los WARN quedan
registrados y el agente DataOps los ve con ``ops.controles_fallidos(horas)``.

Controles:
- conciliación core vs. silver (conteos y sumas en DECIMAL, tolerancia mínima)
- conciliación de pagos: lo cobrado según el core vs. según los eventos
- unicidad de payment_id en silver (idempotencia)
- tasa de entregas duplicadas del procesador (informativo)
- frescura de tablas clave contra su SLA (contratos de datos)
- filas en _rescued_data (schema drift)
- expectations del pipeline que fallaron (event log)
- costo del buró del día vs. presupuesto
- sanidad del snapshot (existe el día y la mora está en un rango creíble)
"""

import argparse
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("quality")

FRESHNESS = {  # tabla: (columna de tiempo, SLA en horas) — ver docs/contratos-de-datos
    "bronze.payment_events": ("_ingested_at", 2),
    "bronze.core_loans": ("_ingested_at", 2),
    "bronze.collection_actions": ("_ingested_at", 3),
    "silver.payments": ("last_ingested_at", 2),
    "gold.portfolio_snapshot": ("computed_at", 3),
}
RESCUED = ["core_clients", "core_applications", "core_loans", "core_installments", "payment_events",
           "collection_actions"]


@dataclass
class Result:
    check_name: str
    target: str
    status: str
    observed: str
    expected: str
    details: str = "{}"


def rel_diff(a, b) -> float:
    a, b = float(a or 0), float(b or 0)
    if a == 0 and b == 0:
        return 0.0
    return abs(a - b) / max(abs(a), abs(b))


def run(spark, catalog: str, pipeline_id: str | None, bureau_budget: float) -> list[Result]:
    out: list[Result] = []
    q = lambda sql: spark.sql(sql.format(c=catalog)).collect()  # noqa: E731

    # 1-2. Conciliación
    for r in q("SELECT * FROM {c}.ops.conciliacion_core"):
        if r.core_filas is not None:
            d = rel_diff(r.core_filas, r.silver_filas)
            status = "OK" if d == 0 else "WARN" if d < 0.001 else "FAIL"
            out.append(Result("conciliacion_filas", r.tabla, status, str(r.silver_filas), str(r.core_filas),
                              json.dumps({"extracted_at": str(r.extracted_at), "diff_rel": d})))
        if r.core_suma is not None:
            d = rel_diff(r.core_suma, r.silver_suma)
            tol = 0.01 if r.tabla == "installments_paid_vs_payments" else 0.001  # pagos en tránsito
            status = "OK" if d == 0 else "WARN" if d < tol else "FAIL"
            out.append(Result("conciliacion_montos", r.tabla, status, str(r.silver_suma), str(r.core_suma),
                              json.dumps({"diff_ars": str((r.silver_suma or 0) - (r.core_suma or 0)), "diff_rel": d})))

    # 3. Unicidad de payment_id (si falla, hay doble conteo de pagos)
    dup = q("SELECT count(*) - count(DISTINCT payment_id) AS d FROM {c}.silver.payments")[0].d
    out.append(Result("unicidad", "silver.payments.payment_id", "OK" if dup == 0 else "FAIL", str(dup), "0"))

    # 4. Duplicados entregados por el procesador en las últimas 24 h (informativo, alerta si se dispara)
    r = q("""SELECT count(*) AS total, count(*) - count(DISTINCT event_id) AS dups
             FROM {c}.bronze.payment_events WHERE _ingested_at >= current_timestamp() - INTERVAL 24 HOURS""")[0]
    rate = (r.dups / r.total) if r.total else 0.0
    out.append(Result("entregas_duplicadas_24h", "bronze.payment_events", "OK" if rate < 0.1 else "WARN",
                      f"{rate:.4f}", "< 0.10", json.dumps({"eventos": r.total, "duplicados": r.dups})))

    # 5. Frescura
    for table, (col, sla) in FRESHNESS.items():
        r = q(f"SELECT max({col}) AS ts FROM {{c}}.{table}")[0]
        hours = None if r.ts is None else (datetime.now(UTC) - r.ts.replace(tzinfo=UTC)).total_seconds() / 3600
        status = "FAIL" if hours is None or hours > 2 * sla else "WARN" if hours > sla else "OK"
        out.append(Result("frescura", table, status, "" if hours is None else f"{hours:.2f}", str(sla),
                          json.dumps({"ultimo_dato": str(r.ts)})))

    # 6. Schema drift: filas rescatadas en las últimas 24 h
    for t in RESCUED:
        n = q(f"""SELECT count(*) AS n FROM {{c}}.bronze.{t}
                 WHERE _rescued_data IS NOT NULL AND _ingested_at >= current_timestamp() - INTERVAL 24 HOURS""")[0].n
        out.append(Result("rescued_data_24h", f"bronze.{t}", "OK" if n == 0 else "WARN", str(n), "0"))

    # 7. Expectations del pipeline (última actualización)
    if pipeline_id:
        try:
            rows = spark.sql(f"""
                WITH last_update AS (
                  SELECT origin.update_id AS update_id FROM event_log('{pipeline_id}')
                  WHERE event_type = 'create_update' ORDER BY timestamp DESC LIMIT 1
                ), exp AS (
                  SELECT explode(from_json(details:flow_progress:data_quality:expectations,
                         'array<struct<name:string,dataset:string,passed_records:bigint,failed_records:bigint>>')) AS e
                  FROM event_log('{pipeline_id}')
                  WHERE event_type = 'flow_progress' AND origin.update_id = (SELECT update_id FROM last_update)
                    AND details:flow_progress:data_quality:expectations IS NOT NULL
                )
                SELECT e.dataset, e.name, sum(e.passed_records) AS passed, sum(e.failed_records) AS failed
                FROM exp GROUP BY 1, 2""").collect()
            for r in rows:
                status = "OK" if not r.failed else "WARN"
                out.append(Result("expectation", f"{r.dataset}.{r.name}", status, str(r.failed), "0",
                                  json.dumps({"passed": r.passed})))
        except Exception as exc:  # el event log puede no estar disponible para este usuario
            out.append(Result("expectation", "event_log", "WARN", "n/a", "n/a", json.dumps({"error": str(exc)[:500]})))

    # 8. Costo del buró de hoy
    r = q("""SELECT coalesce(sum(costo_estimado_por_intentos_ars), 0) AS costo FROM {c}.gold.costos_buro_diario
             WHERE fecha = to_date(from_utc_timestamp(current_timestamp(), 'America/Argentina/Buenos_Aires'))""")[0]
    costo = float(r.costo)
    out.append(Result("costo_buro_hoy", "gold.costos_buro_diario",
                      "OK" if costo <= bureau_budget else "WARN" if costo <= 2 * bureau_budget else "FAIL",
                      f"{costo:.2f}", f"<= {bureau_budget:.2f}"))

    # 9. Sanidad del snapshot
    r = q("""SELECT max(snapshot_date) AS d,
                    sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) AS mora
             FROM {c}.gold.portfolio_snapshot
             WHERE snapshot_date = (SELECT max(snapshot_date) FROM {c}.gold.portfolio_snapshot)""")[0]
    mora = float(r.mora or 0)
    out.append(Result("snapshot_mora_creible", "gold.portfolio_snapshot", "OK" if 0.005 < mora < 0.3 else "FAIL",
                      f"{mora:.4f}", "entre 0.005 y 0.30", json.dumps({"snapshot_date": str(r.d)})))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--pipeline-id", default="")
    ap.add_argument("--bureau-daily-budget", type=float, default=150_000)
    ap.add_argument("--fail-on-error", default="true")
    a = ap.parse_args()

    from databricks.sdk.runtime import spark  # type: ignore

    results = run(spark, a.catalog, a.pipeline_id or None, a.bureau_daily_budget)
    run_id, ts = uuid.uuid4().hex, datetime.now(UTC)
    df = spark.createDataFrame(
        [(run_id, ts, r.check_name, r.target, r.status, r.observed, r.expected, r.details) for r in results],
        "run_id STRING, run_ts TIMESTAMP, check_name STRING, target STRING, status STRING, observed STRING, "
        "expected STRING, details STRING",
    )
    df.write.mode("append").saveAsTable(f"{a.catalog}.ops.data_quality_results")
    for r in results:
        log.log(logging.ERROR if r.status == "FAIL" else logging.WARNING if r.status == "WARN" else logging.INFO,
                "%-25s %-45s %-4s observado=%s esperado=%s", r.check_name, r.target, r.status, r.observed, r.expected)
    fails = [r for r in results if r.status == "FAIL"]
    if fails and a.fail_on_error.lower() == "true":
        raise RuntimeError(f"{len(fails)} controles en FAIL: " + ", ".join(f"{r.check_name}:{r.target}" for r in fails))
