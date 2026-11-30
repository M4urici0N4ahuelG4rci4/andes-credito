-- =====================================================================
-- Permisos por grupo (los grupos se crean en la consola de cuenta).
--   data_engineers      : todo
--   riesgo_analistas    : gold + metric view
--   cobranzas_gestores  : gold (ve teléfono/nombre por la máscara)
--   directorio          : gold
--   pii_readers         : ve PII sin enmascarar
-- Silver tiene PII → solo data_engineers. Bronze y raw → solo data_engineers.
-- =====================================================================
GRANT USE CATALOG ON CATALOG ${catalog} TO `data_engineers`;
GRANT ALL PRIVILEGES ON SCHEMA ${catalog}.bronze TO `data_engineers`;
GRANT ALL PRIVILEGES ON SCHEMA ${catalog}.silver TO `data_engineers`;
GRANT ALL PRIVILEGES ON SCHEMA ${catalog}.gold TO `data_engineers`;
GRANT ALL PRIVILEGES ON SCHEMA ${catalog}.ops TO `data_engineers`;
GRANT ALL PRIVILEGES ON SCHEMA ${catalog}.raw TO `data_engineers`;

GRANT USE CATALOG ON CATALOG ${catalog} TO `riesgo_analistas`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.gold TO `riesgo_analistas`;
GRANT USE SCHEMA ON SCHEMA ${catalog}.ops TO `riesgo_analistas`;
GRANT EXECUTE ON FUNCTION ${catalog}.ops.prob_pago TO `riesgo_analistas`;

GRANT USE CATALOG ON CATALOG ${catalog} TO `cobranzas_gestores`;
GRANT USE SCHEMA, SELECT ON SCHEMA ${catalog}.gold TO `cobranzas_gestores`;
GRANT USE SCHEMA ON SCHEMA ${catalog}.ops TO `cobranzas_gestores`;
GRANT EXECUTE ON FUNCTION ${catalog}.ops.prob_pago TO `cobranzas_gestores`;

GRANT USE CATALOG ON CATALOG ${catalog} TO `directorio`;
GRANT USE SCHEMA ON SCHEMA ${catalog}.gold TO `directorio`;
GRANT SELECT ON TABLE ${catalog}.gold.mv_cartera TO `directorio`;
GRANT SELECT ON TABLE ${catalog}.gold.cosechas TO `directorio`;
GRANT SELECT ON TABLE ${catalog}.gold.roll_rates TO `directorio`;
