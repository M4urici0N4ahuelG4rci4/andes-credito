-- Bronze: lo que traen los jobs de APIs (cobranzas y buró) y los tickets.

CREATE OR REFRESH STREAMING TABLE collection_actions (
  CONSTRAINT tiene_clave EXPECT (action_id IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT resultado_valido EXPECT (result IN ('PROMESA', 'NO_CONTESTA', 'RECHAZA', 'NUMERO_ERRONEO', 'YA_PAGO')),
  CONSTRAINT sin_datos_rescatados EXPECT (_rescued_data IS NULL)
)
COMMENT 'Gestiones de cobranza (API del call center). Puede traer repetidos por el solapamiento del watermark.'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/collections/actions',
  format => 'json',
  schema => 'action_id BIGINT, loan_id BIGINT, client_id BIGINT, collector_id BIGINT, collector_name STRING,
             collector_team STRING, action_ts TIMESTAMP, channel STRING, result STRING, notes STRING,
             updated_at TIMESTAMP, _extracted_at TIMESTAMP',
  rescuedDataColumn => '_rescued_data'
);

CREATE OR REFRESH STREAMING TABLE bureau_reports (
  CONSTRAINT tiene_dni EXPECT (dni IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT score_en_rango EXPECT (score BETWEEN 300 AND 900)
)
COMMENT 'Informes del buró de crédito (API paga). Un registro por consulta.'
AS SELECT *, _metadata.file_path AS _file, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/bureau/reports',
  format => 'json',
  schema => 'dni STRING, score INT, situacion_bcra INT, cantidad_deudas INT, deuda_total DECIMAL(18,2),
             cheques_rechazados_12m INT, consultas_ultimos_90d INT, fecha_informe DATE,
             _queried_at TIMESTAMP, _query_cost DECIMAL(18,2)',
  rescuedDataColumn => '_rescued_data'
);

CREATE OR REFRESH STREAMING TABLE bureau_runs
COMMENT 'Una fila por corrida del job del buró: consultas, intentos, fallas y costo'
AS SELECT *, _metadata.file_path AS _file, _metadata.file_modification_time AS run_ts
FROM STREAM read_files(
  '${landing_root}/bureau/runs',
  format => 'json',
  schema => 'pending BIGINT, queried BIGINT, attempts BIGINT, failures BIGINT, not_found BIGINT, cost_ars DECIMAL(18,2)'
);

CREATE OR REFRESH STREAMING TABLE ticket_events
COMMENT 'Tickets de negocio y su ciclo de vida (los abre/cierra scripts/ticket.py)'
AS SELECT *, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/ops/tickets',
  format => 'json',
  schema => 'ticket_id STRING, opened_by STRING, area STRING, priority STRING, title STRING, description STRING,
             status STRING, related_incident STRING, resolution STRING, event_ts TIMESTAMP'
);

-- Datos públicos REALES (INDEC + BCRA): la única fuente no simulada del proyecto.
CREATE OR REFRESH STREAMING TABLE macro_series (
  CONSTRAINT tiene_valor EXPECT (valor IS NOT NULL) ON VIOLATION DROP ROW
)
COMMENT 'Series públicas reales: IPC, salarios, EMAE por sector (INDEC) y tasas / tipo de cambio (BCRA)'
AS SELECT *, current_timestamp() AS _ingested_at
FROM STREAM read_files(
  '${landing_root}/public/series',
  format => 'json',
  schema => 'serie STRING, fuente STRING, fecha DATE, valor DOUBLE, _fetched_at TIMESTAMP'
);
