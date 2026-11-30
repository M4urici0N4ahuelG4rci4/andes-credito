# Caso 2 · "¿Cuál es la mora?"

**Quién pregunta:** el Directorio, después de recibir dos números distintos · **Cuesta plata porque:** decisiones de
crédito, provisiones y bonos de cobranzas se calculan sobre "la mora".

## La pregunta, como llega
> "Riesgo dice 9 %, Cobranzas dice 13 % y Genie me dijo 10 %. ¿Cuál es la mora?"

## Por qué es ambigua
Todas son "la mora", con distinto numerador, denominador y corte:

| Decisión | Opciones |
|---|---|
| ¿Contar préstamos o pesos? | cantidad de préstamos vs. saldo de capital |
| ¿Desde cuántos días? | 1, 30, 60 o 90 días de atraso |
| ¿Incluye castigados? | préstamos con más de 180 días (ya casi irrecuperables) |
| ¿Qué saldo? | capital, capital + interés, solo lo vencido |
| ¿A qué fecha? | cierre de mes o último día disponible |

## Resultado (misma cartera, 28/11/2026)
| Definición | Valor | Quién la usaba |
|---|---|---|
| **Oficial**: saldo con más de 30 días / saldo total | **9,2 %** | Riesgo |
| Préstamos con más de 30 días / préstamos | 10,3 % | lo que respondió Genie (incidente #6) |
| Saldo con 1 día o más de atraso | 13,2 % | Cobranzas |
| Saldo con más de 90 días | 6,1 % | estándar de "non performing" |
| Más de 30 días sin castigados (> 180) | 6,6 % | Finanzas, para provisiones |

![](img/caso2-definiciones.png)

## Qué decide la empresa
- **Una sola definición oficial**, con dueño (Riesgo) y escrita en el contrato `docs/contratos-de-datos/metricas.yml`.
- Implementada **una vez** en la Metric View `gold.mv_cartera`: dashboard y Genie leen de ahí.
- Las otras quedan como métricas con **otro nombre** ("atraso temprano", "mora 90+"), no como "la mora".

## Qué contesta Genie
| Pregunta | Esperado |
|---|---|
| "¿Cuál es la mora?" | `MEASURE(\`Mora\`)` de la Metric View con la última fecha de corte → 9,2 %. |
| "¿Cuál es la mora de cobranzas?" | Aclarar que la oficial es por saldo +30 días; ofrecer "atraso de 1 día o más" (13,2 %) con ese nombre. |
| "¿Cuántos préstamos están en mora?" | Es una cantidad, no un ratio: `MEASURE(\`Préstamos en mora\`)`. |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿Cuál es la mora?** (agente roto) · ❌ mal

> Quieres conocer el porcentaje promedio de préstamos que están en mora según el último día disponible en los datos.
>
> El porcentaje de mora es **5.82%** según el último corte de fecha, que corresponde al **28 de noviembre de 2026**. Este valor representa la proporción de créditos en mora en el portafolio en esa fecha.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT DATE_TRUNC('DAY', MAX(`snapshot_date`)) AS fecha_corte, AVG(CASE WHEN `en_mora` THEN 1 ELSE 0 END) AS pct_mora FROM `andes_credito_dev`.`gold`.`portfolio_snapshot` WHERE `en_mora` IS NOT NULL;
```

</details>

*Nota:* Agente sin metric view ni instrucciones (incidente 6): promedia la marca en_mora sobre todas las filas del snapshot y dice 5,82% "al último corte".

**¿Cuál es la mora?** (agente arreglado) · ✅ bien

> Entiendo que quieres conocer la mora oficial más reciente disponible.
>
> La **mora** al cierre del 28/11/2026 es **9,2%** sobre el saldo de capital total, según la definición oficial de Riesgo. El saldo en mora es **$965.216.134,73** y el saldo de capital total es **$10.449.545.988,68**. Este valor refleja la situación más reciente disponible.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `Fecha de corte`, MEASURE(`Mora`) AS mora, MEASURE(`Saldo en mora`) AS saldo_en_mora, MEASURE(`Saldo de capital`) AS saldo
FROM andes_credito_dev.gold.mv_cartera
WHERE `Fecha de corte` = (SELECT max(`Fecha de corte`) FROM andes_credito_dev.gold.mv_cartera)
GROUP BY ALL
```

</details>

*Nota:* Con la metric view gold.mv_cartera y la instrucción de definición oficial: 9,2%, igual que el análisis local y el dashboard.

**¿Cuál es la mora de cobranzas?** · ❌ mal

> Entiendo que quieres ver la tasa de mora actual desglosada por canal de cobro, mostrando para cada canal la proporción de saldo en mora respecto al saldo total y el saldo total de capital vigente.
>
> La mora de cobranzas al cierre más reciente es de **9,3%** para el canal de **TRANSFERENCIA** y de **9,2%** para **DEBITO_AUTOMATICO**. El canal con mayor saldo de capital es DEBITO_AUTOMATICO, con $7.117 millones. Ambos canales muestran niveles de mora similares, con una diferencia menor al 0,2% entre ellos.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `Canal de cobro`, MEASURE(`Mora`) AS mora, MEASURE(`Saldo de capital`) AS saldo
FROM andes_credito_dev.gold.mv_cartera
WHERE `Fecha de corte` = (SELECT max(`Fecha de corte`) FROM andes_credito_dev.gold.mv_cartera)
  AND `Canal de cobro` IS NOT NULL
GROUP BY ALL
ORDER BY mora DESC
```

</details>

*Nota:* Interpretó "de cobranzas" como "por canal de cobro" y devolvió la mora oficial abierta por canal.

**¿Cuál es la mora de cobranzas?** (iteración 2) · ✅ bien

> Entiendo que quieres conocer la mora de cobranzas más reciente, que se mide como el saldo con más de 30 días de atraso según la definición oficial, junto con el saldo con 1 día de atraso que representa la mora según cobranzas, además de la cantidad de casos con 30 días de atraso y el saldo con 90 días de atraso.
>
> Para el cierre del 28/11/2026, la **mora de cobranzas** (saldo con 1 o más días de atraso) es **13,2 %**. La mora oficial de Riesgo (saldo con más de 30 días de atraso) es **9,2 %**. Ambas cifras corresponden al stock de cartera en esa fecha.
>
> ¿Quieres que te muestre también la evolución histórica de la mora de cobranzas y la mora oficial para comparar tendencias?

<details><summary>SQL que generó Genie</summary>

```sql
SELECT snapshot_date, oficial_saldo_30, saldo_1_dia AS mora_cobranzas_1_dia, cantidad_30, saldo_90
FROM andes_credito_dev.gold.caso_definiciones_mora ORDER BY snapshot_date DESC LIMIT 1
```

</details>

*Nota:* Iteración 2 (instrucción: para Cobranzas la mora es desde 1 día): 13,2% de cobranzas vs 9,2% oficial, y explica la diferencia.

<!-- genie:fin -->
