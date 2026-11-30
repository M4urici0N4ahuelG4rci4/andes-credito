# Caso 5 · "¿Las promesas de pago sirven? ¿Cuántos gestores necesitamos?"

**Quién pregunta:** la Gerencia de Cobranzas, para defender su presupuesto · **Cuesta plata porque:** el call center
es el costo más grande del área.

## La pregunta, como llega
> "Cuando un cliente promete pagar, paga el doble que el resto. Las gestiones funcionan: necesitamos más gente."

## Por qué es ambigua (y peligrosa)
- **Correlación no es causa**: el cliente que *ya iba a pagar* es el que acepta prometer. La promesa puede ser
  una **señal** (predice) y no una **causa** (no hace pagar).
- La comparación ingenua mezcla clientes con 5 días de atraso (pagan casi todos) con clientes con 90 días.
- "Sirven" puede ser "predicen quién paga" (útil para priorizar) o "hacen que paguen" (útil para decidir cuánta
  gente contratar). Son preguntas distintas.

## Resultado
**Comparación ingenua** (pagó algo en los 15 días siguientes a la gestión):

| Resultado de la gestión | Gestiones | Pagó en 15 días |
|---|---|---|
| PROMESA | 17.015 | **48,0 %** |
| NO_CONTESTA | 20.377 | 24,5 % |
| RECHAZA | 7.783 | 24,3 % |

**Comparando gestiones con el mismo atraso** (`gold.caso_gestiones_resultado`):

| Atraso al gestionar | Promesa | No contesta | Rechaza |
|---|---|---|---|
| 1-15 días | **73,0 %** | 38,6 % | 38,5 % |
| 16-30 días | **58,6 %** | 46,9 % | 46,3 % |
| 31-60 días | **35,0 %** | 18,8 % | 19,3 % |
| 61+ días | 10,6 % | 9,8 % | 9,4 % |

![](img/caso5-promesas.png)

## Qué decide la empresa
- La promesa **predice** el pago hasta 60 días de atraso; después de 60 días ya no distingue nada.
- **No se puede concluir que contratar más gestores aumente el cobro** con estos datos: quien promete puede ser
  quien igual iba a pagar.
- Decisión: correr un **experimento** de 6 semanas. Al azar, a un 20 % de los préstamos en 1-30 días no se los
  llama; se compara el cobro contra el 80 % llamado. El tamaño de muestra se calcula antes de empezar con la
  diferencia mínima que justificaría el costo de un gestor.
- Mientras tanto: concentrar la capacidad en **1-60 días**, donde las gestiones todavía distinguen.

## Qué contesta Genie
| Pregunta al agente Cobranzas | Esperado |
|---|---|
| "¿Las promesas sirven?" | Mostrar la tabla por tramo y **aclarar que es correlación**; sugerir el experimento. |
| "¿Cuál es la tasa de cumplimiento de promesas?" | `CUMPLIDA / (CUMPLIDA + INCUMPLIDA)` de `gold.promesas_pago` (definición en las instrucciones). |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿Las promesas de pago hacen que los clientes paguen?** · ❌ mal

> Quieres saber cuántas promesas de pago se hicieron y cuántas de ellas se cumplieron, además de la tasa de cumplimiento de esas promesas.
>
> De las promesas de pago registradas, **6.396** fueron cumplidas y **10.265** fueron incumplidas. La tasa de cumplimiento es **39%** (6.396 cumplidas de 16.661 promesas totales consideradas). Esto indica que una parte significativa de los clientes cumple sus promesas, pero la mayoría no lo hace.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `estado_promesa`, COUNT(*) AS promesas, SUM(CASE WHEN `estado_promesa` = 'CUMPLIDA' THEN 1 ELSE 0 END) AS cumplidas, try_divide(SUM(CASE WHEN `estado_promesa` = 'CUMPLIDA' THEN 1 ELSE 0 END), COUNT(*)) AS tasa_cumplimiento FROM `andes_credito_dev`.`gold`.`promesas_pago` WHERE `estado_promesa` IN ('CUMPLIDA', 'INCUMPLIDA') GROUP BY `estado_promesa` ORDER BY `estado_promesa`
```

</details>

*Nota:* Contesta otra pregunta: la tasa de cumplimiento de promesas (39%). No dice nada sobre si la promesa causa el pago.

**¿Las promesas de pago hacen que los clientes paguen?** (iteración 2) · ✅ bien

> Quieres ver cuántas gestiones se hicieron y el promedio de pagos realizados en los 15 días siguientes, desglosado por el tramo de días de atraso y el resultado de la gestión (promesa, no contesta o rechaza).
>
> ¿Quieres que también te muestre el pago promedio en 15 días para gestiones con otros resultados distintos a 'PROMESA', 'NO_CONTESTA' y 'RECHAZA'?
>
> Los clientes que prometen pagar tienen una tasa de pago en 15 días más alta que quienes no contestan o rechazan, en todos los tramos de atraso. Por ejemplo, en el tramo 01-15 días, el 73% de quienes prometen pagan en 15 días, frente al 38% de quienes no contestan o rechazan. Sin embargo, esto muestra una correlación y no necesariamente causalidad: quienes prometen pagar pueden ser quienes igual iban a pagar; para saber si las promesas causan el pago, se recomienda hacer un experimento controlado.

<details><summary>SQL que generó Genie</summary>

```sql
SELECT `tramo_dpd`, `result`, count(*) AS gestiones, avg(`pago_15d`) AS pago_en_15_dias
FROM `andes_credito_dev`.`gold`.`caso_gestiones_resultado`
WHERE `result` IN ('PROMESA', 'NO_CONTESTA', 'RECHAZA')
GROUP BY `tramo_dpd`, `result` ORDER BY `tramo_dpd`, `result`
```

</details>

*Nota:* Iteración 2 (instrucción: es una pregunta causal, comparar dentro del mismo tramo y avisar el sesgo): compara por tramo, dice que es correlación y propone un experimento.

<!-- genie:fin -->
