# Falla una tarea del job horario

1. **Ubicar la tarea**: Genie DataOps → "¿qué tareas fallaron en las últimas 12 horas?"
   (usa `ops.tareas_fallidas(12)`), o la UI del job → corrida en rojo.
2. **Según la tarea:**
   | Tarea | Causas típicas | Acción |
   |---|---|---|
   | `extract_core` | Neon suspendido / credencial rotada | Reintenta solo (2 reintentos). Si persiste: probar `psql "$PG_DSN"`, revisar el secreto `pg-core-dsn` en Key Vault. |
   | `extract_collections` | 401 persistente, 429, `IncompleteExtraction` | Ver [api-cobranzas.md](api-cobranzas.md). |
   | `pipeline` | Expectation `FAIL`, cambio de esquema, Event Hubs inaccesible | Abrir el pipeline → evento de error (`error.exceptions[0].message`). Si es de esquema: [schema-drift.md](schema-drift.md). |
   | `extract_bureau` | `BudgetExceeded`, timeouts | **No** relanzar en loop (cuesta plata). Ver [buro-costo.md](buro-costo.md). |
   | `snapshot` | Pipeline no corrió / tabla bloqueada | Relanzar solo la tarea (`Repair run`). Es idempotente. |
   | `quality_checks` | Un control en FAIL | El log dice cuál. Ver el runbook del control. El job falla a propósito. |
3. **Reparar**: `Repair run` desde la tarea que falló (las anteriores no se repiten).
4. **Si afectó datos de días anteriores**: [reproceso-snapshot.md](reproceso-snapshot.md).
5. **Cerrar el ciclo**: test que lo habría detectado, PR, postmortem si hubo impacto de negocio.
