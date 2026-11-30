# Postmortem 04 — La factura del buró se triplicó en un día

**Estado:** resuelto · **Severidad:** alta (costo) · **Ticket:** "La factura del buró de ayer es 3 veces la de un día normal" (Finanzas)

## Resumen
El buró empezó a responder lento (8 s). El cliente cortaba a los 5 s y reintentaba hasta 5 veces, y además la
tarea del job tenía reintentos automáticos. El proveedor **cobra cada consulta aunque no llegue la respuesta**,
así que cada DNI se pagó varias veces.

## Impacto
- Costo del día ≈ 3 veces el promedio (en la simulación: 60 % de las consultas lentas).
- Informes que igual no llegaron (las consultas lentas no devolvieron datos).

## Causa raíz
Política de reintentos pensada para APIs gratuitas aplicada a una API paga, sin presupuesto ni caché.

## Detección
Llegó por Finanzas, al día siguiente. No había alerta de costo.

## Solución
- `BureauClient` (`src/andes_credito/clients/bureau.py`): máximo **2 intentos** por DNI, **caché de 180 días**
  (no se consulta a quien ya tiene informe vigente), **tope de consultas y de pesos por corrida**
  (`BudgetExceeded` corta la corrida sin perder pendientes).
- La tarea `extract_bureau` del job tiene `max_retries: 0`.
- Cada corrida registra intentos, fallas y costo (`bronze.bureau_runs` → `gold.costos_buro_diario`).

## Cómo evitamos que vuelva
- Alerta SQL `costo_buro` (por encima del presupuesto diario) y control `costo_buro_hoy`.
- Test `test_buro_cache_presupuesto_y_timeouts` (cuenta intentos y costo).
- Test del bundle `test_bureau_sin_reintentos_automaticos`.

## Evidencia
```sql
SELECT * FROM andes_credito_dev.gold.costos_buro_diario ORDER BY fecha DESC LIMIT 7;
```
