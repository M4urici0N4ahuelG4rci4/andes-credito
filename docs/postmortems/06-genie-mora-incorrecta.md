# Postmortem 06 — "Genie dice otra cosa que el dashboard"

**Estado:** resuelto · **Severidad:** alta (directorio) · **Ticket:** "Genie dice otra cosa que el dashboard" (Directorio)

## Resumen
Un director le preguntó a Genie "¿cuál es la mora?" y obtuvo **5,82 %**; el dashboard de Riesgo decía **9,2 %**.
Genie dijo que era "el último corte", pero promedió la marca `en_mora` sobre **todas las filas del snapshot**:
485 fechas de corte mezcladas, contando préstamos y no saldo. La respuesta sonaba razonable y estaba mal por dos
motivos a la vez.

> **Lo que esperábamos vs. lo que pasó.** Antes de correrlo en Databricks escribimos que Genie iba a contar
> préstamos en vez de saldo y que daría cerca del 12 %. Al reproducirlo en el workspace real (28/11/2026), el error
> fue otro: no filtró la fecha. Eso es lo importante: **no se puede adivinar cómo va a fallar un agente sin
> definiciones**, así que la defensa no puede ser "prever el error", tiene que ser la metric view más las preguntas
> de evaluación.

## Impacto
- El directorio recibió dos números distintos para la misma métrica el día antes de su reunión.
- Pérdida de confianza en la herramienta de autoservicio.

## Causa raíz
El Genie Agent tenía la tabla cruda del snapshot y ninguna definición de negocio. "Mora" es ambigua y el modelo
eligió la interpretación más directa (contar filas). Es un problema de **gobierno de métricas**, no de prompts:
había dos definiciones vivas en la empresa y ninguna era la oficial en los datos.

## Detección
Ticket del directorio. Reproducible con `python -m generators.chaos.inc06_genie_mora` (despliega la versión rota
del agente) y `scripts/genie_eval.py` (la pregunta "¿Cuál es la mora?" falla).

## Solución
1. **Una definición oficial** acordada con Riesgo y Cobranzas: saldo +30 días / saldo total
   (`docs/contratos-de-datos/metricas.yml`).
2. **Metric View** `gold.mv_cartera` con la medida `Mora` (y sinónimos: morosidad, tasa de mora, NPL…).
   Dashboard y Genie leen de ahí.
3. **Instrucciones** del agente: usar siempre `MEASURE(\`Mora\`)`, filtrar una sola fecha de corte, "hoy" = última fecha.
4. **Preguntas de evaluación** con la respuesta correcta (`benchmarks` en `src/genie/riesgo.yml`).
5. La definición vieja queda como `gold.legacy_mora_cobranzas`, comentada "NO USAR", para explicar la diferencia.

## Cómo evitamos que vuelva
- `scripts/genie_eval.py` corre en el deploy a prod y **bloquea** si una respuesta no coincide.
- Genie como código: instrucciones y ejemplos versionados y revisados en PR, desplegados por CI.
- Cualquier métrica nueva entra primero a la Metric View con dueño, después al agente.

## Evidencia

Respuestas reales del agente roto y del arreglado: `docs/casos/genie_respuestas/riesgo-roto.json` y
`riesgo-arreglado.json`, captura en [`docs/capturas/databricks/23-genie-incidente6.png`](../capturas/databricks/23-genie-incidente6.png).

| Cálculo | Resultado (28/11/2026) |
|---|---|
| Lo que hizo Genie roto: promedio de `en_mora` en todas las fechas | **5,82 %** |
| Contar préstamos en mora, último corte (la definición vieja de Cobranzas) | 10,35 % |
| **Oficial:** `MEASURE(Mora)` de `gold.mv_cartera`, último corte (lo que responde Genie arreglado) | **9,24 %** |

Tres números distintos para "la mora", todos con una consulta que parece correcta.

```sql
-- lo que hizo Genie roto
SELECT avg(CASE WHEN en_mora THEN 1 ELSE 0 END) FROM andes_credito_dev.gold.portfolio_snapshot;  -- 0,0582

-- oficial (saldos) vs. la definición vieja de Cobranzas (cantidades)
SELECT MEASURE(`Mora`) AS mora_oficial,
       MEASURE(`Préstamos en mora`) / MEASURE(`Préstamos vigentes`) AS mora_por_cantidad
FROM andes_credito_dev.gold.mv_cartera
WHERE `Fecha de corte` = (SELECT max(snapshot_date) FROM andes_credito_dev.gold.portfolio_snapshot);
```
