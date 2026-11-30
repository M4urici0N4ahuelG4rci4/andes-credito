"""Silver: promesas de pago extraídas del texto libre de las gestiones con ai_extract.

Streaming → cada nota se procesa UNA vez (las AI Functions cuestan por llamada).
Se deduplica por action_id dentro de un watermark porque bronze puede traer la
misma gestión dos veces (solapamiento del watermark de la API).
"""

from pyspark import pipelines as dp
from pyspark.sql import functions as F

EXTRACT_SCHEMA = (
    '{"fecha_promesa": {"type": "string", "description": "Fecha prometida de pago en formato dd/mm"},'
    ' "monto_promesa": {"type": "number", "description": "Monto prometido en pesos, sin separadores de miles"},'
    ' "medio_de_pago": {"type": "enum", "labels": ["TRANSFERENCIA", "DEPOSITO", "EFECTIVO", "NO_INFORMA"]}}'
)
INSTRUCTIONS = (
    "Notas de gestores de cobranza de una fintech argentina. Los montos usan punto como separador de miles "
    "($45.300 = 45300). Si la nota dice un día de la semana y una fecha, usá la fecha."
)


@dp.table(
    name="silver.payment_promises",
    comment="Promesas de pago (fecha y monto) extraídas con ai_extract de las notas de las gestiones.",
)
@dp.expect("fecha_extraida", "promise_date IS NOT NULL")
@dp.expect("monto_extraido", "promise_amount > 0")
def payment_promises():
    actions = (
        spark.readStream.table("collection_actions")  # noqa: F821
        .where("result = 'PROMESA'")
        .withWatermark("_ingested_at", "2 hours")
        .dropDuplicatesWithinWatermark(["action_id"])
    )
    extracted = actions.withColumn(
        "x", F.expr(f"ai_extract(notes, '{EXTRACT_SCHEMA}', map('version', '2.1', 'instructions', '{INSTRUCTIONS}'))")
    )
    # ai_extract 2.1 devuelve cada campo como objeto {"value": ...}; versiones anteriores, el valor directo.
    def campo(nombre: str):
        return F.expr(f"coalesce(x:response.{nombre}.value::string, x:response.{nombre}::string)")

    # Monto en formato argentino ("$45.300" o "45300"): se dejan dígitos y coma decimal.
    monto = F.regexp_replace(F.regexp_replace(campo("monto_promesa"), r"[^0-9,]", ""), ",", ".")
    # La fecha viene sin año: se asume el año de la gestión (o el siguiente si queda antes de la gestión).
    raw_date = campo("fecha_promesa")
    d = F.to_date(F.concat(raw_date, F.lit("/"), F.year("action_ts").cast("string")), "dd/MM/yyyy")
    promise_date = F.when(d < F.to_date("action_ts"), F.add_months(d, 12)).otherwise(d)
    return extracted.select(
        "action_id",
        "loan_id",
        "client_id",
        "collector_id",
        "collector_name",
        "collector_team",
        "action_ts",
        "channel",
        "notes",
        promise_date.alias("promise_date"),
        monto.try_cast("decimal(18,2)").alias("promise_amount"),
        campo("medio_de_pago").alias("promise_method"),
        F.expr("x:error_message::string").alias("extraction_error"),
        "_ingested_at",
    )
