# Runbooks

Qué hacer cuando algo falla. Empezá siempre por el agente **DataOps** en Genie:
"¿Qué falló en las últimas 12 horas?" → te dice tarea, código de terminación y controles en WARN/FAIL.

| Síntoma | Runbook |
|---|---|
| Falla una tarea del job `andes_credito_hourly` | [job-horario-falla.md](job-horario-falla.md) |
| `IncompleteExtraction` / faltan gestiones | [api-cobranzas.md](api-cobranzas.md) |
| Alerta de costo del buró | [buro-costo.md](buro-costo.md) |
| Conciliación core vs. lakehouse en WARN/FAIL | [conciliacion.md](conciliacion.md) |
| Hay que recalcular días del snapshot | [reproceso-snapshot.md](reproceso-snapshot.md) |
| Filas en `_rescued_data` | [schema-drift.md](schema-drift.md) |
| Genie contesta distinto que el dashboard | [genie-respuesta-incorrecta.md](genie-respuesta-incorrecta.md) |
