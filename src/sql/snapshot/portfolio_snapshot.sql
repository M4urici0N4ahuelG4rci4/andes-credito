-- Snapshot de cartera para cada día entre ${start_date} y ${end_date}.
--
-- Estado "a la fecha de corte" = fin del día en Argentina. Se reconstruye desde
-- los EVENTOS de pago (aprobado / revertido con su timestamp), no desde el estado
-- actual del core: así un reverso que llega 3 días tarde corrige los días que
-- afectó cuando se reprocesa la ventana (incidente #2).
--
-- Reglas (iguales a src/andes_credito/rules.py, verificadas por tests):
--   cuota pagada      : pagos aprobados y no revertidos al corte >= total de la cuota
--   saldo de capital  : capital de las cuotas no pagadas
--   dpd               : días desde el vencimiento impago más antiguo (0 si vence hoy o después)
--   bucket            : AL_DIA, 1-30, 31-60, 61-90, 90+
WITH cutoffs AS (
  SELECT snapshot_date,
         to_utc_timestamp(CAST(date_add(snapshot_date, 1) AS TIMESTAMP), 'America/Argentina/Buenos_Aires') AS cutoff_ts
  FROM (SELECT explode(sequence(DATE'${start_date}', DATE'${end_date}', INTERVAL 1 DAY)) AS snapshot_date)
),
pay AS (
  SELECT installment_id, amount, approved_at, reversed_at
  FROM ${catalog}.silver.payments
  WHERE approved_at IS NOT NULL
),
inst_day AS (
  SELECT c.snapshot_date,
         i.loan_id,
         i.installment_id,
         i.due_date,
         i.principal_amount,
         i.total_amount,
         coalesce(sum(p.amount) FILTER (WHERE p.approved_at < c.cutoff_ts
                                          AND (p.reversed_at IS NULL OR p.reversed_at >= c.cutoff_ts)), 0) AS paid_asof
  FROM cutoffs c
  JOIN ${catalog}.gold.dim_prestamos d ON d.disbursed_at <= c.snapshot_date
  JOIN ${catalog}.silver.installments i ON i.loan_id = d.loan_id
  LEFT JOIN pay p ON p.installment_id = i.installment_id
  GROUP BY c.snapshot_date, i.loan_id, i.installment_id, i.due_date, i.principal_amount, i.total_amount
),
loan_day AS (
  SELECT snapshot_date,
         loan_id,
         coalesce(sum(principal_amount) FILTER (WHERE paid_asof < total_amount), 0)               AS outstanding_principal,
         coalesce(sum(total_amount - paid_asof)
                    FILTER (WHERE due_date < snapshot_date AND paid_asof < total_amount), 0)       AS overdue_amount,
         count(*) FILTER (WHERE due_date < snapshot_date AND paid_asof < total_amount)            AS overdue_installments,
         min(due_date) FILTER (WHERE due_date < snapshot_date AND paid_asof < total_amount)       AS oldest_unpaid_due
  FROM inst_day
  GROUP BY snapshot_date, loan_id
)
SELECT
  l.snapshot_date,
  l.loan_id,
  d.client_id,
  d.cosecha,
  CAST(months_between(date_trunc('MONTH', l.snapshot_date), d.cosecha) AS INT)              AS months_on_book,
  d.principal,
  CAST(l.outstanding_principal AS DECIMAL(18,2))                                            AS outstanding_principal,
  CAST(l.overdue_amount AS DECIMAL(18,2))                                                   AS overdue_amount,
  CAST(l.overdue_installments AS INT)                                                       AS overdue_installments,
  coalesce(datediff(l.snapshot_date, l.oldest_unpaid_due), 0)                               AS dpd,
  CASE
    WHEN l.oldest_unpaid_due IS NULL THEN 'AL_DIA'
    WHEN datediff(l.snapshot_date, l.oldest_unpaid_due) <= 30 THEN '1-30'
    WHEN datediff(l.snapshot_date, l.oldest_unpaid_due) <= 60 THEN '31-60'
    WHEN datediff(l.snapshot_date, l.oldest_unpaid_due) <= 90 THEN '61-90'
    ELSE '90+'
  END                                                                                       AS bucket,
  coalesce(datediff(l.snapshot_date, l.oldest_unpaid_due), 0) > 30                          AS en_mora,
  d.collection_channel,
  d.bank,
  d.policy_version,
  d.origin_channel,
  d.score_band,
  d.amount_band,
  d.segment,
  d.activity,
  d.province,
  current_timestamp()                                                                       AS computed_at
FROM loan_day l
JOIN ${catalog}.gold.dim_prestamos d ON d.loan_id = l.loan_id
WHERE l.outstanding_principal > 0
