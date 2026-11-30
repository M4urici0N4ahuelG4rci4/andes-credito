# Postmortems

Incidentes **provocados a propósito** con los scripts de `generators/chaos/` para practicar el ciclo completo
(detectar → investigar → reproducir en dev → arreglar con test → deploy → reprocesar → postmortem).
Formato sin culpables: qué pasó, impacto, causa raíz, cómo se detectó, cómo se arregló y qué cambia.

Cada postmortem tiene una sección **Evidencia** con las consultas que muestran el antes y el después:
cuando reproduzcas el incidente en tu workspace, pegá ahí los resultados (y capturas) de tu corrida.

| # | Incidente | Script | Técnica que muestra |
|---|---|---|---|
| 1 | [Webhooks reenviados](01-webhooks-duplicados.md) | `inc01_webhooks_duplicados` | Idempotencia por `payment_id` |
| 2 | [Reverso que llega 3 días tarde](02-reverso-tardio.md) | `inc02_reverso_tardio` | Estado reconstruido desde eventos + ventana de reproceso |
| 3 | [Montos en double](03-montos-double.md) | `inc03_montos_double` | `DECIMAL(18,2)` y conciliación al centavo |
| 4 | [Buró con timeouts: costo x3](04-buro-costo.md) | `inc04_buro_timeouts` | Caché, reintentos acotados, presupuesto |
| 5 | [Hard delete en el core](05-hard-delete.md) | `inc05_hard_delete` | Outbox de borrados + `APPLY AS DELETE` |
| 6 | [Genie responde mal la mora](06-genie-mora-incorrecta.md) | `inc06_genie_mora` | Metric View + instrucciones + evaluación |
