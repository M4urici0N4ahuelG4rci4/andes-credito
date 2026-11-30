-- Silver: gestiones, buró y tickets.

CREATE OR REFRESH STREAMING TABLE silver.collection_actions
COMMENT 'Gestiones de cobranza deduplicadas (una fila por action_id).';

CREATE FLOW collection_actions_cdc AS AUTO CDC INTO silver.collection_actions
FROM STREAM(collection_actions)
KEYS (action_id)
SEQUENCE BY STRUCT(updated_at, _extracted_at)
COLUMNS * EXCEPT (_rescued_data, _file, _ingested_at)
STORED AS SCD TYPE 1;

-- Último informe vigente por DNI (lo usa el job del buró como caché).
CREATE OR REFRESH MATERIALIZED VIEW silver.bureau_reports
COMMENT 'Último informe del buró por DNI. Base de la caché: no se vuelve a consultar dentro de 180 días.'
AS
SELECT dni,
       max_by(score, _queried_at)                  AS score,
       max_by(situacion_bcra, _queried_at)         AS situacion_bcra,
       max_by(cantidad_deudas, _queried_at)        AS cantidad_deudas,
       max_by(deuda_total, _queried_at)            AS deuda_total,
       max_by(cheques_rechazados_12m, _queried_at) AS cheques_rechazados_12m,
       max(_queried_at)                            AS queried_at,
       count(*)                                    AS times_queried,
       sum(_query_cost)                            AS total_cost_ars
FROM bureau_reports
GROUP BY dni;

CREATE OR REFRESH STREAMING TABLE ops.tickets
COMMENT 'Tickets de las áreas de negocio al equipo de datos (estado actual).';

CREATE FLOW tickets_cdc AS AUTO CDC INTO ops.tickets
FROM STREAM(ticket_events)
KEYS (ticket_id)
IGNORE NULL UPDATES
SEQUENCE BY event_ts
COLUMNS * EXCEPT (_ingested_at)
STORED AS SCD TYPE 1;
