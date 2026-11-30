-- =====================================================================
-- Funciones de Unity Catalog. Son "herramientas" gobernadas:
--  - prob_pago: regla de negocio de cobranzas (la usan vista y Genie).
--  - DataOps: el Genie Agent "DataOps" las usa para diagnosticar fallas.
-- =====================================================================

CREATE OR REPLACE FUNCTION ${catalog}.ops.prob_pago(
  on_time_ratio DOUBLE COMMENT 'Fracción de cuotas vencidas pagadas en término (hasta 3 días)',
  promises_kept_ratio DOUBLE COMMENT 'Fracción de promesas cumplidas (NULL si nunca prometió)',
  dpd INT COMMENT 'Días de atraso actuales',
  has_open_promise BOOLEAN COMMENT 'Tiene una promesa de pago vigente'
)
RETURNS DOUBLE
COMMENT 'Probabilidad de pago para priorizar cobranza. Misma fórmula que andes_credito.rules.payment_probability.'
RETURN round(greatest(0.0, least(1.0,
  CASE WHEN has_open_promise
       THEN least(1.0, (CASE WHEN promises_kept_ratio IS NULL THEN 0.15 + 0.7 * on_time_ratio
                             ELSE 0.6 * (0.15 + 0.7 * on_time_ratio) + 0.4 * promises_kept_ratio END)
                       * greatest(0.1, 1 - dpd / 120.0) + 0.1)
       ELSE (CASE WHEN promises_kept_ratio IS NULL THEN 0.15 + 0.7 * on_time_ratio
                  ELSE 0.6 * (0.15 + 0.7 * on_time_ratio) + 0.4 * promises_kept_ratio END)
            * greatest(0.1, 1 - dpd / 120.0)
  END)), 4);

-- ---------------------------------------------------------------- DataOps
CREATE OR REPLACE FUNCTION ${catalog}.ops.ultimas_fallas_de_job(nombre_job STRING COMMENT 'Nombre o parte del nombre del job')
RETURNS TABLE (job_name STRING, run_id BIGINT, inicio TIMESTAMP, fin TIMESTAMP, result_state STRING,
               termination_code STRING, trigger_type STRING)
COMMENT 'Últimas 10 corridas NO exitosas de los jobs cuyo nombre contiene el texto dado (system.lakeflow).'
RETURN
  WITH jobs AS (
    SELECT workspace_id, job_id, name
    FROM system.lakeflow.jobs
    QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
  )
  SELECT j.name, r.run_id, r.period_start_time, r.period_end_time, r.result_state, r.termination_code, r.trigger_type
  FROM system.lakeflow.job_run_timeline r
  JOIN jobs j ON j.workspace_id = r.workspace_id AND j.job_id = r.job_id
  WHERE lower(j.name) LIKE concat('%', lower(nombre_job), '%')
    AND r.result_state IS NOT NULL
    AND r.result_state NOT IN ('SUCCEEDED', 'SUCCESS')
  ORDER BY r.period_start_time DESC
  LIMIT 10;

CREATE OR REPLACE FUNCTION ${catalog}.ops.tareas_fallidas(horas INT COMMENT 'Ventana hacia atrás, en horas')
RETURNS TABLE (job_name STRING, task_key STRING, run_id BIGINT, inicio TIMESTAMP, result_state STRING,
               termination_code STRING)
COMMENT 'Tareas de jobs que fallaron en las últimas N horas, con su código de terminación.'
RETURN
  WITH jobs AS (
    SELECT workspace_id, job_id, name
    FROM system.lakeflow.jobs
    QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
  )
  SELECT j.name, t.task_key, t.job_run_id, t.period_start_time, t.result_state, t.termination_code
  FROM system.lakeflow.job_task_run_timeline t
  JOIN jobs j ON j.workspace_id = t.workspace_id AND j.job_id = t.job_id
  WHERE t.period_start_time >= current_timestamp() - make_interval(0, 0, 0, 0, horas)
    AND t.result_state IS NOT NULL
    AND t.result_state NOT IN ('SUCCEEDED', 'SUCCESS')
  ORDER BY t.period_start_time DESC;

CREATE OR REPLACE FUNCTION ${catalog}.ops.frescura_de_tablas()
RETURNS TABLE (tabla STRING, ultimo_dato TIMESTAMP, horas_de_atraso DOUBLE, sla_horas DOUBLE, estado STRING)
COMMENT 'Frescura de las tablas clave según el último control de calidad (OK / WARN / FAIL contra su SLA).'
RETURN
  SELECT target,
         try_cast(get_json_object(details, '$.ultimo_dato') AS TIMESTAMP),
         try_cast(observed AS DOUBLE),
         try_cast(expected AS DOUBLE),
         status
  FROM ${catalog}.ops.data_quality_results
  WHERE check_name = 'frescura'
  QUALIFY row_number() OVER (PARTITION BY target ORDER BY run_ts DESC) = 1;

CREATE OR REPLACE FUNCTION ${catalog}.ops.controles_fallidos(horas INT COMMENT 'Ventana hacia atrás, en horas')
RETURNS TABLE (run_ts TIMESTAMP, check_name STRING, target STRING, status STRING, observed STRING, expected STRING,
               details STRING)
COMMENT 'Controles de calidad en WARN o FAIL en las últimas N horas (conciliación, duplicados, rescued data, expectations).'
RETURN
  SELECT run_ts, check_name, target, status, observed, expected, details
  FROM ${catalog}.ops.data_quality_results
  WHERE status <> 'OK' AND run_ts >= current_timestamp() - make_interval(0, 0, 0, 0, horas)
  ORDER BY run_ts DESC;

CREATE OR REPLACE FUNCTION ${catalog}.ops.costo_dbu_por_job(dias INT COMMENT 'Ventana hacia atrás, en días')
RETURNS TABLE (job_name STRING, dbus DOUBLE, costo_usd_lista DOUBLE)
COMMENT 'DBUs y costo aproximado (precio de lista) por job en los últimos N días (system.billing).'
RETURN
  WITH jobs AS (
    SELECT workspace_id, job_id, name
    FROM system.lakeflow.jobs
    QUALIFY row_number() OVER (PARTITION BY workspace_id, job_id ORDER BY change_time DESC) = 1
  )
  SELECT coalesce(j.name, u.usage_metadata.job_id) AS job_name,
         sum(u.usage_quantity) AS dbus,
         sum(u.usage_quantity * lp.pricing.default) AS costo_usd_lista
  FROM system.billing.usage u
  LEFT JOIN system.billing.list_prices lp
    ON lp.sku_name = u.sku_name AND u.usage_end_time >= lp.price_start_time
   AND (lp.price_end_time IS NULL OR u.usage_end_time < lp.price_end_time)
  LEFT JOIN jobs j ON j.job_id = u.usage_metadata.job_id AND j.workspace_id = u.workspace_id
  WHERE u.usage_metadata.job_id IS NOT NULL
    AND u.usage_date >= current_date() - dias
  GROUP BY 1
  ORDER BY dbus DESC;
