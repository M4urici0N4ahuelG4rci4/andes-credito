# Caso 7 · "¿La lista de cobranza sirve?"

**Quién pregunta:** los supervisores del call center ("la lista nos manda a llamar a gente que no paga") ·
**Cuesta plata porque:** el orden de llamado define cuánto se recupera con la misma gente.

## La pregunta, como llega
> "La lista prioriza mal: llamamos a los primeros y muchos no pagan."

## Por qué es ambigua
- **¿Qué es "servir"?** La lista ordena por **recupero esperado en $** (monto vencido × probabilidad de pago), no por
  probabilidad. Puede tener razón el supervisor (el primero de la lista no siempre paga) y la lista igual servir
  (los primeros traen más plata).
- Evaluar la lista con datos de hoy es trampa: hay que **reconstruir la lista que existía cada día** y mirar qué
  pasó después (backtest).

## Cómo se resolvió (`gold.caso_backtest_priorizacion`)
A cada cierre de mes se arma la lista **con lo que se sabía ese día** (atraso, historial de pagos hasta esa fecha) y
se mira quién pagó en los 30 días siguientes.

## Resultado
- Por **recupero**: el 20 % de arriba de la lista trae el **37,6 %** de lo cobrado (al azar sería 20 %).
- Por **probabilidad**: el decil 1 paga en **77,8 %** de los casos y el decil 10 en **15,8 %**, pero el orden no es
  limpio en el medio (deciles 6 a 9 saltan).

![](img/caso7-backtest.png)

## Qué decide la empresa
- La lista **sirve para lo que fue diseñada** (traer más plata con la misma gente): casi duplica al azar.
- El supervisor también tiene razón: la probabilidad de pago es una fórmula simple y **ordena mal en el medio**.
  Siguiente paso: reemplazarla por un modelo entrenado (regresión logística / gradient boosting con MLflow),
  validado con este mismo backtest antes de ponerlo en producción.

## Qué contesta Genie
| Pregunta al agente Cobranzas | Esperado |
|---|---|
| "¿A quién llamo primero?" | `gold.priorizacion_cobranza` por `prioridad`. |
| "¿La lista funciona?" | Explicar que ordena por recupero en $ y mostrar el backtest. |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿La lista de cobranza funciona?** · ✅ bien

> Estás buscando evaluar la efectividad de la lista de cobranza agrupando los préstamos por decil de prioridad. Quieres ver el promedio del recupero esperado, la tasa promedio de pago en los 30 días siguientes y el monto promedio cobrado en esos 30 días para cada decil.
>
> La lista de cobranza muestra que los deciles con mayor recupero esperado (decil 1) también tienen el monto cobrado más alto en los 30 días siguientes, mientras que los deciles más bajos (decil 10) tienen montos cobrados y recupero esperado significativamente menores. Ejemplos incluyen:
> - **Decil 1**: recupero esperado promedio $81.236, monto cobrado $103.842, tasa de pago 54%
> - **Decil 5**: recupero esperado promedio $21.679, monto cobrado $43.455, tasa de pago 56%
> - **Decil 10**: recupero esperado promedio $4.011, monto cobrado $19.314, tasa de pago 53%
> Esto indica que la priorización por recupero esperado logra concentrar la mayor recuperación en los primeros deciles de la lista.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `decil`, AVG(`recupero_esperado`) AS `recupero_esperado_promedio`, AVG(`pago_30d`) AS `tasa_pago_30d`, AVG(`cobrado_30d`) AS `monto_cobrado_30d_promedio`
FROM `andes_credito_dev`.`gold`.`caso_backtest_priorizacion`
WHERE `decil` IS NOT NULL
GROUP BY `decil`
ORDER BY `decil` ASC
```

</details>

*Nota:* Backtest por decil de prioridad: el recupero cae de forma monótona del decil 1 al 10.

**¿A qué 10 clientes llamo primero hoy?** · ✅ bien

> Quieres ver los 10 clientes con mayor prioridad para llamar hoy, mostrando su prioridad, ID del préstamo, nombre del cliente, teléfono, días de atraso, monto vencido, probabilidad de pago y recupero esperado.
>
> Hoy, los primeros 10 clientes a llamar según la prioridad de recupero esperado son:
> - **Genaro Godoy** (tel: +54 9 11 6956-1797, recupero esperado: $172.250, prioridad 1)
> - **Renzo Moreno** (tel: +54 9 11 2048-6991, recupero esperado: $152.274, prioridad 2)
> - **Emma Gonzalez** (tel: +54 9 11 2457-2416, recupero esperado: $149.063, prioridad 3)
> - **Luz Milagros Fernandez** (tel: +54 9 11 6900-5797, recupero esperado: $142.581, prioridad 4)
> - **Martín Gomez** (tel: +54 9 11 6403-4961, recupero esperado: $142.123, prioridad 5)
> - **Valentino Fernandez** (tel: +54 9 11 3550-6927, recupero esperado: $141.819, prioridad 6)
> - **Valentina Perez** (tel: +54 9 11 3513-4857, recupero esperado: $136.468, prioridad 7)
> - **Emilia Ponce** (tel: +54 9 11 4322-6142, recupero esperado: $133.501, prioridad 8)
> - **Lautaro Benjamin Silva** (tel: +54 9 11 5490-8324, recupero esperado: $130.088, prioridad 9)
> - **Josefina Olivera** (tel: +54 9 11 5478-2612, recupero esperado: $125.037, prioridad 10)
> El recupero esperado de estos clientes varía entre $125.037 y $172.250, priorizando los montos más altos y la probabilidad de pago.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT prioridad, loan_id, cliente, telefono, dpd, overdue_amount, prob_pago, recupero_esperado
FROM andes_credito_dev.gold.priorizacion_cobranza
ORDER BY prioridad
LIMIT 10
```

</details>

*Nota:* Usa la lista priorizada del día.

<!-- genie:fin -->
