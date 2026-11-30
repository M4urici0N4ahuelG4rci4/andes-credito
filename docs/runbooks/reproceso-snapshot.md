# Reprocesar días del snapshot de cartera

El snapshot es idempotente (`INSERT ... REPLACE WHERE snapshot_date BETWEEN ...`): correrlo de nuevo
para un rango reemplaza esos días y no toca el resto.

```bash
databricks bundle run andes_credito_reprocess_snapshot -t prod \
  --params start_date=2026-11-01,end_date=2026-11-28
```

- La corrida horaria ya recalcula los **últimos 7 días** (cubre reversos que llegan tarde).
- Para cambios de lógica (nueva regla de dpd, etc.) reprocesar desde `2025-08-01`
  (el job procesa por mes; ~1 minuto por mes en serverless).
- Después: el control `snapshot_mora_creible` y el dashboard. Avisar a Riesgo si cambió la mora publicada.
