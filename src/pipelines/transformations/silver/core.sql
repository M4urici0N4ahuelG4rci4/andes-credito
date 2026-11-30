-- Silver: estado actual de cada entidad del core (SCD tipo 1) con AUTO CDC.
-- AUTO CDC resuelve: duplicados del solapamiento del watermark, eventos fuera
-- de orden (SEQUENCE BY) y borrados físicos (APPLY AS DELETE, incidente #5).

-- Clientes: con máscara de columna en la PII (la función la crea el job de setup).
CREATE OR REFRESH STREAMING TABLE silver.clients (
  client_id   BIGINT,
  dni         STRING MASK ${catalog}.ops.mask_pii,
  full_name   STRING MASK ${catalog}.ops.mask_pii,
  email       STRING MASK ${catalog}.ops.mask_pii,
  phone       STRING MASK ${catalog}.ops.mask_pii,
  birth_date  DATE,
  province    STRING,
  segment     STRING,
  activity    STRING,
  created_at  TIMESTAMP,
  updated_at  TIMESTAMP,
  _extracted_at TIMESTAMP
)
COMMENT 'Clientes (estado actual). DNI, nombre, email y teléfono enmascarados salvo para el grupo pii_readers.';

CREATE FLOW clients_cdc AS AUTO CDC INTO silver.clients
FROM STREAM(core_clients)
KEYS (client_id)
SEQUENCE BY STRUCT(updated_at, _extracted_at)
COLUMNS * EXCEPT (_op, _rescued_data, _file, _ingested_at)
STORED AS SCD TYPE 1;

CREATE OR REFRESH STREAMING TABLE silver.applications
COMMENT 'Solicitudes de crédito con la decisión, la política vigente y el score del buró al originar.';

CREATE FLOW applications_cdc AS AUTO CDC INTO silver.applications
FROM STREAM(core_applications)
KEYS (application_id)
SEQUENCE BY STRUCT(updated_at, _extracted_at)
COLUMNS * EXCEPT (_op, _rescued_data, _file, _ingested_at)
STORED AS SCD TYPE 1;

CREATE OR REFRESH STREAMING TABLE silver.loans
CLUSTER BY (loan_id)
COMMENT 'Préstamos (estado actual). Los anulados se borran (llegan como DELETE desde el outbox del core).';

CREATE FLOW loans_cdc AS AUTO CDC INTO silver.loans
FROM STREAM(core_loans)
KEYS (loan_id)
APPLY AS DELETE WHEN _op = 'DELETE'
SEQUENCE BY STRUCT(updated_at, _extracted_at)
COLUMNS * EXCEPT (_op, _rescued_data, _file, _ingested_at)
STORED AS SCD TYPE 1;

CREATE OR REFRESH STREAMING TABLE silver.installments
CLUSTER BY (loan_id)
COMMENT 'Cronograma de cuotas. paid_amount/status son los del core (referencia); la verdad de pagos es silver.payments.';

CREATE FLOW installments_cdc AS AUTO CDC INTO silver.installments
FROM STREAM(core_installments)
KEYS (installment_id)
APPLY AS DELETE WHEN _op = 'DELETE'
SEQUENCE BY STRUCT(updated_at, _extracted_at)
COLUMNS * EXCEPT (_op, _rescued_data, _file, _ingested_at)
STORED AS SCD TYPE 1;

-- Historia de estados del préstamo (SCD2) para auditoría: cuándo pasó a CANCELADO, etc.
CREATE OR REFRESH STREAMING TABLE silver.loans_history
COMMENT 'Historia de cambios de estado de cada préstamo (SCD tipo 2: __START_AT / __END_AT).';

CREATE FLOW loans_history_cdc AS AUTO CDC INTO silver.loans_history
FROM STREAM(core_loans)
KEYS (loan_id)
APPLY AS DELETE WHEN _op = 'DELETE'
SEQUENCE BY STRUCT(updated_at, _extracted_at)
COLUMNS * EXCEPT (_op, _rescued_data, _file, _ingested_at, _extracted_at)
STORED AS SCD TYPE 2
TRACK HISTORY ON status;
