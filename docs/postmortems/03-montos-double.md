# Postmortem 03 — La cobranza no cierra con el core por centavos

**Estado:** resuelto · **Severidad:** media · **Ticket:** "La cobranza del mes no cierra con el core por centavos" (Contabilidad)

## Resumen
La primera versión ingestaba los JSON de pagos con inferencia de esquema: los montos quedaban como `DOUBLE`.
Al sumar cientos de miles de pagos, el error de representación binaria acumulaba diferencias de centavos
contra el core (que usa `NUMERIC(18,2)`). Contabilidad concilia al centavo: el número "casi igual" es un número mal.

## Impacto
- Conciliación mensual de cobranza con diferencias, horas de contabilidad buscando el error.
- Pérdida de confianza en los números del lakehouse.

## Causa raíz
Tipos inferidos en bronze + montos serializados como número JSON. `float` no puede representar exactamente
valores como 0,10.

## Detección
Control `conciliacion_montos` (diferencia relativa distinta de cero). Reproducible en local:
`python -m generators.chaos.inc03_montos_double` compara la suma en float vs. Decimal vs. el core.

## Solución
- Esquemas **explícitos** en bronze con `DECIMAL(18,2)` para todo monto (`src/pipelines/transformations/bronze/`).
- Los extractores y el simulador serializan montos como **string** (`"1234.50"`), nunca número
  (`andes_credito.landing.dumps`).
- `andes_credito.rules.money()` rechaza `float`.

## Cómo evitamos que vuelva
- Tests `test_money_rechaza_float` y `test_float_no_concilia`; test de integración que verifica que el
  export de pagos tiene montos como string.
- Conciliación de montos en cada corrida (FAIL por encima del 0,1 %, WARN ante cualquier diferencia).

## Evidencia
```sql
SELECT * FROM andes_credito_dev.ops.conciliacion_core;
```
