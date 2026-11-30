# Genie contesta distinto que el dashboard

1. Abrir la conversación y mirar el **SQL generado** (botón "Show code").
2. ¿Usa `MEASURE(\`Mora\`)` de `gold.mv_cartera`? Si calcula la fórmula a mano o cuenta filas → falta
   instrucción o el agente no tiene la Metric View como fuente.
3. ¿Filtra **una** fecha de corte? Si suma saldos de varias fechas → reforzar la instrucción de stock.
4. Corregir en `src/genie/<agente>.yml` (instrucciones, ejemplos SQL) y **agregar la pregunta como benchmark**.
5. `python scripts/deploy_genie.py --agent <agente>` y `python scripts/genie_eval.py --agent <agente>`
   tienen que dar 100 % antes de promover a prod (el workflow de deploy lo exige).
