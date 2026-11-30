# Postmortem 05 — Préstamos anulados que seguían en la cartera

**Estado:** resuelto · **Severidad:** media · **Ticket:** "Préstamos anulados siguen apareciendo en la cartera" (Operaciones)

## Resumen
Operaciones anuló préstamos mal originados y el core los **borró físicamente** (DELETE). La extracción
incremental por `updated_at` solo ve filas que existen: un registro borrado no tiene `updated_at`. Los préstamos
quedaron "fantasma" en silver, gold, el dashboard y la lista de cobranza.

## Impacto
- Saldo de cartera inflado por préstamos que no existen.
- El call center llamó a clientes por préstamos anulados.

## Causa raíz
Extracción incremental por timestamp sin captura de borrados.

## Detección
Control `conciliacion_filas` (silver tiene más préstamos que el archivo de control del core) → WARN/FAIL.
Reproducible con `python -m generators.chaos.inc05_hard_delete --no-outbox`.

## Solución
- En el core: trigger `AFTER DELETE` que registra cada borrado en `core.deleted_records` (outbox).
  Se acordó con el equipo Core (es su base: el cambio se pidió y revisó con ellos).
- El extractor lee el outbox por id incremental y emite registros `_op = 'DELETE'`.
- Silver: `AUTO CDC ... APPLY AS DELETE WHEN _op = 'DELETE'` (`silver/core.sql`).
- Reproceso del snapshot desde la fecha del primer borrado: el `REPLACE WHERE` elimina las filas de los
  préstamos que ya no existen.

## Cómo evitamos que vuelva
- Test de integración `test_extraccion_incremental_y_hard_delete` (borra un préstamo y verifica los DELETE
  del préstamo y de todas sus cuotas).
- Conciliación de conteos en cada corrida contra el archivo de control del core.
- Alternativa evaluada: CDC por replicación lógica (Lakeflow Connect para PostgreSQL). Más robusto, pero
  requiere configurar replicación en Neon; queda como siguiente paso con más volumen.

## Evidencia
```sql
SELECT * FROM andes_credito_dev.ops.conciliacion_core WHERE tabla = 'loans';
```
