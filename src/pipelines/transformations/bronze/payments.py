"""Bronze: eventos del procesador de pagos.

Dos fuentes, una sola tabla (append flows, no UNION):
- ``payments_files``: export histórico + modo Free Edition (Auto Loader sobre landing).
- ``payments_eventhubs``: los webhooks en vivo que la API publica en Event Hubs,
  leídos con el protocolo Kafka. Solo se define si ``payments_eventhubs_enabled``.

Bronze guarda TODO tal cual llega, duplicados incluidos (sirven para medir la
entrega "al menos una vez" del procesador). La idempotencia se resuelve en silver.
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

LANDING = spark.conf.get("landing_root")  # noqa: F821
EH_ENABLED = spark.conf.get("payments_eventhubs_enabled", "false").lower() == "true"  # noqa: F821

# Contrato: docs/contratos-de-datos/pagos.yml. Montos en DECIMAL(18,2), nunca double (incidente #3).
PAYMENT_SCHEMA = (
    "event_id STRING, payment_id STRING, event_type STRING, loan_id BIGINT, installment_id BIGINT, "
    "client_id BIGINT, amount DECIMAL(18,2), currency STRING, channel STRING, bank STRING, reason STRING, "
    "event_ts TIMESTAMP, sent_at TIMESTAMP, received_at TIMESTAMP"
)

dp.create_streaming_table(
    name="payment_events",
    comment="Eventos de pago crudos (aprobado/rechazado/revertido) tal como los entrega el procesador.",
    cluster_by=["event_ts"],
    expect_all={
        "tiene_event_id": "event_id IS NOT NULL",
        "tipo_valido": "event_type IN ('payment.approved', 'payment.rejected', 'payment.reversed')",
        "monto_positivo": "amount > 0",
        "sin_datos_rescatados": "_rescued_data IS NULL",
    },
)


@dp.append_flow(target="payment_events", name="payments_files")
def payments_files():
    return (
        spark.readStream.format("cloudFiles")  # noqa: F821
        .option("cloudFiles.format", "json")
        .option("rescuedDataColumn", "_rescued_data")
        .schema(PAYMENT_SCHEMA)
        .load(f"{LANDING}/payments")
        .withColumn("_source", F.lit("files"))
        .withColumn("_file", F.col("_metadata.file_path"))
        .withColumn("_ingested_at", F.current_timestamp())
    )


if EH_ENABLED:
    EH_NAMESPACE = spark.conf.get("eventhubs_namespace")  # noqa: F821
    EH_TOPIC = spark.conf.get("eventhubs_topic", "pagos")  # noqa: F821
    SCOPE = spark.conf.get("secret_scope", "andes-credito")  # noqa: F821

    @dp.append_flow(target="payment_events", name="payments_eventhubs")
    def payments_eventhubs():
        from databricks.sdk.runtime import dbutils

        conn = dbutils.secrets.get(SCOPE, "eventhub-connection-string")
        jaas = (
            "kafkashaded.org.apache.kafka.common.security.plain.PlainLoginModule required "
            f'username="$ConnectionString" password="{conn}";'
        )
        raw = (
            spark.readStream.format("kafka")  # noqa: F821
            .option("kafka.bootstrap.servers", f"{EH_NAMESPACE}.servicebus.windows.net:9093")
            .option("subscribe", EH_TOPIC)
            .option("kafka.security.protocol", "SASL_SSL")
            .option("kafka.sasl.mechanism", "PLAIN")
            .option("kafka.sasl.jaas.config", jaas)
            .option("startingOffsets", "earliest")
            .option("failOnDataLoss", "false")  # Event Hubs Basic retiene 1 día
            .option("maxOffsetsPerTrigger", 50000)
            .load()
        )
        parsed = raw.select(
            F.from_json(F.col("value").cast("string"), PAYMENT_SCHEMA).alias("e"),
            F.col("value").cast("string").alias("_raw"),
        )
        return parsed.select(
            "e.*",
            F.when(F.col("e.event_id").isNull(), F.col("_raw")).alias("_rescued_data"),
            F.lit("eventhubs").alias("_source"),
            F.lit(None).cast("string").alias("_file"),
            F.current_timestamp().alias("_ingested_at"),
        )
