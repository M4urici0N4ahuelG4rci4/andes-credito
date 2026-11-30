-- Silver: un registro por payment_id. IDEMPOTENTE por construcción.
--
-- Incidente #1 (webhooks reenviados): antes se sumaban todos los eventos
-- "approved" → cuotas pagadas dos veces y mora artificialmente baja. Ahora se
-- agrupa por payment_id: llegue 1 o 5 veces el mismo evento, cuenta una vez.
--
-- Incidente #2 (reverso tardío): el estado final considera payment.reversed,
-- llegue cuando llegue. Como es una materialized view, un reverso que llega 3
-- días después cambia el estado del pago en el próximo refresh, y el job de
-- snapshot recalcula los días afectados.

CREATE OR REFRESH MATERIALIZED VIEW silver.payments (
  CONSTRAINT tiene_prestamo EXPECT (loan_id IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT monto_positivo EXPECT (amount > 0),
  CONSTRAINT reverso_posterior EXPECT (reversed_at IS NULL OR reversed_at >= approved_at),
  CONSTRAINT monto_unico EXPECT (distinct_amounts = 1)
)
CLUSTER BY (loan_id)
COMMENT 'Pagos deduplicados por payment_id con su estado final (APROBADO / RECHAZADO / REVERTIDO).'
AS
SELECT
  payment_id,
  max(loan_id)                                                         AS loan_id,
  max(installment_id)                                                  AS installment_id,
  max(client_id)                                                       AS client_id,
  max(amount)                                                          AS amount,
  count(DISTINCT amount)                                               AS distinct_amounts,
  max(channel) FILTER (WHERE event_type <> 'payment.reversed')         AS channel,
  max(bank)                                                            AS bank,
  min(event_ts) FILTER (WHERE event_type = 'payment.approved')         AS approved_at,
  min(event_ts) FILTER (WHERE event_type = 'payment.rejected')         AS rejected_at,
  min(event_ts) FILTER (WHERE event_type = 'payment.reversed')         AS reversed_at,
  max(reason)   FILTER (WHERE event_type = 'payment.rejected')         AS rejection_reason,
  max(reason)   FILTER (WHERE event_type = 'payment.reversed')         AS reversal_reason,
  CASE
    WHEN min(event_ts) FILTER (WHERE event_type = 'payment.reversed') IS NOT NULL THEN 'REVERTIDO'
    WHEN min(event_ts) FILTER (WHERE event_type = 'payment.approved') IS NOT NULL THEN 'APROBADO'
    ELSE 'RECHAZADO'
  END                                                                  AS status,
  count(*)                                                             AS events_received,
  count(DISTINCT event_id)                                             AS distinct_events,
  count(*) - count(DISTINCT event_id)                                  AS duplicate_deliveries,
  min(_ingested_at)                                                    AS first_ingested_at,
  max(_ingested_at)                                                    AS last_ingested_at
FROM payment_events
WHERE event_id IS NOT NULL
GROUP BY payment_id;
