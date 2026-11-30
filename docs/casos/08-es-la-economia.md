# Caso 8 · "¿La mora es por la economía?"

**Quién pregunta:** el Directorio (y cualquiera que lea el diario) · **Cuesta plata porque:** si es la economía, la
empresa no puede hacer mucho; si no lo es, hay que actuar.

## La pregunta, como llega
> "Con la caída del salario y del consumo, es lógico que la mora suba. No es culpa nuestra."

## Por qué es ambigua
- Es la única parte del proyecto con **datos reales**: salario real, inflación y actividad de cada sector (INDEC) y
  tasas (BCRA). Son independientes de la simulación.
- **Dos series con tendencia siempre "correlacionan"**: la mora de una cartera joven sube mes a mes, y el salario real
  viene cayendo. La correlación en el tiempo no prueba nada.
- Una forma de controlar: comparar **rubros entre sí** en el mismo período. Si fuera la economía, los rubros cuya
  actividad cae deberían empeorar más.

## Resultado (`gold.caso_mora_vs_macro`, datos reales hasta 2026-08)
- En el tiempo: mora vs. salario real (2 meses antes) → correlación **−0,57**. Mora vs. actividad del rubro → **−0,28**.
- **Entre rubros** (cambio de mora en 4 meses vs. actividad promedio del sector):

| Rubro | Actividad real del sector | Cambio de la mora |
|---|---|---|
| Gastronomía (EMAE hoteles y restaurantes) | **+2,4 %** | +3,2 puntos |
| Comercio | −1,8 % | +3,5 puntos |
| Industria (textil) | −2,9 % | +2,4 puntos |
| Construcción (oficios) | −0,5 % | +4,3 puntos |
| Transporte | −0,6 % | +4,4 puntos |
| Servicios (EMAE general) | 0,0 % | +3,6 puntos |

Correlación entre rubros: **0,25** (sin relación clara).

![](img/caso8-macro.png)

## Qué decide la empresa
- **La economía no explica la suba**: todos los rubros empeoran parecido, crezca o caiga su sector. Gastronomía
  crece y su mora sube igual que comercio, que cae. La explicación principal es interna (caso 1).
- El salario real cayendo es un **viento en contra común** que no se puede medir con 16 meses de una sola empresa.
  Para medirlo: comparar contra la mora del sistema financiero que publica el BCRA (siguiente fuente a agregar).
- Lo confirmó el laboratorio: sin la economía real la mora de hoy sería solo **0,4 puntos** menor
  ([análisis ciego](09-analisis-ciego-y-revelacion.md)).

## Qué contesta Genie
| Pregunta al agente Riesgo | Esperado |
|---|---|
| "¿La mora sube por la inflación?" | Mostrar `silver.macro_mensual` y la mora, **advertir que correlación en el tiempo no es causa**, y mostrar la comparación entre rubros. |
| "¿Cuál fue la inflación de octubre?" | Dato real de `silver.macro_mensual` (BCRA / INDEC). |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿La mora sube por la inflación?** · ❌ mal

> Estás buscando ver la relación entre la mora y la inflación interanual mes a mes, desglosada por rubro.
>
> La mora y la inflación interanual muestran una tendencia ascendente en los mismos períodos, lo que indica que la suba de la mora coincide con la suba de la inflación. Algunos valores representativos son:
> - **COMERCIO**: mora 0,004 (oct-25), mora 0,083 (oct-26), inflación interanual 31,3 % (oct-25), 33,1 % (oct-26)
> - **TEXTIL**: mora 0,0008 (oct-25), mora 0,0857 (oct-26), inflación interanual 31,3 % (oct-25), 33,1 % (oct-26)
> - **TRANSPORTE**: mora 0,0018 (oct-25), mora 0,0960 (oct-26), inflación interanual 31,3 % (oct-25), 33,1 % (oct-26)
> - **GASTRONOMIA**: mora 0,0032 (oct-25), mora 0,0767 (oct-26), inflación interanual 31,3 % (oct-25), 33,1 % (oct-26)
> - **SERVICIOS**: mora 0,0052 (oct-25), mora 0,0850 (oct-26), inflación interanual 31,3 % (oct-25), 33,1 % (oct-26)

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `mes`, `rubro`, `mora`, `inflacion_interanual` FROM `andes_credito_dev`.`gold`.`caso_mora_vs_macro` WHERE `mora` IS NOT NULL AND `inflacion_interanual` IS NOT NULL ORDER BY `mes` ASC
```

</details>

*Nota:* Ve que la mora y la inflación suben juntas y lo presenta como explicación. Correlación temporal pura.

**¿La mora sube por la inflación?** (iteración 2) · ✅ bien

> Quieres ver cómo ha cambiado la mora en los últimos 4 meses para cada rubro y comparar ese cambio con la actividad económica promedio del rubro en los últimos 6 meses.
>
> ¿Preferirías comparar el cambio de mora y la actividad económica en otro periodo de tiempo, como 3 o 6 meses en lugar de 4 y 6 meses?
>
> En los últimos 4 meses, la mora aumentó en todos los rubros, mientras que la actividad real promedio fue negativa en la mayoría, pero positiva en Gastronomía. Ejemplos de rubros con mayor suba de mora incluyen:
> - **Transporte**: +4,4 puntos de mora, actividad real promedio -0,6 %
> - **Oficios**: +4,3 puntos de mora, actividad real promedio -0,5 %
> - **Servicios**: +3,6 puntos de mora, actividad real promedio casi nula
> - **Comercio**: +3,5 puntos de mora, actividad real promedio -1,8 %
> - **Gastronomía**: +3,2 puntos de mora, actividad real promedio +2,4 %
> Esto muestra que la suba de mora coincide con una caída de actividad en la mayoría de los rubros, pero también sube en rubros donde la actividad mejora, por lo que la economía no explica toda la diferencia.

<details><summary>SQL que generó Genie</summary>

```sql
WITH x AS (
  SELECT rubro, mes, mora, actividad_rubro_yoy FROM andes_credito_dev.gold.caso_mora_vs_macro
), ult AS (SELECT max(mes) m FROM x WHERE mora IS NOT NULL)
SELECT rubro,
       max(CASE WHEN mes = (SELECT m FROM ult) THEN mora END)
         - max(CASE WHEN mes = add_months((SELECT m FROM ult), -4) THEN mora END) AS cambio_mora_4m,
       avg(actividad_rubro_yoy) FILTER (WHERE mes > add_months((SELECT m FROM ult), -6)) AS actividad_real_promedio
FROM x GROUP BY rubro ORDER BY cambio_mora_4m DESC
```

</details>

*Nota:* Iteración 2 (instrucción: comparar rubros con distinta actividad): la mora sube en todos los rubros, aun donde la actividad no cae, así que la macro no lo explica.

**¿Subieron las tasas de los préstamos nuevos?** · ✅ bien

> Quieres ver cómo ha evolucionado la tasa nominal anual promedio (TNA) de los préstamos nuevos, desglosada por mes de originación y banda de score.
>
> Las tasas promedio de los préstamos nuevos se mantuvieron estables dentro de cada banda de score entre agosto 2025 y noviembre 2026, sin subas significativas en ningún segmento. Por ejemplo, para la banda "2. 540-599" la tasa pasó de **90,3%** en agosto 2025 a **92,3%** en noviembre 2026, mientras que para "5. 720+" fue de **73,9%** a **74,0%** en el mismo período. 
>
> En todos los segmentos, la variación fue mínima y no se observan aumentos relevantes en la tasa nominal anual por banda.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT date_trunc('MONTH', `cosecha`) AS mes_originacion, `score_band`, `tna_promedio` FROM `andes_credito_dev`.`gold`.`caso_tna_por_banda` WHERE `score_band` IS NOT NULL AND `cosecha` IS NOT NULL AND `tna_promedio` IS NOT NULL GROUP BY ALL ORDER BY mes_originacion ASC, `score_band` ASC
```

</details>

*Nota:* Compara dentro de cada banda de score: las tasas no subieron.

<!-- genie:fin -->
