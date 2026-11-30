-- Gold (dentro del pipeline): tablas de consumo que se recalculan en cada refresh.
-- El snapshot diario de cartera y lo que depende de él (roll rates, cosechas,
-- priorización) vive en src/sql y lo corre el job (ver README, "por qué el
-- snapshot no es una materialized view").

CREATE OR REFRESH MATERIALIZED VIEW gold.dim_prestamos
CLUSTER BY (loan_id)
COMMENT 'Dimensión préstamo: atributos de originación, cliente (sin PII) y cobro. Una fila por préstamo vigente.'
AS
SELECT
  l.loan_id,
  l.client_id,
  l.application_id,
  l.principal,
  l.annual_rate,
  l.term_months,
  l.disbursed_at,
  date_trunc('MONTH', l.disbursed_at)::DATE                          AS cosecha,
  l.status                                                           AS status_core,
  l.collection_channel,
  l.bank,
  a.policy_version,
  a.origin_channel,
  a.bureau_score,
  CASE WHEN a.bureau_score < 540 THEN '1. <540'
       WHEN a.bureau_score < 600 THEN '2. 540-599'
       WHEN a.bureau_score < 660 THEN '3. 600-659'
       WHEN a.bureau_score < 720 THEN '4. 660-719'
       ELSE '5. 720+' END                                            AS score_band,
  CASE WHEN l.principal < 300000 THEN '1. <300k'
       WHEN l.principal < 700000 THEN '2. 300k-700k'
       WHEN l.principal < 1000000 THEN '3. 700k-1M'
       ELSE '4. 1M+' END                                             AS amount_band,
  c.segment,
  c.activity,
  c.province
FROM silver.loans l
JOIN silver.applications a ON a.application_id = l.application_id
JOIN silver.clients c ON c.client_id = l.client_id;

CREATE OR REFRESH MATERIALIZED VIEW gold.pagos_diarios
COMMENT 'Pagos por día (hora Argentina), canal y banco: aprobados, rechazados, revertidos y tasa de rechazo del débito.'
AS
SELECT
  to_date(from_utc_timestamp(coalesce(approved_at, rejected_at), 'America/Argentina/Buenos_Aires')) AS fecha,
  coalesce(channel, 'DEBITO_AUTOMATICO')                                       AS canal,
  bank                                                                         AS banco,
  count(*) FILTER (WHERE status IN ('APROBADO', 'REVERTIDO'))                  AS pagos_aprobados,
  count(*) FILTER (WHERE status = 'RECHAZADO')                                 AS intentos_rechazados,
  count(*) FILTER (WHERE status = 'REVERTIDO')                                 AS pagos_revertidos,
  count(*) FILTER (WHERE rejection_reason = 'ERROR_ARCHIVO_DEBITO')            AS rechazos_error_banco,
  count(*) FILTER (WHERE rejection_reason = 'FONDOS_INSUFICIENTES')            AS rechazos_sin_fondos,
  coalesce(sum(amount) FILTER (WHERE status = 'APROBADO'), 0)                  AS monto_cobrado_neto,
  coalesce(sum(amount) FILTER (WHERE status = 'REVERTIDO'), 0)                 AS monto_revertido,
  sum(duplicate_deliveries)                                                    AS entregas_duplicadas
FROM silver.payments
GROUP BY ALL;

CREATE OR REFRESH MATERIALIZED VIEW gold.promesas_pago
COMMENT 'Promesas de pago y si se cumplieron: pago aprobado (no revertido) del préstamo entre la gestión y 2 días después de la fecha prometida, por al menos el 90% del monto.'
AS
WITH pagos AS (
  SELECT loan_id, approved_at, amount FROM silver.payments WHERE status = 'APROBADO'
)
SELECT
  p.action_id,
  p.loan_id,
  p.client_id,
  p.collector_id,
  p.collector_name,
  p.collector_team,
  to_date(from_utc_timestamp(p.action_ts, 'America/Argentina/Buenos_Aires'))           AS fecha_gestion,
  p.promise_date                                                                       AS fecha_promesa,
  p.promise_amount                                                                     AS monto_prometido,
  coalesce(sum(pg.amount), 0)                                                          AS monto_pagado_en_ventana,
  CASE
    WHEN p.promise_date IS NULL THEN 'SIN_DATOS'
    WHEN p.promise_date + 2 >= current_date() AND coalesce(sum(pg.amount), 0) < 0.9 * p.promise_amount THEN 'PENDIENTE'
    WHEN coalesce(sum(pg.amount), 0) >= 0.9 * p.promise_amount THEN 'CUMPLIDA'
    ELSE 'INCUMPLIDA'
  END                                                                                  AS estado_promesa
FROM silver.payment_promises p
LEFT JOIN pagos pg
  ON pg.loan_id = p.loan_id
 AND pg.approved_at >= p.action_ts
 AND to_date(from_utc_timestamp(pg.approved_at, 'America/Argentina/Buenos_Aires')) <= p.promise_date + 2
GROUP BY p.action_id, p.loan_id, p.client_id, p.collector_id, p.collector_name, p.collector_team,
         p.action_ts, p.promise_date, p.promise_amount;

CREATE OR REFRESH MATERIALIZED VIEW gold.costos_buro_diario
COMMENT 'Costo diario del buró: consultas, intentos, fallas y pesos gastados (incidente #4).'
AS
SELECT
  to_date(from_utc_timestamp(run_ts, 'America/Argentina/Buenos_Aires')) AS fecha,
  count(*)                    AS corridas,
  sum(pending)                AS dnis_pendientes,
  sum(queried)                AS consultas_ok,
  sum(attempts)               AS intentos,
  sum(failures)               AS fallas,
  sum(cost_ars)               AS costo_informado_ars,
  sum(attempts) * 350.00      AS costo_estimado_por_intentos_ars
FROM bureau_runs
GROUP BY 1;

CREATE OR REFRESH MATERIALIZED VIEW ops.conciliacion_core
COMMENT 'Conciliación por extracción: lo que dice el core (archivo de control) vs. lo que hay en silver.'
AS
WITH ctl AS (
  SELECT extracted_at, tables FROM core_control
  QUALIFY row_number() OVER (ORDER BY extracted_at DESC) = 1
)
SELECT 'loans' AS tabla,
       ctl.tables['loans'].count              AS core_filas,
       (SELECT count(*) FROM silver.loans)    AS silver_filas,
       ctl.tables['loans'].sum                AS core_suma,
       (SELECT sum(principal) FROM silver.loans) AS silver_suma,
       ctl.extracted_at
FROM ctl
UNION ALL
SELECT 'installments', ctl.tables['installments'].count, (SELECT count(*) FROM silver.installments),
       ctl.tables['installments'].sum, (SELECT sum(total_amount) FROM silver.installments), ctl.extracted_at
FROM ctl
UNION ALL
SELECT 'installments_paid_vs_payments', NULL, NULL,
       ctl.tables['installments'].paid_amount_sum,
       (SELECT sum(p.amount) FROM silver.payments p JOIN silver.installments i USING (installment_id)
        WHERE p.status = 'APROBADO'),
       ctl.extracted_at
FROM ctl
UNION ALL
SELECT 'clients', ctl.tables['clients'].count, (SELECT count(*) FROM silver.clients), NULL, NULL, ctl.extracted_at
FROM ctl;
