# Caso 6 · "¿Cuánto vamos a perder?"

**Quién pregunta:** Finanzas, para la previsión del balance · **Cuesta plata porque:** la previsión sale del resultado
del ejercicio.

## La pregunta, como llega
> "Necesito un número de pérdida para el cierre."

## Por qué es ambigua
- **¿En qué horizonte?** 6 meses, 12 meses o la vida del préstamo.
- **¿Sobre qué cartera?** La de hoy (sin préstamos nuevos) o la proyectada.
- **¿Qué es "perder"?** Llegar a 90+ días, castigar, o el capital neto de lo que se recupera después.

## Definición acordada
Cartera de hoy, horizonte 6 meses, pérdida = saldo que llega a 90+ días × 85 % (pérdida dado default) + el saldo que
ya está en 90+ × 85 %. Las probabilidades salen de la **matriz de transición promedio de los últimos 3 cierres**
(`gold.caso_matriz_transicion`) aplicada 6 veces (cadena de Markov).

## Resultado
| Bucket hoy | Saldo (millones $) | Probabilidad de llegar a 90+ en 6 meses |
|---|---|---|
| Al día | 9.074 | 6,0 % |
| 1-30 | 410 | 49,7 % |
| 31-60 | 183 | 91,0 % |
| 61-90 | 148 | 99,2 % |
| 90+ | 635 | (ya está) |

**Pérdida esperada ≈ $1.444 millones = 13,8 % del saldo** ($10.450 millones).

![](img/caso6-perdida.png)

## Qué decide la empresa
- Provisión de referencia: 13,8 % del saldo, con un rango (las transiciones de los últimos 3 meses son las peores
  del año; con el promedio anual da menos).
- La sensibilidad más grande está en **1-30 días** (≈50 % termina en 90+): cada punto que cobranzas cure ahí baja
  la pérdida. Conecta con los casos 1 y 5.

## Qué contesta Genie
| Pregunta | Esperado |
|---|---|
| "¿Cuánto vamos a perder?" | Preguntar horizonte y cartera; si no hay respuesta, asumir 6 meses / cartera actual **y decirlo**; usar roll rates. |
| "¿Qué % de los que están en 1-30 pasa a 31-60?" | Directo de `gold.roll_rates`. |

<!-- genie:inicio -->

### Respuesta real de Genie

Workspace Databricks Free Edition, catálogo `andes_credito_dev`, 28/11/2026. Texto tal cual lo devolvió la Conversation API (`scripts/genie_ask.py`); captura en [`do../capturas/azure/24-genie-ambiguas.png`](../capturas/azure/24-genie-ambiguas.png).

**¿Cuánto vamos a perder?** · ✅ bien

> ¿Podrías aclarar el horizonte de tiempo para la estimación de pérdidas? Si no lo especificás, asumiré 6 meses sobre la cartera actual. ¿Querés que use ese supuesto?

*Nota:* Pide aclarar el horizonte en vez de inventar un número. Es lo que tiene que hacer con una pregunta así.

<!-- genie:fin -->
