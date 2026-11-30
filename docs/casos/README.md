# Casos de negocio: problemas ambiguos resueltos como en una empresa

Ocho preguntas reales, del tipo que llega a un equipo de datos: vagas, con números que no coinciden y con causas
mezcladas. Cada caso sigue el mismo método:

```
pregunta como llega  →  por qué es ambigua  →  preguntas para aclarar  →  definición acordada
   →  datos y SQL (vistas gold.caso_*)  →  resultado  →  qué decide la empresa  →  qué contesta Genie  →  limitaciones
```

## ¿Por qué estos resultados no están "arreglados"?

Una crítica válida a un proyecto con datos simulados es: "si vos inventaste los datos, ya sabías la respuesta".
Para evitarlo:

1. **Escenario ciego.** El simulador sorteó en secreto qué le pasó a la empresa (de un catálogo de 6 causas posibles,
   con fechas y fuerzas al azar) y publicó solo el hash: [`escenario_sellado.json`](escenario_sellado.json). El
   análisis se hizo sin abrirlo; las conclusiones se commitearon antes de revelar (ver el historial de git de
   [09-analisis-ciego-y-revelacion.md](09-analisis-ciego-y-revelacion.md)).
2. **Datos reales.** El riesgo de cada cliente también se mueve con la economía real de Argentina: actividad de su rubro
   (EMAE, INDEC), salario real (salarios / IPC, INDEC) y el costo de fondeo usa la tasa BADLAR (BCRA). Nadie los
   controla.
3. **Verdad de laboratorio.** Al final se re-simuló la empresa sacando cada causa, para medir cuánto aportó cada una
   y calificar el análisis, incluidos sus errores.

## Los casos

| # | Pregunta | Ambigüedad principal | Respuesta corta |
|---|---|---|---|
| 1 | [¿Por qué subió la mora?](01-por-que-subio-la-mora.md) | causas mezcladas en el tiempo; "subió" vs. "está alta" | política más laxa desde abril y recorte de cobranzas desde febrero (encontradas a ciegas); la tasa no subió (era mezcla) |
| 2 | [¿Cuál es la mora?](02-cual-es-la-mora.md) | cinco definiciones, cinco números (6,1 % a 13,2 %) | oficial = saldo +30 días / saldo = 9,2 %, en una Metric View con dueño |
| 3 | [¿Conviene prestarle a scores bajos?](03-conviene-aprobar-scores-bajos.md) | "conviene" = volumen, mora o ganancia | debajo de 540 se pierde plata (con fondeo a BADLAR real); 540-599 gana → score mínimo 540 |
| 4 | [¿Es el banco o los clientes?](04-banco-o-clientes.md) | rechazo por error vs. sin fondos; cantidades vs. tasas | no es el banco (0 errores de archivo); son clientes sin saldo y casi no se recuperan solos |
| 5 | [¿Las promesas sirven?](05-sirven-las-promesas.md) | correlación vs. causa; mezcla de atrasos | predicen el pago hasta 60 días, pero no prueban que más gestores cobren más → experimento |
| 6 | [¿Cuánto vamos a perder?](06-cuanto-vamos-a-perder.md) | horizonte, cartera y qué es "perder" | ≈ $1.444 M (13,8 % del saldo) a 6 meses con matrices de transición |
| 7 | [¿La lista de cobranza sirve?](07-la-lista-de-cobranza-sirve.md) | ordenar por $ vs. por probabilidad; evaluar con datos de hoy | el top 20 % trae 37,6 % del cobro (casi el doble que al azar); la probabilidad ordena mal en el medio |
| 8 | [¿Es la economía?](08-es-la-economia.md) | dos tendencias siempre correlacionan | entre rubros no hay relación: la causa principal es interna; la economía suma ~0,4 puntos |
| 9 | [Análisis ciego y revelación](09-analisis-ciego-y-revelacion.md) | — | 2 de 2 causas, fechas y parámetros exactos; 4 de 4 descartes; pesos parcialmente bien (faltó modelar la maduración) |

**Verificar el sello vos mismo:** el escenario ya revelado está en [`escenario_revelado.json`](escenario_revelado.json).

```bash
mkdir -p data && cp docs/casos/escenario_revelado.json data/escenario_secreto.json
python -m generators.escenario revelar     # recalcula el SHA-256 y lo compara con escenario_sellado.json
```

## Cómo reproducirlo

```bash
python -m generators.seed --reset --escenario ciego       # sortea y sella un escenario nuevo
python src/jobs/extract_core.py --landing-root data/landing
python src/jobs/extract_collections.py --landing-root data/landing
python scripts/casos/analizar.py                          # SQL de los casos con Spark local → resultados.json + img/
# … analizar, escribir conclusiones, commitear …
python -m generators.escenario revelar                    # recién ahora
python scripts/casos/contrafactual.py                     # verdad de laboratorio
```

En Databricks, las vistas `gold.caso_*` las crea el job `andes_credito_bootstrap` (`src/sql/gold/casos.sql`) y los
Genie Agents las tienen como fuentes.
