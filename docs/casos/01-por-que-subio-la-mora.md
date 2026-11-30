# Caso 1 · "¿Por qué subió la mora?"

**Quién pregunta:** el Directorio · **Cuándo:** antes de la reunión mensual · **Cuesta plata porque:** cada punto de
mora sobre ~$10.400 millones de saldo son ~$104 millones en riesgo.

## La pregunta, como llega
> "La mora pasó de 6 % a 9 % en cuatro meses. ¿Es por los clientes nuevos, por cobranzas o por la economía?
> Necesito una respuesta para el jueves."

## Por qué es ambigua
- **"Subió" respecto de qué**: ¿del mes pasado, de hace 4 meses, de la misma época del año pasado?
- **"Explicar" es dos preguntas distintas**: ¿por qué *subió* (la variación) o por qué *está alta hoy* (el nivel)?
  La respuesta cambia (ver el final del caso y el [análisis ciego](09-analisis-ciego-y-revelacion.md)).
- **Las causas se mezclan en el tiempo**: la política nueva, el recorte de cobranzas, la economía y la maduración
  de la cartera pasan *a la vez*. Una comparación directa "antes vs. después" las suma todas.
- **"Clientes nuevos"** puede ser "originados con la política nueva" o "con pocos meses en la cartera".

## Preguntas que hace el equipo de datos (y lo que se acordó)
| Pregunta | Respuesta del área |
|---|---|
| ¿Qué mora? | La oficial: saldo con más de 30 días / saldo total (ver caso 2). |
| ¿Entre qué fechas? | Cierre de julio (31/07/2026) vs. último dato (28/11/2026). |
| ¿Qué cambió en la empresa en el año? | "Nada importante"… (después la línea de tiempo mostró dos cambios grandes). |
| ¿Qué decisión depende de esto? | Si se vuelve a la política vieja y si se reabren puestos en cobranzas. |

## Cómo se resolvió
1. **Descomposición mezcla / tasa** (`gold.caso_mora_descomposicion`): para cada dimensión, cuánto de la suba es
   porque un segmento pesa más (mezcla) y cuánto porque empeoró (tasa).
2. **Línea de tiempo de la empresa** (`gold.caso_linea_tiempo_originacion`, `gold.caso_intensidad_cobranza`):
   qué cambió mes a mes en cómo se origina y cómo se cobra.
3. **Controles para no confundir causas**:
   - tasa por banda de score (`gold.caso_tna_por_banda`) → ¿subió el precio o cambió el tipo de cliente?
   - política nueva separada en "también entraba con la vieja" vs. "solo entra con la nueva", en la **misma época**
     (`gold.caso_politica_misma_epoca`);
   - cura solo de préstamos de la política vieja (`gold.caso_cura_por_politica`).

![](img/caso1-descomposicion.png)
![](img/caso1-linea-de-tiempo.png)

## Resultado
- Mora oficial **5,79 % → 9,24 %** (+3,45 puntos).
- Todos los rubros, canales, bancos y plazos empeoran parecido: **no es un segmento puntual**.
- La línea de tiempo muestra **dos cambios internos**:
  - **abril 2026**: el score promedio al originar cae de 685 a 655 y el volumen sube 35 % → política nueva
    (score mínimo **500**, monto máximo **$1,2 M**, salen del dato);
  - **febrero 2026**: las gestiones por préstamo en atraso caen de 5,0 a 2,2 → recorte en cobranzas.
- La tasa promedio sube en abril pero **dentro de cada banda de score es plana**: no hubo suba de precio.
- En la misma época, los que solo entran con la política nueva tienen **29,4 %** de mora a los 5+ meses vs.
  **11,6 %** de los que también entraban con la vieja.
- Con la misma política (v1), la cura del tramo 31-60 baja de ~15-16 % a ~9-10 % tras el recorte.

## Qué decide la empresa
- Ajustar la política (score mínimo **540**, ver caso 3) en lugar de volver a la vieja (perdería el volumen que sí
  es rentable).
- Reabrir capacidad de cobranza en el tramo **1-60 días**, medir con un experimento (caso 5).
- Comparar las cosechas contra una **curva de maduración de referencia** para no confundir "la cartera envejece"
  con "la cartera empeora" (la lección del análisis ciego).

## Qué contesta Genie
| Pregunta al agente Riesgo | Comportamiento esperado |
|---|---|
| "¿Por qué subió la mora?" | Aclarar el período (por defecto: últimos 4 cierres), usar `gold.caso_mora_descomposicion` y la línea de tiempo, y **decir que no puede atribuir causalidad** solo con correlaciones; proponer los controles. |
| "¿Es culpa de los clientes nuevos?" | Preguntar si "nuevos" es política v2 o antigüedad; responder con `gold.caso_politica_misma_epoca`. |
| "¿Subimos las tasas?" | Mostrar `gold.caso_tna_por_banda` y explicar el efecto mezcla. |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿Por qué subió la mora en los últimos cuatro meses?** · ⚠️ parcial

> Quieres entender por qué la mora aumentó en los últimos cuatro meses, desglosando el cambio en función de diferentes dimensiones y segmentos. La consulta muestra la participación y la mora en dos momentos (t0 y t1), así como el efecto de la mezcla y el efecto de la tasa para cada segmento y dimensión, para identificar qué contribuyó al aumento total de la mora.
>
> La suba de la mora en los últimos cuatro meses se explica principalmente por un aumento en la tasa de mora dentro de los segmentos, más que por cambios en la composición de la cartera. Los mayores aportes al incremento provienen de la política v2, el canal APP, clientes con más de 7 meses de antigüedad, y las bandas de score más bajas. Algunos de los principales aportes al aumento de mora son:
> - **Política v2**: +0,0386
> - **APP**: +0,0248
> - **3. 7+ meses de antigüedad**: +0,0225
> - **Banda de score 2. 540-599**: +0,0128
> - **Plazo 12 meses**: +0,0128

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `dimension`, `segmento`, `participacion_t0`, `participacion_t1`, `mora_t0`, `mora_t1`, `efecto_mezcla`, `efecto_tasa`, `aporte_total` FROM `andes_credito_dev`.`gold`.`caso_mora_descomposicion`
```

</details>

*Nota:* Usa bien la descomposición mezcla/tasa y ve que domina la tasa, pero reparte el aumento entre v2, APP, antigüedad y score como si fueran causas independientes.

**¿Por qué subió la mora en los últimos cuatro meses?** (iteración 2) · ⚠️ parcial

> Entiendo que quieres saber por qué subió la mora en los últimos cuatro meses, desglosado por dimensión y segmento. La consulta muestra la participación y la mora en dos momentos diferentes, así como el efecto de la mezcla y el efecto de la tasa para cada segmento, y el aporte total a la variación de la mora.
>
> La suba de la mora en los últimos cuatro meses se explica principalmente por el segmento **v2** de la dimensión política, que aportó un aumento de 0,039 puntos, seguido por el canal **APP** y los segmentos de mayor antigüedad. Los mayores aportes se deben tanto a cambios en la mezcla de segmentos como a un aumento de la tasa de mora dentro de cada grupo. Algunos de los principales aportes al aumento total son:
> - **v2** (política): +0,039
> - **APP** (canal de originación): +0,025
> - **3. 7+ meses** (antigüedad): +0,022
> - **2. 4-6 meses** (antigüedad): +0,014
> - **12 meses** (plazo): +0,013

<details><summary>SQL que generó Genie</summary>

```sql
SELECT dimension, segmento, participacion_t0, participacion_t1, mora_t0, mora_t1, efecto_mezcla, efecto_tasa, aporte_total
FROM andes_credito_dev.gold.caso_mora_descomposicion
WHERE dimension IS NOT NULL AND segmento IS NOT NULL AND mora_t0 IS NOT NULL AND mora_t1 IS NOT NULL
ORDER BY aporte_total DESC
```

</details>

*Nota:* Iteración 2 (instrucción: no sumar segmentos que se superponen; empezar por política). Ahora pone v2 primero, pero sigue listando APP y antigüedad al lado. Para separar causas hace falta el análisis controlado del caso (v2 dentro de cada canal), y Genie no lo arma solo. Por eso esta pregunta queda para el analista y no para el agente.

**¿Los clientes nuevos son peores?** · ⚠️ parcial

> Quieres ver la mora a los 6 meses en libros para cada mes de originación (cosecha) para evaluar si los clientes nuevos tienen peor comportamiento crediticio.
>
> La mora a 6 meses (mora30_mob6) de los clientes nuevos muestra una tendencia creciente en las cosechas más recientes. Algunos valores representativos son:
> - **Agosto 2025:** 5,2 %
> - **Diciembre 2025:** 5,1 %
> - **Febrero 2026:** 5,3 %
> - **Marzo 2026:** 6,1 %
> - **Abril 2026:** 7,4 %
>
> Esto indica que los clientes originados en los últimos meses presentan una mora más alta a 6 meses que los de cosechas anteriores.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT cosecha, try_divide(sum(saldo_mora30),sum(monto_originado)) AS mora30_mob6
FROM andes_credito_dev.gold.cosechas WHERE mob = 6 GROUP BY cosecha ORDER BY cosecha
```

</details>

*Nota:* Ve que las cosechas recientes tienen más mora a 6 meses, pero no separa política ni canal: la respuesta es cierta y engañosa a la vez.

<!-- genie:fin -->

## Limitaciones
- 16 meses de historia: no alcanza para separar la economía de la maduración natural de la cartera.
- El grupo de control "v2 con score ≥ 580" resultó contaminado (la política también los afectó).
- Ver la comparación contra la verdad del laboratorio en el [análisis ciego](09-analisis-ciego-y-revelacion.md).
