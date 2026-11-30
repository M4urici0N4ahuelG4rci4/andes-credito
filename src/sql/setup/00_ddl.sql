-- =====================================================================
-- Setup del catálogo ${catalog}: objetos que NO maneja el pipeline.
-- Lo corre el job andes_credito_bootstrap (idempotente).
-- Los esquemas raw/bronze/silver/gold/ops y el volume landing los crea el bundle.
-- =====================================================================

-- Máscara de PII: solo quien está en el grupo pii_readers (o el call center,
-- que necesita el teléfono para gestionar) ve el valor real.
CREATE OR REPLACE FUNCTION ${catalog}.ops.mask_pii(valor STRING)
RETURNS STRING
COMMENT 'Enmascara PII (DNI, nombre, email, teléfono) salvo para pii_readers y gestores de cobranza.'
RETURN CASE
  WHEN valor IS NULL THEN NULL
  WHEN is_account_group_member('pii_readers') OR is_account_group_member('cobranzas_gestores')
    OR is_member('pii_readers') OR is_member('cobranzas_gestores') THEN valor  -- grupos de cuenta o del workspace
  ELSE concat('***', right(valor, 3))
END;

CREATE TABLE IF NOT EXISTS ${catalog}.gold.portfolio_snapshot (
  snapshot_date          DATE          NOT NULL COMMENT 'Fecha de corte (fin del día, hora Argentina)',
  loan_id                BIGINT        NOT NULL,
  client_id              BIGINT        NOT NULL,
  cosecha                DATE          COMMENT 'Mes de originación (desembolso)',
  months_on_book         INT           COMMENT 'Meses desde la cosecha hasta el mes de corte',
  principal              DECIMAL(18,2) COMMENT 'Capital originado',
  outstanding_principal  DECIMAL(18,2) COMMENT 'Saldo de capital: capital de cuotas no pagadas a la fecha de corte',
  overdue_amount         DECIMAL(18,2) COMMENT 'Monto vencido impago (capital + interés) a la fecha de corte',
  overdue_installments   INT           COMMENT 'Cantidad de cuotas vencidas impagas',
  dpd                    INT           COMMENT 'Días de atraso: días desde el vencimiento impago más antiguo',
  bucket                 STRING        COMMENT 'AL_DIA, 1-30, 31-60, 61-90, 90+',
  en_mora                BOOLEAN       COMMENT 'dpd > 30 (definición oficial de Riesgo)',
  collection_channel     STRING,
  bank                   STRING,
  policy_version         STRING        COMMENT 'Política de originación: v1 (hasta may-2026) o v2 (desde jun-2026)',
  origin_channel         STRING,
  score_band             STRING,
  amount_band            STRING,
  segment                STRING,
  activity               STRING,
  province               STRING,
  computed_at            TIMESTAMP     COMMENT 'Cuándo se calculó esta fila (los reprocesos la pisan)'
)
CLUSTER BY (snapshot_date, loan_id)
COMMENT 'Snapshot diario de cartera: estado de cada préstamo vigente al cierre de cada día. Fuente de la mora oficial.'
TBLPROPERTIES ('delta.enableRowTracking' = 'true');

CREATE TABLE IF NOT EXISTS ${catalog}.ops.data_quality_results (
  run_id      STRING,
  run_ts      TIMESTAMP,
  check_name  STRING,
  target      STRING,
  status      STRING COMMENT 'OK | WARN | FAIL',
  observed    STRING,
  expected    STRING,
  details     STRING
)
COMMENT 'Resultado de cada control de calidad (conciliación, frescura, rescued data, duplicados, expectations).';

CREATE TABLE IF NOT EXISTS ${catalog}.ops.genie_eval_results (
  run_ts      TIMESTAMP,
  agent       STRING,
  question_id STRING,
  question    STRING,
  passed      BOOLEAN,
  expected    STRING,
  observed    STRING,
  generated_sql STRING
)
COMMENT 'Resultados de las preguntas de evaluación de los Genie Agents (scripts/genie_eval.py).';
