# Caso 3 · "¿Nos conviene prestarle a los de score bajo?"

**Quién pregunta:** Comercial (quiere más volumen) y Riesgo (quiere menos mora), cada uno con su respuesta ·
**Cuesta plata porque:** define cuántos préstamos se dan y cuánto se pierde.

## La pregunta, como llega
> Comercial: "La política nueva trajo 35 % más de préstamos, es un éxito."
> Riesgo: "La mora de esos clientes es el triple, hay que volver atrás."

## Por qué es ambigua
- "Conviene" puede ser más clientes, más ingresos o más **ganancia después de pérdidas**. Se acordó la última.
- La mora alta no alcanza para decir que no conviene: esos clientes **pagan más tasa**.
- Los préstamos nuevos todavía no terminaron de pagar: hay que **estimar** la pérdida de vida con supuestos.
- Prestar tiene un costo: la plata se fondea a una tasa de mercado.

## Definición acordada (supuestos explícitos, cambiables en el SQL)
- Probabilidad de default de vida ≈ 1,6 × préstamos con más de 60 días de atraso a los 4-6 meses en libros.
- Pérdida dado default = 85 % del capital.
- Ingreso por interés ≈ TNA × capital × plazo / 24 (saldo medio).
- **Costo de fondeo = tasa BADLAR real del BCRA** (último mes: **22,4 %**), sobre el mismo saldo medio.

## Resultado (`gold.caso_margen_por_score`)
| Banda de score | Préstamos observados | TNA | Default temprano | Pérdida esperada | Fondeo | **Margen esperado** |
|---|---|---|---|---|---|---|
| < 540 | 803 | 96,7 % | 16,4 % | 22,4 % | 10,0 % | **−0,5 %** |
| 540-599 | 4.044 | 91,6 % | 10,2 % | 13,9 % | 10,2 % | **+10,8 %** |
| 600-659 | 9.182 | 86,7 % | 7,0 % | 9,5 % | 10,4 % | **+15,8 %** |
| 660-719 | 8.719 | 81,5 % | 4,8 % | 6,5 % | 10,4 % | **+17,9 %** |
| 720+ | 7.852 | 74,0 % | 3,2 % | 4,4 % | 10,4 % | **+17,7 %** |

![](img/caso3-margen-score.png)

## Qué decide la empresa
- Los dos tenían parte de razón: el volumen nuevo **sí gana plata entre 540 y 579**, pero **debajo de 540 pierde**.
- Recomendación: **score mínimo 540** (no volver a 580). Revisar en 3 meses con las cosechas más maduras.
- Si sube la BADLAR (dato real, se actualiza solo), el corte rentable sube: la vista lo recalcula.

## Qué contesta Genie
| Pregunta | Esperado |
|---|---|
| "¿Conviene aprobar scores más bajos?" | Aclarar que "conviene" = margen después de pérdidas y fondeo; mostrar la tabla y **los supuestos**. |
| "¿Cuál es el score mínimo rentable?" | La banda más baja con margen positivo (540-599), con la advertencia de que es una estimación. |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿Nos conviene aprobar clientes con score bajo?** · ✅ bien

> Entiendo que quieres saber si es conveniente aprobar clientes con un score bajo, viendo el margen esperado y otros indicadores financieros por banda de score.
>
> Los clientes con score bajo (menos de 540) muestran un **margen esperado negativo (-1,0 %)**, lo que indica que no conviene aprobarlos bajo las condiciones actuales. A medida que el score aumenta, el margen esperado mejora, siendo **positivo y creciente** en las bandas superiores. El riesgo de pérdida y el default temprano también son significativamente mayores en los scores bajos.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT score_band, prestamos_observados, margen_esperado_pct, pd_vida_estimada, perdida_esperada_pct, costo_fondeo_pct, badlar_real, tna_promedio, ingreso_interes_pct, default_temprano
FROM andes_credito_dev.gold.caso_margen_por_score
WHERE score_band IS NOT NULL
ORDER BY score_band ASC
```

</details>

*Nota:* Usa gold.caso_margen_por_score: margen esperado −1,0% debajo de 540, positivo arriba.

<!-- genie:fin -->

## Limitaciones
Pocas cosechas maduras en la banda < 540 (803 préstamos): intervalo de confianza amplio. Los supuestos (1,6 × y 85 %)
se tienen que validar con la historia real de recupero.
