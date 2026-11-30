-- Silver: macro real mensual (una fila por mes) con variaciones interanuales.
-- Las series diarias del BCRA se promedian por mes. Cada descarga trae la historia completa: se queda la última.

CREATE OR REFRESH MATERIALIZED VIEW silver.macro_mensual
COMMENT 'Macro real de Argentina por mes (INDEC + BCRA). Variaciones interanuales para cruzar con la mora.'
AS
WITH ultima AS (
  SELECT serie, fecha, valor
  FROM (SELECT *, row_number() OVER (PARTITION BY serie, fecha ORDER BY _fetched_at DESC) AS rn FROM macro_series)
  WHERE rn = 1
),
m AS (
  SELECT CAST(date_trunc('MONTH', fecha) AS DATE) AS mes, serie, avg(valor) AS valor
  FROM ultima
  GROUP BY 1, 2
),
p AS (
  SELECT * FROM m PIVOT (max(valor) FOR serie IN (
    'ipc' AS ipc, 'salarios_privados' AS salarios_privados, 'inflacion_mensual' AS inflacion_mensual,
    'emae_general' AS emae_general, 'emae_hoteles_restaurantes' AS emae_gastronomia, 'emae_comercio' AS emae_comercio,
    'emae_transporte' AS emae_transporte, 'emae_construccion' AS emae_construccion, 'emae_industria' AS emae_industria,
    'badlar' AS badlar, 'tasa_prestamos_personales' AS tasa_prestamos_personales,
    'tipo_cambio_mayorista' AS tipo_cambio_mayorista))
)
SELECT
  mes,
  ipc,
  inflacion_mensual,
  ipc / lag(ipc, 12) OVER (ORDER BY mes) - 1                                       AS inflacion_interanual,
  salarios_privados / ipc                                                          AS salario_real,
  (salarios_privados / ipc) / lag(salarios_privados / ipc, 12) OVER (ORDER BY mes) - 1 AS salario_real_yoy,
  emae_general / lag(emae_general, 12) OVER (ORDER BY mes) - 1                     AS emae_general_yoy,
  emae_gastronomia / lag(emae_gastronomia, 12) OVER (ORDER BY mes) - 1             AS emae_gastronomia_yoy,
  emae_comercio / lag(emae_comercio, 12) OVER (ORDER BY mes) - 1                   AS emae_comercio_yoy,
  emae_transporte / lag(emae_transporte, 12) OVER (ORDER BY mes) - 1               AS emae_transporte_yoy,
  emae_construccion / lag(emae_construccion, 12) OVER (ORDER BY mes) - 1           AS emae_construccion_yoy,
  emae_industria / lag(emae_industria, 12) OVER (ORDER BY mes) - 1                 AS emae_industria_yoy,
  badlar,
  tasa_prestamos_personales,
  tipo_cambio_mayorista
FROM p;
