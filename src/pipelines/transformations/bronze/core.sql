-- Bronze: cambios del core de préstamos (Postgres) que deja el job extract_core.
-- Cada fila es un UPSERT o DELETE (_op). Esquema explícito = contrato
-- (docs/contratos-de-datos/core.yml). Lo que no encaja va a _rescued_data.

CREATE OR REFRESH STREAMING TABLE core_clients (
  CONSTRAINT tiene_clave EXPECT (client_id IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT dni_valido EXPECT (_op = 'DELETE' OR dni RLIKE '^[0-9]{7,9}$'),
  CONSTRAINT sin_datos_rescatados EXPECT (_rescued_data IS NULL)
)
COMMENT 'CDC de core.clients (contiene PII: solo data engineering)'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/core/clients',
  format => 'json',
  schema => 'client_id BIGINT, dni STRING, full_name STRING, email STRING, phone STRING, birth_date DATE,
             province STRING, segment STRING, activity STRING, created_at TIMESTAMP, updated_at TIMESTAMP,
             _op STRING, _extracted_at TIMESTAMP',
  rescuedDataColumn => '_rescued_data'
);

CREATE OR REFRESH STREAMING TABLE core_applications (
  CONSTRAINT tiene_clave EXPECT (application_id IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT monto_en_rango EXPECT (_op = 'DELETE' OR requested_amount BETWEEN 100000 AND 1500000),
  CONSTRAINT sin_datos_rescatados EXPECT (_rescued_data IS NULL)
)
COMMENT 'CDC de core.applications (solicitudes y decisión de crédito)'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/core/applications',
  format => 'json',
  schema => 'application_id BIGINT, client_id BIGINT, requested_amount DECIMAL(18,2), term_months INT,
             origin_channel STRING, policy_version STRING, bureau_score INT, decision STRING,
             rejection_reason STRING, created_at TIMESTAMP, updated_at TIMESTAMP, _op STRING, _extracted_at TIMESTAMP',
  rescuedDataColumn => '_rescued_data'
);

CREATE OR REFRESH STREAMING TABLE core_loans (
  CONSTRAINT tiene_clave EXPECT (loan_id IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT capital_positivo EXPECT (_op = 'DELETE' OR principal > 0),
  CONSTRAINT sin_datos_rescatados EXPECT (_rescued_data IS NULL)
)
COMMENT 'CDC de core.loans. Los préstamos anulados llegan como _op = DELETE (outbox del core)'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/core/loans',
  format => 'json',
  schema => 'loan_id BIGINT, application_id BIGINT, client_id BIGINT, principal DECIMAL(18,2),
             annual_rate DECIMAL(7,4), term_months INT, disbursed_at DATE, status STRING,
             collection_channel STRING, bank STRING, created_at TIMESTAMP, updated_at TIMESTAMP,
             _op STRING, _extracted_at TIMESTAMP',
  rescuedDataColumn => '_rescued_data'
);

CREATE OR REFRESH STREAMING TABLE core_installments (
  CONSTRAINT tiene_clave EXPECT (installment_id IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT cuota_cuadra EXPECT (_op = 'DELETE' OR total_amount = principal_amount + interest_amount),
  CONSTRAINT sin_datos_rescatados EXPECT (_rescued_data IS NULL)
)
COMMENT 'CDC de core.installments (cronograma de cuotas y su estado en el core)'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/core/installments',
  format => 'json',
  schema => 'installment_id BIGINT, loan_id BIGINT, installment_number INT, due_date DATE,
             principal_amount DECIMAL(18,2), interest_amount DECIMAL(18,2), total_amount DECIMAL(18,2),
             paid_amount DECIMAL(18,2), status STRING, paid_at TIMESTAMP, updated_at TIMESTAMP,
             _op STRING, _extracted_at TIMESTAMP',
  rescuedDataColumn => '_rescued_data'
);

-- Archivo de control de cada extracción: conteos y sumas del core para conciliar.
CREATE OR REFRESH STREAMING TABLE core_control
COMMENT 'Conteos y sumas del core en cada extracción (base de la conciliación)'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/core/_control',
  format => 'json',
  schema => 'extracted_at TIMESTAMP,
             tables MAP<STRING, STRUCT<count: BIGINT, sum: DECIMAL(20,2), sum_column: STRING, paid_amount_sum: DECIMAL(20,2)>>'
);
