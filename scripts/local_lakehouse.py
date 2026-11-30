"""Vista previa local del lakehouse: corre el SQL REAL del repo con Spark sobre los datos simulados.

No reemplaza al pipeline de Databricks: sirve para validar la lógica (y la historia que cuentan
los datos) antes de gastar un solo DBU. Lee lo mismo que leería bronze (landing/), arma silver
con la misma semántica (último estado por clave, sin borrados), y ejecuta exactamente:

- src/pipelines/transformations/silver/payments.sql   (pagos idempotentes)
- src/pipelines/transformations/gold/gold.sql          (dim_prestamos)
- src/sql/snapshot/portfolio_snapshot.sql              (snapshot a cada cierre de mes)

    python scripts/local_lakehouse.py --landing data/landing --events data/eventhub_local
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from andes_credito import sqlfile  # noqa: E402

OUT = ROOT / "docs" / "capturas"
SCHEMAS = {
    "clients": "client_id BIGINT, dni STRING, full_name STRING, email STRING, phone STRING, birth_date DATE, "
               "province STRING, segment STRING, activity STRING, created_at TIMESTAMP, updated_at TIMESTAMP, "
               "_op STRING, _extracted_at TIMESTAMP",
    "applications": "application_id BIGINT, client_id BIGINT, requested_amount DECIMAL(18,2), term_months INT, "
                    "origin_channel STRING, policy_version STRING, bureau_score INT, decision STRING, "
                    "rejection_reason STRING, created_at TIMESTAMP, updated_at TIMESTAMP, _op STRING, _extracted_at TIMESTAMP",
    "loans": "loan_id BIGINT, application_id BIGINT, client_id BIGINT, principal DECIMAL(18,2), annual_rate DECIMAL(7,4), "
             "term_months INT, disbursed_at DATE, status STRING, collection_channel STRING, bank STRING, "
             "created_at TIMESTAMP, updated_at TIMESTAMP, _op STRING, _extracted_at TIMESTAMP",
    "installments": "installment_id BIGINT, loan_id BIGINT, installment_number INT, due_date DATE, "
                    "principal_amount DECIMAL(18,2), interest_amount DECIMAL(18,2), total_amount DECIMAL(18,2), "
                    "paid_amount DECIMAL(18,2), status STRING, paid_at TIMESTAMP, updated_at TIMESTAMP, "
                    "_op STRING, _extracted_at TIMESTAMP",
}
KEYS = {"clients": "client_id", "applications": "application_id", "loans": "loan_id", "installments": "installment_id"}
PAYMENT_SCHEMA = ("event_id STRING, payment_id STRING, event_type STRING, loan_id BIGINT, installment_id BIGINT, "
                  "client_id BIGINT, amount DECIMAL(18,2), currency STRING, channel STRING, bank STRING, reason STRING, "
                  "event_ts TIMESTAMP, sent_at TIMESTAMP, received_at TIMESTAMP")


def mv_select(path: Path, name: str) -> str:
    stmt = next(s for s in sqlfile.split_statements(path.read_text(encoding="utf-8")) if f"MATERIALIZED VIEW {name}" in s)
    return stmt[re.search(r"\nAS\n", stmt).end():]


def build(spark, landing: Path, events: Path | None):
    from pyspark.sql import functions as F
    from pyspark.sql.window import Window

    for db in ("silver", "gold"):
        spark.sql(f"CREATE DATABASE IF NOT EXISTS {db}")
    # silver core: último estado por clave, sin los borrados (misma semántica que AUTO CDC SCD1 + APPLY AS DELETE)
    for t, schema in SCHEMAS.items():
        df = spark.read.schema(schema).json(str(landing / "core" / t))
        w = Window.partitionBy(KEYS[t]).orderBy(F.col("updated_at").desc(), F.col("_extracted_at").desc())
        latest = df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1 AND _op = 'UPSERT'").drop("_rn", "_op")
        latest.write.mode("overwrite").saveAsTable(f"silver.{t}")
        print(f"silver.{t}: {spark.table(f'silver.{t}').count():,} filas")
    # bronze de pagos: export histórico + webhooks en vivo
    paths = [str(landing / "payments")] + ([str(events)] if events and events.exists() else [])
    ev = spark.read.option("recursiveFileLookup", "true").schema(PAYMENT_SCHEMA).json(paths).withColumn("_ingested_at", F.current_timestamp())
    ev.createOrReplaceTempView("payment_events")
    print(f"bronze.payment_events: {ev.count():,} eventos ({ev.count() - ev.select('event_id').distinct().count():,} "
          "entregas duplicadas)")
    # macro real (INDEC + BCRA): snapshot versionado → misma vista silver del pipeline
    import json

    macro = json.loads((ROOT / "generators" / "data" / "macro_real.json").read_text(encoding="utf-8"))
    rows = [(serie, macro["fuentes"][serie]["fuente"], date.fromisoformat(m + "-01"), float(v))
            for serie, ms in macro["mensual"].items() for m, v in ms.items()]
    spark.createDataFrame(rows, "serie STRING, fuente STRING, fecha DATE, valor DOUBLE") \
        .withColumn("_fetched_at", F.current_timestamp()).createOrReplaceTempView("macro_series")
    spark.sql(mv_select(ROOT / "src/pipelines/transformations/silver/macro.sql", "silver.macro_mensual")) \
        .write.mode("overwrite").saveAsTable("silver.macro_mensual")
    spark.sql(mv_select(ROOT / "src/pipelines/transformations/silver/payments.sql", "silver.payments")) \
        .write.mode("overwrite").saveAsTable("silver.payments")
    dim_sql = mv_select(ROOT / "src/pipelines/transformations/gold/gold.sql", "gold.dim_prestamos")
    spark.sql(dim_sql).write.mode("overwrite").saveAsTable("gold.dim_prestamos")
    # gestiones de cobranza: último estado por action_id (como AUTO CDC en silver)
    ca = spark.read.schema(
        "action_id BIGINT, loan_id BIGINT, client_id BIGINT, collector_id BIGINT, collector_name STRING, "
        "collector_team STRING, action_ts TIMESTAMP, channel STRING, result STRING, notes STRING, "
        "updated_at TIMESTAMP, _extracted_at TIMESTAMP").json(str(landing / "collections" / "actions"))
    wa = Window.partitionBy("action_id").orderBy(F.col("updated_at").desc(), F.col("_extracted_at").desc())
    ca.withColumn("_rn", F.row_number().over(wa)).where("_rn = 1").drop("_rn") \
        .write.mode("overwrite").saveAsTable("silver.collection_actions")
    print(f"silver.payments: {spark.table('silver.payments').count():,} pagos únicos")


def month_ends(start: date, last: date) -> list[date]:
    out, d = [], start
    while d <= last:
        nxt = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
        out.append(min(nxt - timedelta(days=1), last))
        d = nxt
    return out


def snapshot(spark, dates: list[date]):
    sql_tpl = (ROOT / "src/sql/snapshot/portfolio_snapshot.sql").read_text(encoding="utf-8")
    first = True
    for d in dates:
        q = sqlfile.render(sql_tpl, {"catalog": "spark_catalog", "start_date": d.isoformat(), "end_date": d.isoformat()})
        spark.sql(q).write.mode("overwrite" if first else "append").saveAsTable("gold.portfolio_snapshot")
        first = False
    print(f"gold.portfolio_snapshot: {spark.table('gold.portfolio_snapshot').count():,} filas ({len(dates)} cortes)")


def charts(spark):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    from matplotlib.ticker import FuncFormatter, PercentFormatter

    if any("Inter" in f.name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = "Inter"
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.alpha": 0.25,
                         "axes.titleweight": "bold", "axes.titlesize": 13, "axes.titlelocation": "left"})
    def fl(df):
        from decimal import Decimal

        for c in df.columns:
            if len(df) and isinstance(df[c].dropna().iloc[0] if df[c].notna().any() else None, Decimal):
                df[c] = df[c].astype(float)
        return df

    BLUE, RED, GRAY, TEAL = "#1971c2", "#e03131", "#868e96", "#099268"

    mora = spark.sql("""
        SELECT snapshot_date,
               sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) AS mora,
               count(*) FILTER (WHERE dpd > 30) / count(*) AS mora_cantidad,
               sum(outstanding_principal) FILTER (WHERE dpd > 30 AND policy_version = 'v1')
                 / sum(outstanding_principal) FILTER (WHERE policy_version = 'v1') AS mora_v1,
               sum(outstanding_principal) FILTER (WHERE dpd > 30 AND policy_version = 'v2')
                 / sum(outstanding_principal) FILTER (WHERE policy_version = 'v2') AS mora_v2,
               count(*) AS prestamos, sum(outstanding_principal) AS saldo
        FROM gold.portfolio_snapshot GROUP BY 1 ORDER BY 1""").toPandas().pipe(fl)
    coh = spark.sql("""
        WITH orig AS (SELECT cosecha, policy_version, sum(principal) AS originado FROM gold.dim_prestamos GROUP BY 1, 2),
        per AS (
          SELECT s.cosecha, s.policy_version, s.months_on_book AS mob,
                 coalesce(sum(s.outstanding_principal) FILTER (WHERE s.dpd > 30), 0) AS saldo30
          FROM gold.portfolio_snapshot s
          WHERE s.snapshot_date = last_day(s.snapshot_date) AND s.months_on_book BETWEEN 1 AND 6
          GROUP BY 1, 2, 3)
        SELECT p.policy_version, p.mob, sum(p.saldo30) / sum(o.originado) AS mora30, count(*) AS cosechas
        FROM per p JOIN orig o USING (cosecha, policy_version)
        GROUP BY 1, 2 ORDER BY 1, 2""").toPandas().pipe(fl)
    # cosechas por mes de originación a MOB 3
    coh3 = spark.sql("""
        WITH orig AS (SELECT cosecha, policy_version, sum(principal) AS originado FROM gold.dim_prestamos GROUP BY 1, 2)
        SELECT s.cosecha, s.policy_version, sum(s.outstanding_principal) FILTER (WHERE s.dpd > 30) / max(o.originado) AS mora30
        FROM gold.portfolio_snapshot s JOIN orig o USING (cosecha, policy_version)
        WHERE s.months_on_book = 4 AND s.snapshot_date = last_day(s.snapshot_date)
        GROUP BY 1, 2 ORDER BY 1""").toPandas().pipe(fl)
    deb = spark.sql("""
        SELECT date_trunc('MONTH', rejected_at) AS mes,
               count(*) FILTER (WHERE rejection_reason = 'ERROR_ARCHIVO_DEBITO') AS error_banco,
               count(*) FILTER (WHERE rejection_reason = 'FONDOS_INSUFICIENTES') AS sin_fondos
        FROM silver.payments WHERE status = 'RECHAZADO' AND rejected_at >= DATE'2026-03-01'
          AND rejected_at < date_trunc('MONTH', (SELECT max(rejected_at) FROM silver.payments))
        GROUP BY 1 ORDER BY 1""").toPandas().pipe(fl)
    deb_all = spark.sql("""
        SELECT date_trunc('MONTH', rejected_at) AS mes, count(*) AS rechazos
        FROM silver.payments WHERE rejection_reason = 'FONDOS_INSUFICIENTES' GROUP BY 1 ORDER BY 1""").toPandas().pipe(fl)
    act = spark.sql("""
        SELECT activity, sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) AS mora
        FROM gold.portfolio_snapshot WHERE snapshot_date = (SELECT max(snapshot_date) FROM gold.portfolio_snapshot)
        GROUP BY 1 ORDER BY 2""").toPandas().pipe(fl)
    last = mora.iloc[-1]
    mora.to_csv(OUT / "datos" / "mora_mensual.csv", index=False)

    fig = plt.figure(figsize=(16, 10.5), dpi=150)
    gs = fig.add_gridspec(2, 3, hspace=0.45, wspace=0.28, top=0.86, bottom=0.11, left=0.05, right=0.98)
    fig.suptitle("AndesCrédito · análisis local con Spark sobre los datos simulados", x=0.05, ha="left", fontsize=20,
                 fontweight="bold")
    fig.text(0.05, 0.905, f"SQL real del repo (silver.payments · dim_prestamos · portfolio_snapshot) · "
             f"{int(last.prestamos):,} préstamos vigentes al {last.snapshot_date:%d/%m/%Y} · ".replace(",", ".") +
             f"saldo ${last.saldo / 1e9:.1f} mil millones · vista previa antes de Databricks".replace(".", ",", 1),
             fontsize=11.5, color=GRAY)

    ax = fig.add_subplot(gs[0, :2])
    x = mora.snapshot_date
    ax.plot(x, mora.mora, color=RED, lw=3, label="Mora oficial (saldo +30 días / saldo)")
    ax.plot(x, mora.mora_cantidad, color=GRAY, lw=2, ls="--", label="'Mora' contando préstamos (lo que dijo Genie, #6)")
    ax.fill_between(x, mora.mora, alpha=0.08, color=RED)
    for d_, v in zip(x, mora.mora, strict=False):
        if d_.month in (7, 11) and d_.year == 2026:
            ax.annotate(f"{v:.1%}".replace(".", ","), (d_, v), textcoords="offset points", xytext=(0, 9), ha="center",
                        fontsize=11, fontweight="bold", color=RED)
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    jul = mora[mora.snapshot_date == date(2026, 7, 31)].mora.iloc[0]
    ax.set_title(f"La mora oficial pasa de {jul:.1%} (jul) a {last.mora:.1%} (hoy)".replace(".", ","))
    ax.legend(loc="upper left", frameon=False, fontsize=10)

    ax = fig.add_subplot(gs[0, 2])
    ax.barh(act.activity, act.mora, color=[RED if v == act.mora.max() else "#adb5bd" for v in act.mora])
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_title("Mora por actividad (hoy)")
    ax.grid(axis="y", visible=False)

    ax = fig.add_subplot(gs[1, 0])
    for pol, color in (("v1", BLUE), ("v2", RED)):
        c = coh3[coh3.policy_version == pol]
        ax.bar(c.cosecha, c.mora30, width=22, color=color, label=f"política {pol}")
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.set_title("Cosechas: mora 30+ / originado a los 4 meses")
    ax.legend(frameon=False, fontsize=10)
    ax.tick_params(axis="x", rotation=45)

    ax = fig.add_subplot(gs[1, 1])
    lbl = [m.strftime("%b-%y") for m in deb.mes]
    ax.bar(lbl, deb.sin_fondos, color="#ced4da", label="FONDOS_INSUFICIENTES (cliente sin saldo)")
    ax.bar(lbl, deb.error_banco, bottom=deb.sin_fondos, color=BLUE, label="ERROR_ARCHIVO_DEBITO (falla del banco)")
    ax.set_title("Débitos automáticos rechazados por mes")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{int(v):,}".replace(",", ".")))
    ax.grid(axis="x", visible=False)

    ax = fig.add_subplot(gs[1, 2])
    for pol, color in (("v1", BLUE), ("v2", RED)):
        c = coh[coh.policy_version == pol]
        ax.plot(c.mob, c.mora30, color=color, lw=3, marker="o", label=f"cosechas {pol}")
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
    ax.set_xlabel("meses en libros (MOB)")
    ax.set_title("Mismo MOB: v2 peor (mezcla causas, ver caso 1)")
    ax.legend(frameon=False, fontsize=10)

    fig.text(0.05, 0.015, "Datos simulados (generators/, escenario ciego) + economía real (INDEC). "
             "Reproducible: python scripts/local_lakehouse.py",
             fontsize=9.5, color=GRAY)
    path = OUT / "11-analisis-local.png"
    fig.savefig(path)
    print(f"gráficos → {path}")
    print(mora[["snapshot_date", "mora", "mora_cantidad", "mora_v1", "mora_v2"]].tail(6).to_string(index=False))
    _ = (coh, deb_all, TEAL)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing", default="data/landing")
    ap.add_argument("--events", default="data/eventhub_local")
    ap.add_argument("--start", default="2025-09-30")
    a = ap.parse_args()
    import shutil

    from pyspark.sql import SparkSession

    shutil.rmtree(ROOT / "data" / "spark-warehouse", ignore_errors=True)  # cada corrida arranca de cero
    spark = (SparkSession.builder.master("local[4]").appName("andes-local-lakehouse")
             .config("spark.driver.memory", "4g").config("spark.sql.shuffle.partitions", "8")
             .config("spark.sql.session.timeZone", "UTC").config("spark.ui.enabled", "false")
             .config("spark.sql.warehouse.dir", str(ROOT / "data" / "spark-warehouse")).getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    (OUT / "datos").mkdir(parents=True, exist_ok=True)
    build(spark, Path(a.landing), Path(a.events))
    last = spark.sql("SELECT to_date(from_utc_timestamp(max(approved_at), 'America/Argentina/Buenos_Aires')) AS d "
                     "FROM silver.payments").first().d
    snapshot(spark, month_ends(date.fromisoformat(a.start), last))
    charts(spark)
