-- =====================================================================
-- Vistas de los CASOS de negocio (docs/casos/). Cada una responde una pregunta
-- ambigua de un área, con la definición que se acordó explícita en el SQL.
-- Corren en Databricks (job bootstrap) y en Spark local (scripts/casos/analizar.py).
-- =====================================================================

-- ---------------------------------------------------------------------
-- Caso 1 · "¿Por qué subió la mora?" → descomposición mezcla / tasa
-- Descomposición simétrica (sin residuo):
--   Δmora = Σ (s1 − s0)·(r0 + r1)/2   [mezcla: cambió el peso del segmento]
--         + Σ (r1 − r0)·(s0 + s1)/2   [tasa: el segmento empeoró]
-- s = participación en el saldo, r = mora del segmento. Entre el cierre de hace 4 meses (t0) y hoy (t1).
-- Un segmento que no existía en t0 (ej. la política v2) entra todo como "mezcla" (r0 := r1).
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_mora_descomposicion
COMMENT 'Caso 1: cuánto de la suba de la mora se explica por cambio de mezcla vs. deterioro de cada segmento.'
AS
WITH fechas AS (
  SELECT max(snapshot_date) AS t1, last_day(add_months(max(snapshot_date), -4)) AS t0
  FROM ${catalog}.gold.portfolio_snapshot
),
base AS (
  SELECT CASE WHEN s.snapshot_date = f.t0 THEN 't0' ELSE 't1' END AS t, x.dimension, x.segmento,
         s.outstanding_principal AS saldo, s.dpd
  FROM ${catalog}.gold.portfolio_snapshot s
  JOIN ${catalog}.gold.dim_prestamos d ON d.loan_id = s.loan_id
  CROSS JOIN fechas f
  LATERAL VIEW stack(7,
    'politica', s.policy_version,
    'actividad', s.activity,
    'canal_y_banco', concat(s.collection_channel, ' · ', s.bank),
    'canal_originacion', s.origin_channel,
    'plazo', concat(CAST(d.term_months AS STRING), ' meses'),
    'banda_score', s.score_band,
    'antiguedad', CASE WHEN s.months_on_book <= 3 THEN '1. 0-3 meses' WHEN s.months_on_book <= 6 THEN '2. 4-6 meses'
                       ELSE '3. 7+ meses' END
  ) x AS dimension, segmento
  WHERE s.snapshot_date IN (f.t0, f.t1)
),
agg AS (
  SELECT t, dimension, segmento, sum(saldo) AS saldo, coalesce(sum(saldo) FILTER (WHERE dpd > 30), 0) AS saldo_mora
  FROM base GROUP BY 1, 2, 3
),
tot AS (SELECT t, dimension, sum(saldo) AS saldo_total FROM agg GROUP BY 1, 2),
w AS (
  SELECT a.dimension, a.segmento,
         max(CASE WHEN a.t = 't0' THEN a.saldo / tt.saldo_total END)          AS s0,
         max(CASE WHEN a.t = 't1' THEN a.saldo / tt.saldo_total END)          AS s1,
         max(CASE WHEN a.t = 't0' THEN a.saldo_mora / a.saldo END)            AS r0,
         max(CASE WHEN a.t = 't1' THEN a.saldo_mora / a.saldo END)            AS r1
  FROM agg a JOIN tot tt ON tt.t = a.t AND tt.dimension = a.dimension
  GROUP BY 1, 2
)
SELECT dimension, segmento,
       coalesce(s0, 0) AS participacion_t0, coalesce(s1, 0) AS participacion_t1,
       r0 AS mora_t0, r1 AS mora_t1,
       (coalesce(s1, 0) - coalesce(s0, 0)) * (coalesce(r0, r1, 0) + coalesce(r1, r0, 0)) / 2 AS efecto_mezcla,
       (coalesce(r1, r0, 0) - coalesce(r0, r1, 0)) * (coalesce(s0, 0) + coalesce(s1, 0)) / 2 AS efecto_tasa,
       coalesce(s1, 0) * coalesce(r1, 0) - coalesce(s0, 0) * coalesce(r0, 0)                 AS aporte_total
FROM w;

-- ---------------------------------------------------------------------
-- Caso 2 · "¿Cuál es la mora?" → cinco definiciones lado a lado
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_definiciones_mora
COMMENT 'Caso 2: la misma cartera medida con cinco definiciones de mora distintas, por cierre de mes.'
AS
SELECT snapshot_date,
       sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) AS oficial_saldo_30,
       count(*) FILTER (WHERE dpd > 30) / count(*)                                     AS cantidad_30,
       sum(outstanding_principal) FILTER (WHERE dpd >= 1) / sum(outstanding_principal) AS saldo_1_dia,
       sum(outstanding_principal) FILTER (WHERE dpd > 90) / sum(outstanding_principal) AS saldo_90,
       sum(outstanding_principal) FILTER (WHERE dpd > 30 AND dpd <= 180)
         / sum(outstanding_principal) FILTER (WHERE dpd <= 180)                        AS saldo_30_sin_castigados
FROM ${catalog}.gold.portfolio_snapshot
WHERE snapshot_date = last_day(snapshot_date)
   OR snapshot_date = (SELECT max(snapshot_date) FROM ${catalog}.gold.portfolio_snapshot)
GROUP BY snapshot_date;

-- ---------------------------------------------------------------------
-- Caso 3 · "¿Nos conviene aprobar a los de score bajo?" → margen esperado por banda
-- Supuestos explícitos (cambiables): PD de vida ≈ 1,6 × préstamos con >60 días a los 4-6 meses en libros;
-- pérdida dado default (LGD) = 85 % del capital; ingreso por interés ≈ TNA × capital × plazo/24 (saldo medio);
-- costo de fondeo = tasa BADLAR REAL del BCRA (último mes) sobre el mismo saldo medio.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_margen_por_score
COMMENT 'Caso 3: margen esperado por banda de score (ingreso por intereses vs. pérdida esperada), con supuestos explícitos.'
AS
WITH temprano AS (
  SELECT s.loan_id, max(s.dpd) AS max_dpd
  FROM ${catalog}.gold.portfolio_snapshot s
  WHERE s.months_on_book BETWEEN 4 AND 6
  GROUP BY s.loan_id
),
fondeo AS (
  SELECT badlar / 100 AS tasa_fondeo FROM ${catalog}.silver.macro_mensual
  WHERE badlar IS NOT NULL ORDER BY mes DESC LIMIT 1
),
p AS (
  SELECT d.score_band, d.policy_version, d.principal, d.annual_rate, d.term_months, f.tasa_fondeo,
         CASE WHEN t.max_dpd > 60 THEN 1 ELSE 0 END AS default_temprano
  FROM ${catalog}.gold.dim_prestamos d
  JOIN temprano t ON t.loan_id = d.loan_id
  CROSS JOIN fondeo f
)
SELECT score_band,
       count(*)                                                                    AS prestamos_observados,
       avg(annual_rate)                                                            AS tna_promedio,
       avg(default_temprano)                                                       AS default_temprano,
       least(1.0, 1.6 * avg(default_temprano))                                     AS pd_vida_estimada,
       sum(principal * annual_rate * term_months / 24.0) / sum(principal)          AS ingreso_interes_pct,
       least(1.0, 1.6 * avg(default_temprano)) * 0.85                              AS perdida_esperada_pct,
       sum(principal * tasa_fondeo * term_months / 24.0) / sum(principal)          AS costo_fondeo_pct,
       max(tasa_fondeo)                                                            AS badlar_real,
       (1 - least(1.0, 1.6 * avg(default_temprano))) * sum(principal * annual_rate * term_months / 24.0) / sum(principal)
         - least(1.0, 1.6 * avg(default_temprano)) * 0.85
         - sum(principal * tasa_fondeo * term_months / 24.0) / sum(principal)      AS margen_esperado_pct
FROM p
GROUP BY score_band;

-- ---------------------------------------------------------------------
-- Caso 4 · "¿Es culpa del banco o de los clientes?" → rechazos de débito por motivo y recupero
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_debitos_por_banco
COMMENT 'Caso 4: intentos de débito, rechazos por motivo y cuántos rechazos se cobraron igual dentro de 30 días.'
AS
WITH intentos AS (
  SELECT p.bank, CAST(date_trunc('MONTH', coalesce(p.rejected_at, p.approved_at)) AS DATE) AS mes,
         p.installment_id, p.status, p.rejection_reason, p.rejected_at
  FROM ${catalog}.silver.payments p
  WHERE p.channel = 'DEBITO_AUTOMATICO' OR p.rejection_reason IS NOT NULL
),
cobro AS (
  SELECT installment_id, min(approved_at) AS cobrado_at
  FROM ${catalog}.silver.payments WHERE status = 'APROBADO' GROUP BY installment_id
)
SELECT i.mes, i.bank,
       count(*)                                                                  AS intentos,
       count(*) FILTER (WHERE i.rejection_reason = 'ERROR_ARCHIVO_DEBITO')       AS rechazos_error_banco,
       count(*) FILTER (WHERE i.rejection_reason = 'FONDOS_INSUFICIENTES')       AS rechazos_sin_fondos,
       count(*) FILTER (WHERE i.rejection_reason = 'ERROR_ARCHIVO_DEBITO') / count(*) AS tasa_error_banco,
       count(*) FILTER (WHERE i.rejection_reason = 'FONDOS_INSUFICIENTES') / count(*) AS tasa_sin_fondos,
       count(*) FILTER (WHERE i.rejection_reason = 'ERROR_ARCHIVO_DEBITO'
                          AND c.cobrado_at BETWEEN i.rejected_at AND i.rejected_at + INTERVAL 30 DAYS)
         / nullif(count(*) FILTER (WHERE i.rejection_reason = 'ERROR_ARCHIVO_DEBITO'), 0) AS recupero_30d_error_banco,
       count(*) FILTER (WHERE i.rejection_reason = 'FONDOS_INSUFICIENTES'
                          AND c.cobrado_at BETWEEN i.rejected_at AND i.rejected_at + INTERVAL 30 DAYS)
         / nullif(count(*) FILTER (WHERE i.rejection_reason = 'FONDOS_INSUFICIENTES'), 0) AS recupero_30d_sin_fondos
FROM intentos i
LEFT JOIN cobro c ON c.installment_id = i.installment_id
GROUP BY i.mes, i.bank;

-- ---------------------------------------------------------------------
-- Caso 5 · "¿Las promesas de pago sirven?" → comparación ingenua vs. comparando casos parecidos
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_gestiones_resultado
COMMENT 'Caso 5: por cada gestión, días de atraso al momento de gestionar y si el préstamo pagó en los 15 días siguientes.'
AS
WITH g AS (
  SELECT a.action_id, a.loan_id, a.action_ts, a.result, a.channel
  FROM ${catalog}.silver.collection_actions a
),
impagas AS (
  SELECT g.action_id, min(i.due_date) AS vencida_mas_antigua
  FROM g
  JOIN ${catalog}.silver.installments i ON i.loan_id = g.loan_id AND i.due_date < CAST(g.action_ts AS DATE)
  LEFT JOIN ${catalog}.silver.payments p ON p.installment_id = i.installment_id AND p.approved_at IS NOT NULL
       AND p.approved_at < g.action_ts AND (p.reversed_at IS NULL OR p.reversed_at >= g.action_ts)
  WHERE p.payment_id IS NULL
  GROUP BY g.action_id
),
pago AS (
  SELECT g.action_id, max(CASE WHEN p.approved_at IS NOT NULL THEN 1 ELSE 0 END) AS pago_15d
  FROM g
  LEFT JOIN ${catalog}.silver.payments p ON p.loan_id = g.loan_id AND p.status = 'APROBADO'
       AND p.approved_at > g.action_ts AND p.approved_at <= g.action_ts + INTERVAL 15 DAYS
  GROUP BY g.action_id
)
SELECT g.action_id, g.loan_id, g.action_ts, g.result, g.channel,
       datediff(CAST(g.action_ts AS DATE), im.vencida_mas_antigua) AS dpd_al_gestionar,
       CASE WHEN datediff(CAST(g.action_ts AS DATE), im.vencida_mas_antigua) <= 15 THEN '01-15'
            WHEN datediff(CAST(g.action_ts AS DATE), im.vencida_mas_antigua) <= 30 THEN '16-30'
            WHEN datediff(CAST(g.action_ts AS DATE), im.vencida_mas_antigua) <= 60 THEN '31-60'
            ELSE '61+' END AS tramo_dpd,
       pg.pago_15d
FROM g
JOIN impagas im ON im.action_id = g.action_id
JOIN pago pg ON pg.action_id = g.action_id;

-- ---------------------------------------------------------------------
-- Caso 6 · "¿Cuánto vamos a perder?" → matriz de transición promedio (últimos 3 meses)
-- (la proyección de 6 meses con cadenas de Markov se hace en scripts/casos/analizar.py)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_matriz_transicion
COMMENT 'Caso 6: probabilidad promedio de pasar de un bucket a otro en un mes (por saldo), últimos 3 cierres.'
AS
WITH ult AS (SELECT DISTINCT mes_desde FROM ${catalog}.gold.roll_rates ORDER BY mes_desde DESC LIMIT 3)
SELECT bucket_desde, bucket_hasta, sum(saldo) / sum(sum(saldo)) OVER (PARTITION BY bucket_desde) AS prob_saldo
FROM ${catalog}.gold.roll_rates
WHERE mes_desde IN (SELECT mes_desde FROM ult)
GROUP BY bucket_desde, bucket_hasta;

-- ---------------------------------------------------------------------
-- Caso 7 · "¿La lista de cobranza sirve?" → backtest: a fin de cada mes se arma la lista con lo que se sabía
-- ese día, y se mira quién pagó en los 30 días siguientes.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_backtest_priorizacion
COMMENT 'Caso 7: a cada cierre de mes, puntaje de prioridad con datos de ese día y si el préstamo pagó en los 30 días siguientes.'
AS
WITH s AS (
  SELECT snapshot_date, loan_id, dpd, overdue_amount
  FROM ${catalog}.gold.portfolio_snapshot
  WHERE snapshot_date = last_day(snapshot_date) AND dpd BETWEEN 1 AND 90
    AND snapshot_date <= date_sub((SELECT max(snapshot_date) FROM ${catalog}.gold.portfolio_snapshot), 30)
),
pc AS (
  SELECT installment_id, min(approved_at) AS approved_at FROM ${catalog}.silver.payments
  WHERE approved_at IS NOT NULL GROUP BY installment_id
),
hist AS (
  SELECT s.snapshot_date, s.loan_id,
         count(*) AS vencidas,
         count(*) FILTER (WHERE pc.approved_at IS NOT NULL AND CAST(pc.approved_at AS DATE) <= i.due_date + 3) AS en_termino
  FROM s
  JOIN ${catalog}.silver.installments i ON i.loan_id = s.loan_id AND i.due_date < s.snapshot_date
  LEFT JOIN pc ON pc.installment_id = i.installment_id AND CAST(pc.approved_at AS DATE) <= s.snapshot_date
  GROUP BY 1, 2
),
resultado AS (
  SELECT s.snapshot_date, s.loan_id,
         max(CASE WHEN p.approved_at IS NOT NULL THEN 1 ELSE 0 END) AS pago_30d,
         coalesce(sum(p.amount), 0) AS cobrado_30d
  FROM s
  LEFT JOIN ${catalog}.silver.payments p ON p.loan_id = s.loan_id AND p.status = 'APROBADO'
       AND p.approved_at > s.snapshot_date AND p.approved_at <= s.snapshot_date + INTERVAL 30 DAYS
  GROUP BY 1, 2
),
puntaje AS (
  SELECT s.*, coalesce(h.en_termino / h.vencidas, 0) AS on_time_ratio,
         round(greatest(0.0, least(1.0, (0.15 + 0.7 * coalesce(h.en_termino / h.vencidas, 0))
                                        * greatest(0.1, 1 - s.dpd / 120.0))), 4) AS prob_pago
  FROM s LEFT JOIN hist h ON h.snapshot_date = s.snapshot_date AND h.loan_id = s.loan_id
)
SELECT p.snapshot_date, p.loan_id, p.dpd, p.overdue_amount, p.prob_pago,
       p.overdue_amount * p.prob_pago AS recupero_esperado,
       ntile(10) OVER (PARTITION BY p.snapshot_date ORDER BY p.overdue_amount * p.prob_pago DESC) AS decil,
       ntile(10) OVER (PARTITION BY p.snapshot_date ORDER BY p.prob_pago DESC)                    AS decil_prob,
       r.pago_30d, r.cobrado_30d
FROM puntaje p JOIN resultado r ON r.snapshot_date = p.snapshot_date AND r.loan_id = p.loan_id;

-- ---------------------------------------------------------------------
-- Caso 8 · "¿La mora es por la economía?" → mora por rubro vs. actividad real del rubro (INDEC)
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_mora_vs_macro
COMMENT 'Caso 8: mora mensual por rubro junto a la actividad real del sector (EMAE, interanual) y el salario real (INDEC).'
AS
WITH mora AS (
  SELECT CAST(date_trunc('MONTH', snapshot_date) AS DATE) AS mes, activity AS rubro,
         sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) AS mora,
         sum(outstanding_principal) AS saldo
  FROM ${catalog}.gold.portfolio_snapshot
  WHERE snapshot_date = last_day(snapshot_date)
  GROUP BY 1, 2
),
macro AS (
  SELECT mes, salario_real_yoy, inflacion_interanual, x.rubro, x.emae_yoy
  FROM ${catalog}.silver.macro_mensual
  LATERAL VIEW stack(6, 'GASTRONOMIA', emae_gastronomia_yoy, 'COMERCIO', emae_comercio_yoy,
                        'TRANSPORTE', emae_transporte_yoy, 'OFICIOS', emae_construccion_yoy,
                        'TEXTIL', emae_industria_yoy, 'SERVICIOS', emae_general_yoy) x AS rubro, emae_yoy
)
SELECT m.mes, m.rubro, m.mora, m.saldo,
       mc.emae_yoy        AS actividad_rubro_yoy,
       mc.salario_real_yoy,
       mc.inflacion_interanual,
       lag(mc.emae_yoy, 2) OVER (PARTITION BY m.rubro ORDER BY m.mes)        AS actividad_rubro_yoy_hace_2m,
       lag(mc.salario_real_yoy, 2) OVER (PARTITION BY m.rubro ORDER BY m.mes) AS salario_real_yoy_hace_2m
FROM mora m
LEFT JOIN macro mc ON mc.mes = m.mes AND mc.rubro = m.rubro;

-- ---------------------------------------------------------------------
-- Caso 1 (detective) · ¿Qué cambió en la empresa mes a mes?
-- Antes de explicar la mora hay que saber qué cambió en cómo se origina y cómo se cobra.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW ${catalog}.gold.caso_linea_tiempo_originacion
COMMENT 'Por mes de originación: volumen, política, score, tasa, plazo, canal y préstamos que no pagaron ni la primera cuota.'
AS
WITH primera AS (
  SELECT i.loan_id,
         max(CASE WHEN p.approved_at IS NOT NULL AND (p.reversed_at IS NULL) THEN 1 ELSE 0 END) AS pago_primera
  FROM ${catalog}.silver.installments i
  LEFT JOIN ${catalog}.silver.payments p ON p.installment_id = i.installment_id AND p.approved_at IS NOT NULL
  WHERE i.installment_number = 1
    AND i.due_date < date_sub((SELECT max(snapshot_date) FROM ${catalog}.gold.portfolio_snapshot), 45)
  GROUP BY i.loan_id
)
SELECT d.cosecha,
       count(*)                                                        AS prestamos,
       avg(CASE WHEN d.policy_version = 'v2' THEN 1.0 ELSE 0 END)      AS pct_politica_v2,
       avg(d.bureau_score)                                             AS score_promedio,
       avg(d.annual_rate)                                              AS tna_promedio,
       avg(CASE WHEN d.term_months = 18 THEN 1.0 ELSE 0 END)           AS pct_18_meses,
       avg(CASE WHEN d.origin_channel = 'PARTNER' THEN 1.0 ELSE 0 END) AS pct_partner,
       avg(d.principal)                                                AS monto_promedio,
       avg(CASE WHEN d.origin_channel = 'PARTNER' THEN 1 - pr.pago_primera END)  AS no_pago_primera_partner,
       avg(CASE WHEN d.origin_channel <> 'PARTNER' THEN 1 - pr.pago_primera END) AS no_pago_primera_resto
FROM ${catalog}.gold.dim_prestamos d
LEFT JOIN primera pr ON pr.loan_id = d.loan_id
GROUP BY d.cosecha;

CREATE OR REPLACE VIEW ${catalog}.gold.caso_intensidad_cobranza
COMMENT 'Por mes: gestiones de cobranza por préstamo en atraso y tasa de "cura" (1-30 → al día al mes siguiente).'
AS
WITH g AS (
  SELECT CAST(date_trunc('MONTH', action_ts) AS DATE) AS mes, count(*) AS gestiones,
         count(DISTINCT loan_id) AS prestamos_gestionados,
         avg(CASE WHEN result = 'PROMESA' THEN 1.0 ELSE 0 END) AS pct_promesas
  FROM ${catalog}.silver.collection_actions GROUP BY 1
),
atraso AS (
  SELECT CAST(date_trunc('MONTH', snapshot_date) AS DATE) AS mes, count(*) AS prestamos_en_atraso
  FROM ${catalog}.gold.portfolio_snapshot
  WHERE snapshot_date = last_day(snapshot_date) AND dpd > 3
  GROUP BY 1
),
cura AS (
  SELECT CAST(date_trunc('MONTH', mes_desde) AS DATE) AS mes,
         sum(saldo) FILTER (WHERE bucket_desde = '1-30' AND bucket_hasta = 'AL_DIA')
           / sum(saldo) FILTER (WHERE bucket_desde = '1-30')   AS cura_1_30,
         sum(saldo) FILTER (WHERE bucket_desde = '31-60' AND bucket_hasta IN ('AL_DIA', '1-30'))
           / sum(saldo) FILTER (WHERE bucket_desde = '31-60')  AS cura_31_60
  FROM ${catalog}.gold.roll_rates GROUP BY 1
)
SELECT g.mes, g.gestiones, g.prestamos_gestionados, a.prestamos_en_atraso,
       g.gestiones / a.prestamos_en_atraso AS gestiones_por_prestamo_en_atraso,
       g.pct_promesas, c.cura_1_30, c.cura_31_60
FROM g LEFT JOIN atraso a ON a.mes = g.mes LEFT JOIN cura c ON c.mes = g.mes;

-- Control de mezcla: ¿subió el precio o entran clientes más riesgosos? Tasa por banda de score y mes.
CREATE OR REPLACE VIEW ${catalog}.gold.caso_tna_por_banda
COMMENT 'Caso 1 (control): TNA promedio por banda de score y mes de originación. Si es plana, no hubo suba de precio.'
AS
SELECT cosecha, score_band, count(*) AS prestamos, avg(annual_rate) AS tna_promedio
FROM ${catalog}.gold.dim_prestamos
GROUP BY cosecha, score_band;

-- Comparación limpia de la política: misma época, mismas condiciones de cobranza y de economía.
-- Préstamos v2 que la política vieja también habría aprobado (score >= 580) vs. los que solo aprueba la nueva.
CREATE OR REPLACE VIEW ${catalog}.gold.caso_politica_misma_epoca
COMMENT 'Caso 1 (control): préstamos de la política nueva, separados entre los que la vieja también aprobaba y los nuevos.'
AS
SELECT CASE WHEN d.bureau_score >= 580 THEN 'v2 · score >= 580 (también entraba con v1)'
            ELSE 'v2 · score < 580 (solo entra con v2)' END AS grupo,
       CASE WHEN s.months_on_book <= 2 THEN '1. 0-2 meses' WHEN s.months_on_book <= 4 THEN '2. 3-4 meses'
            ELSE '3. 5+ meses' END AS antiguedad,
       count(*) AS prestamos,
       sum(s.outstanding_principal) FILTER (WHERE s.dpd > 30) / sum(s.outstanding_principal) AS mora,
       avg(d.principal) AS monto_promedio,
       min(d.bureau_score) AS score_minimo_aprobado,
       max(d.principal) AS monto_maximo
FROM ${catalog}.gold.portfolio_snapshot s
JOIN ${catalog}.gold.dim_prestamos d ON d.loan_id = s.loan_id
WHERE s.snapshot_date = (SELECT max(snapshot_date) FROM ${catalog}.gold.portfolio_snapshot)
  AND d.policy_version = 'v2'
GROUP BY 1, 2;

-- Tasa de cura por política (misma política antes y después del cambio en cobranzas).
CREATE OR REPLACE VIEW ${catalog}.gold.caso_cura_por_politica
COMMENT 'Caso 1 (control): % del saldo en 1-30 / 31-60 que vuelve a estar al día (o mejora) al cierre siguiente, por política.'
AS
WITH me AS (
  SELECT snapshot_date, loan_id, bucket, outstanding_principal, policy_version
  FROM ${catalog}.gold.portfolio_snapshot WHERE snapshot_date = last_day(snapshot_date)
)
SELECT a.snapshot_date AS mes_desde, a.policy_version,
       sum(a.outstanding_principal) FILTER (WHERE a.bucket = '1-30' AND coalesce(b.bucket, 'CANCELADO') IN ('AL_DIA', 'CANCELADO'))
         / sum(a.outstanding_principal) FILTER (WHERE a.bucket = '1-30') AS cura_1_30,
       sum(a.outstanding_principal) FILTER (WHERE a.bucket = '31-60' AND coalesce(b.bucket, 'CANCELADO') IN ('AL_DIA', '1-30', 'CANCELADO'))
         / sum(a.outstanding_principal) FILTER (WHERE a.bucket = '31-60') AS cura_31_60
FROM me a
LEFT JOIN me b ON b.loan_id = a.loan_id AND b.snapshot_date = last_day(add_months(a.snapshot_date, 1))
WHERE last_day(add_months(a.snapshot_date, 1)) <= (SELECT max(snapshot_date) FROM me)
GROUP BY 1, 2;
