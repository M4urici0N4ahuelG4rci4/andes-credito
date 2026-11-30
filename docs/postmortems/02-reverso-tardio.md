# Postmortem 02 — Clientes al día que no lo estaban (reverso tardío)

**Estado:** resuelto · **Severidad:** media · **Ticket:** "Clientes que figuran al día pero el banco nos debitó el reverso" (Cobranzas)

## Resumen
Un lote de pagos fue revertido por el banco (contracargos) y los eventos `payment.reversed` llegaron 3 días
después del pago. El snapshot de cartera de esos días ya estaba calculado y nadie lo recalculaba: los clientes
seguían "al día" en el histórico y no entraban a la lista de cobranza.

## Impacto
- Snapshot de los días afectados con saldo en mora subestimado.
- Clientes con deuda real fuera de la lista de cobranza durante días.

## Causa raíz
El snapshot se calculaba una sola vez por día, con el estado del momento, y se guardaba con *append*.
Un evento que llega tarde modifica el pasado, pero el pasado no se volvía a calcular.

## Detección
Por el ticket de Cobranzas. El control `snapshot_mora_creible` no lo detecta (el impacto es chico en la mora
total): por eso el arreglo tiene que ser estructural, no un control.

## Solución
- El snapshot se **reconstruye desde los eventos con su timestamp**: una cuota está paga a la fecha D si tiene
  un pago aprobado antes del cierre de D y no revertido antes del cierre de D
  (`src/sql/snapshot/portfolio_snapshot.sql`).
- Escritura idempotente `INSERT ... REPLACE WHERE snapshot_date BETWEEN ...` y la corrida horaria recalcula
  una **ventana móvil de 7 días**.
- Job `andes_credito_reprocess_snapshot` para rangos más largos.

## Cómo evitamos que vuelva
- Test `test_snapshot_reconstruye_el_pasado_con_reversos`: un reverso del 04/03 deja la cuota impaga desde
  el 04/03, pero el 02 y 03/03 siguen al día.
- Ventana de reproceso documentada en el contrato de pagos (los reversos pueden llegar días después).

## Evidencia
```sql
SELECT payment_id, approved_at, reversed_at, last_ingested_at
FROM andes_credito_dev.silver.payments
WHERE status = 'REVERTIDO' AND reversal_reason = 'CONTRACARGO_TARDIO';
```
