# Postmortem 01 — Cuotas pagadas dos veces por webhooks reenviados

**Estado:** resuelto · **Severidad:** alta (métrica de directorio incorrecta) · **Ticket:** "La mora de ayer bajó 2 puntos de golpe" (Riesgo)

## Resumen
El procesador de pagos reenvió una gran parte de los webhooks de un período (entrega *al menos una vez*).
La primera versión del pipeline agregaba los eventos `payment.approved` con *append* y sumaba montos por cuota:
un pago recibido dos veces contaba doble, cuotas impagas figuraban pagas y la mora bajó artificialmente.

## Impacto
- Mora publicada en el dashboard menor a la real durante el período afectado.
- Clientes con cuotas "pagadas dos veces" → fuera de la lista de cobranza (no se los llamó).
- Conciliación de cobranza contra el core desbalanceada (el lakehouse "cobraba" más que el core).

## Línea de tiempo
1. Se activa el reenvío masivo (`python -m generators.chaos.inc01_webhooks_duplicados --rate 0.4`).
2. La corrida horaria termina en verde: **nada falla**, los números están mal.
3. Llega el ticket de Riesgo. DataOps: "¿qué controles fallaron en las últimas 24 horas?" →
   `conciliacion_montos / installments_paid_vs_payments` en FAIL y `entregas_duplicadas_24h` en WARN.

## Causa raíz
Se asumió entrega exactamente-una-vez. El modelo de datos no tenía clave de idempotencia: cada evento recibido
se trataba como un pago nuevo.

## Detección
- Control `entregas_duplicadas_24h` (tasa de `event_id` repetidos en bronze) → WARN por encima de 10 %.
- Control `conciliacion_montos` (cobrado según el core vs. según eventos) → FAIL.
- Faltaba: un test unitario con eventos repetidos (ahora existe).

## Solución
- `silver.payments` pasó a ser una materialized view **agrupada por `payment_id`**: el estado final de un pago
  sale de sus eventos (aprobado / rechazado / revertido) sin importar cuántas veces llegó cada uno
  (`src/pipelines/transformations/silver/payments.sql`).
- Bronze conserva todos los eventos (útil para medir al proveedor: columna `duplicate_deliveries`).
- Reproceso: el snapshot recalcula su ventana de 7 días automáticamente; para períodos más viejos,
  `andes_credito_reprocess_snapshot`.

## Cómo evitamos que vuelva
- Test `tests/test_sql_spark.py::test_pagos_idempotentes` (el mismo pago llega 3 veces → cuenta una).
- Control de unicidad `silver.payments.payment_id` en FAIL si hay duplicados.
- Contrato `docs/contratos-de-datos/pagos.yml` declara la garantía *al menos una vez* y la clave de idempotencia.

## Evidencia
```sql
-- antes/después: ¿cuántos eventos repetidos llegaron?
SELECT date(_ingested_at) d, count(*) eventos, count(*) - count(DISTINCT event_id) duplicados
FROM andes_credito_dev.bronze.payment_events GROUP BY 1 ORDER BY 1 DESC LIMIT 7;
-- idempotencia: debe dar 0
SELECT count(*) - count(DISTINCT payment_id) FROM andes_credito_dev.silver.payments;
```
