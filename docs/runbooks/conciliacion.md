# Conciliación core vs. lakehouse en WARN / FAIL

`SELECT * FROM <catalogo>.ops.conciliacion_core` muestra filas y montos del core (archivo de control
de la última extracción) contra silver.

| Diferencia | Causa probable | Qué hacer |
|---|---|---|
| silver tiene **más** préstamos que el core | Borrados físicos no informados (incidente #5) | Verificar que `core.deleted_records` reciba los DELETE (trigger activo). Extraer con `--full` y comparar claves. |
| silver tiene **menos** | Extracción incompleta o expectation con DROP ROW | Ver `ops.controles_fallidos(24)` y las expectations del pipeline. |
| Montos difieren por centavos | Algún paso usa `double` (incidente #3) | Buscar `DOUBLE`/`float` en el flujo; todo debe ser `DECIMAL(18,2)`. |
| `installments_paid_vs_payments` difiere > 1 % | Duplicados contados dos veces (#1) o reversos sin procesar (#2) | `SELECT count(*) - count(DISTINCT payment_id) FROM silver.payments` debe ser 0. |
