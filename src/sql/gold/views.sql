-- =====================================================================
-- Vistas gold sobre el snapshot de cartera + Metric View de mora oficial.
-- Las corre el job (bootstrap y después de cada deploy). Idempotente.
-- =====================================================================

-- Cortes de fin de mes (y el último día disponible del mes en curso)
CREATE OR REPLACE VIEW ${catalog}.gold.cartera_cierres AS
SELECT s.*,
       s.snapshot_date = last_day(s.snapshot_date) AS es_cierre_de_mes
FROM ${catalog}.gold.portfolio_snapshot s
WHERE s.snapshot_date = last_day(s.snapshot_date)
   OR s.snapshot_date = (SELECT max(snapshot_date) FROM ${catalog}.gold.portfolio_snapshot);

-- Roll rates: de cada bucket a fin de mes M, a qué bucket pasó a fin de M+1.
CREATE OR REPLACE VIEW ${catalog}.gold.roll_rates
COMMENT 'Matriz de transición mensual entre buckets de mora (por cantidad y por saldo). CANCELADO = ya no tiene saldo.'
AS
WITH me AS (
  SELECT snapshot_date, loan_id, bucket, outstanding_principal
  FROM ${catalog}.gold.portfolio_snapshot
  WHERE snapshot_date = last_day(snapshot_date)
),
pairs AS (
  SELECT a.snapshot_date                        AS mes_desde,
         a.bucket                               AS bucket_desde,
         coalesce(b.bucket, 'CANCELADO')        AS bucket_hasta,
         a.outstanding_principal                AS saldo_desde
  FROM me a
  LEFT JOIN me b ON b.loan_id = a.loan_id AND b.snapshot_date = last_day(add_months(a.snapshot_date, 1))
  WHERE last_day(add_months(a.snapshot_date, 1)) <= (SELECT max(snapshot_date) FROM me)
)
SELECT mes_desde,
       bucket_desde,
       bucket_hasta,
       count(*)                                                                         AS prestamos,
       sum(saldo_desde)                                                                 AS saldo,
       count(*) / sum(count(*)) OVER (PARTITION BY mes_desde, bucket_desde)             AS pct_prestamos,
       sum(saldo_desde) / sum(sum(saldo_desde)) OVER (PARTITION BY mes_desde, bucket_desde) AS pct_saldo
FROM pairs
GROUP BY mes_desde, bucket_desde, bucket_hasta;

-- Cosechas (vintage): mora 30+ y 90+ sobre el monto originado, por meses en libros.
CREATE OR REPLACE VIEW ${catalog}.gold.cosechas
COMMENT 'Curvas de cosecha: saldo con más de 30 (y 90) días de atraso / monto originado de la cosecha, por mes en libros (MOB).'
AS
WITH orig AS (
  SELECT cosecha, policy_version, count(*) AS prestamos_originados, sum(principal) AS monto_originado
  FROM ${catalog}.gold.dim_prestamos
  GROUP BY cosecha, policy_version
),
me AS (
  SELECT cosecha, policy_version, months_on_book, snapshot_date,
         sum(outstanding_principal) FILTER (WHERE dpd > 30) AS saldo_mora30,
         sum(outstanding_principal) FILTER (WHERE dpd > 90) AS saldo_mora90,
         count(*) FILTER (WHERE dpd > 30)                   AS prestamos_mora30
  FROM ${catalog}.gold.portfolio_snapshot
  WHERE snapshot_date = last_day(snapshot_date)
  GROUP BY cosecha, policy_version, months_on_book, snapshot_date
)
SELECT o.cosecha,
       o.policy_version,
       me.months_on_book                                              AS mob,
       me.snapshot_date                                               AS fecha_corte,
       o.prestamos_originados,
       o.monto_originado,
       coalesce(me.saldo_mora30, 0)                                   AS saldo_mora30,
       coalesce(me.saldo_mora30, 0) / o.monto_originado               AS mora30_sobre_originado,
       coalesce(me.saldo_mora90, 0) / o.monto_originado               AS mora90_sobre_originado,
       coalesce(me.prestamos_mora30, 0) / o.prestamos_originados      AS pct_prestamos_mora30
FROM orig o
JOIN me ON me.cosecha = o.cosecha AND me.policy_version = o.policy_version;

-- Lista diaria del call center: a quién llamar primero.
CREATE OR REPLACE VIEW ${catalog}.gold.priorizacion_cobranza
COMMENT 'Préstamos con 1-90 días de atraso ordenados por recupero esperado = monto vencido × probabilidad de pago (ops.prob_pago).'
AS
WITH ultimo AS (SELECT max(snapshot_date) AS d FROM ${catalog}.gold.portfolio_snapshot),
pagos_cuota AS (
  SELECT installment_id, min(approved_at) AS approved_at, max(reversed_at) AS reversed_at
  FROM ${catalog}.silver.payments
  WHERE approved_at IS NOT NULL
  GROUP BY installment_id
),
historial AS (
  SELECT i.loan_id,
         count(*) FILTER (WHERE i.due_date < current_date())                                       AS cuotas_vencidas,
         count(*) FILTER (WHERE i.due_date < current_date() AND p.reversed_at IS NULL
                          AND to_date(from_utc_timestamp(p.approved_at, 'America/Argentina/Buenos_Aires')) <= i.due_date + 3)
                                                                                                    AS pagadas_en_termino
  FROM ${catalog}.silver.installments i
  LEFT JOIN pagos_cuota p ON p.installment_id = i.installment_id
  GROUP BY i.loan_id
),
promesas AS (
  SELECT loan_id,
         count(*) FILTER (WHERE estado_promesa IN ('CUMPLIDA', 'INCUMPLIDA')) AS promesas_vencidas,
         count(*) FILTER (WHERE estado_promesa = 'CUMPLIDA')                  AS promesas_cumplidas,
         max(estado_promesa = 'PENDIENTE')                                    AS tiene_promesa_abierta,
         max(fecha_gestion)                                                   AS ultima_gestion
  FROM ${catalog}.gold.promesas_pago
  GROUP BY loan_id
),
base AS (
  SELECT s.snapshot_date, s.loan_id, s.client_id, s.dpd, s.bucket, s.overdue_amount, s.outstanding_principal,
         s.collection_channel, s.bank, s.segment, s.activity, s.province,
         coalesce(h.pagadas_en_termino / nullif(h.cuotas_vencidas, 0), 0)                     AS on_time_ratio,
         CASE WHEN pr.promesas_vencidas > 0 THEN pr.promesas_cumplidas / pr.promesas_vencidas END AS promises_kept_ratio,
         coalesce(pr.tiene_promesa_abierta, false)                                            AS tiene_promesa_abierta,
         pr.ultima_gestion
  FROM ${catalog}.gold.portfolio_snapshot s
  JOIN ultimo u ON s.snapshot_date = u.d
  LEFT JOIN historial h ON h.loan_id = s.loan_id
  LEFT JOIN promesas pr ON pr.loan_id = s.loan_id
  WHERE s.dpd BETWEEN 1 AND 90
)
SELECT b.*,
       c.full_name                                                         AS cliente,
       c.phone                                                             AS telefono,
       ${catalog}.ops.prob_pago(b.on_time_ratio, b.promises_kept_ratio, b.dpd, b.tiene_promesa_abierta) AS prob_pago,
       CAST(b.overdue_amount * ${catalog}.ops.prob_pago(b.on_time_ratio, b.promises_kept_ratio, b.dpd,
                                                       b.tiene_promesa_abierta) AS DECIMAL(18,2)) AS recupero_esperado,
       row_number() OVER (ORDER BY b.overdue_amount * ${catalog}.ops.prob_pago(b.on_time_ratio, b.promises_kept_ratio,
                                                                             b.dpd, b.tiene_promesa_abierta) DESC) AS prioridad
FROM base b
LEFT JOIN ${catalog}.silver.clients c ON c.client_id = b.client_id;

-- La definición de Cobranzas ANTES de unificar (se deja para el postmortem del incidente #6):
-- contaban préstamos con 1+ día de atraso. No usar para reportar.
CREATE OR REPLACE VIEW ${catalog}.gold.legacy_mora_cobranzas
COMMENT 'NO USAR para reportes. Definición histórica de Cobranzas (cantidad de préstamos con 1+ días de atraso). Se conserva para explicar la diferencia con la mora oficial.'
AS
SELECT snapshot_date,
       count(*) FILTER (WHERE dpd >= 1) / count(*) AS mora_por_cantidad_1dia
FROM ${catalog}.gold.portfolio_snapshot
GROUP BY snapshot_date;

-- ---------------------------------------------------------------------
-- METRIC VIEW: la mora oficial. Una sola definición para dashboards y Genie.
-- Dueño: Riesgo (ver docs/contratos-de-datos/metricas.yml).
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.mv_cartera
WITH METRICS
LANGUAGE YAML
COMMENT 'Métricas oficiales de cartera y mora de AndesCrédito. Dueño: Riesgo. Las medidas de saldo son stock: filtrar siempre UNA Fecha de corte (por defecto la última).'
AS $$
version: 1.1
source: ${catalog}.gold.portfolio_snapshot
comment: "Mora oficial = saldo de capital con más de 30 días de atraso / saldo de capital total. Dueño: Riesgo. Las medidas de saldo y cantidad son de stock: no sumar entre fechas, filtrar una Fecha de corte."
dimensions:
  - name: Fecha de corte
    expr: snapshot_date
    comment: "Fecha del snapshot (cierre del día, hora Argentina). Para 'hoy' o 'actual' usar la máxima disponible."
    synonyms: ["fecha", "corte", "día"]
  - name: Mes de corte
    expr: DATE_TRUNC('MONTH', snapshot_date)
    comment: "Mes del snapshot. Para series mensuales filtrar además Es cierre de mes = true."
  - name: Es cierre de mes
    expr: snapshot_date = LAST_DAY(snapshot_date)
    comment: "true si la fecha de corte es el último día del mes."
  - name: Cosecha
    expr: cosecha
    comment: "Mes de originación del préstamo."
    synonyms: ["vintage", "mes de originación", "cohorte"]
  - name: Meses en libros
    expr: months_on_book
    synonyms: ["MOB", "antigüedad"]
  - name: Bucket de mora
    expr: bucket
    comment: "AL_DIA, 1-30, 31-60, 61-90, 90+ días de atraso."
    synonyms: ["tramo de mora", "bucket"]
  - name: Canal de cobro
    expr: collection_channel
    synonyms: ["medio de cobro", "canal de pago"]
  - name: Banco
    expr: bank
  - name: Política de originación
    expr: policy_version
    comment: "v1 hasta mayo 2026, v2 (más laxa: score mínimo 480) desde junio 2026."
    synonyms: ["política", "política de crédito"]
  - name: Canal de originación
    expr: origin_channel
  - name: Banda de score
    expr: score_band
    synonyms: ["score", "rango de score"]
  - name: Banda de monto
    expr: amount_band
  - name: Segmento
    expr: segment
  - name: Actividad
    expr: activity
    synonyms: ["rubro", "sector"]
  - name: Provincia
    expr: province
measures:
  - name: Saldo de capital
    expr: SUM(outstanding_principal)
    comment: "Saldo de capital vigente (stock)."
    synonyms: ["cartera", "saldo", "capital vigente"]
  - name: Saldo en mora
    expr: SUM(outstanding_principal) FILTER (WHERE dpd > 30)
    comment: "Saldo de capital de préstamos con más de 30 días de atraso."
  - name: Saldo 90+
    expr: SUM(outstanding_principal) FILTER (WHERE dpd > 90)
  - name: Mora
    expr: MEASURE(`Saldo en mora`) / MEASURE(`Saldo de capital`)
    comment: "MORA OFICIAL: saldo con más de 30 días de atraso / saldo total. NO es cantidad de préstamos."
    synonyms: ["tasa de mora", "mora oficial", "morosidad", "índice de mora", "NPL"]
  - name: Mora 90+
    expr: MEASURE(`Saldo 90+`) / MEASURE(`Saldo de capital`)
  - name: Préstamos vigentes
    expr: COUNT(1)
    synonyms: ["cantidad de préstamos", "préstamos activos"]
  - name: Préstamos en mora
    expr: COUNT(1) FILTER (WHERE dpd > 30)
  - name: Monto vencido
    expr: SUM(overdue_amount)
    comment: "Cuotas vencidas impagas (capital + interés)."
  - name: Días de atraso promedio
    expr: AVG(dpd) FILTER (WHERE dpd > 0)
$$;
