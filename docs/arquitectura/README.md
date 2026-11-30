# Arquitectura y diseño

Quince diagramas Excalidraw **editables** (abrí cualquier `.excalidraw` en [excalidraw.com](https://excalidraw.com)
o con la extensión de VS Code). Los íconos están dibujados con primitivas de Excalidraw, así que todo se puede
mover y editar.

Se generan con código: `python scripts/diagrams/build.py && node scripts/render/render_excalidraw.js`
(`scripts/diagrams/kit.py` tiene la biblioteca de íconos y componentes).

| | Diagrama | De qué trata |
|---|---|---|
| 01 | [General](img/01-general.png) | La empresa, sus sistemas, Databricks y quién consume los datos |
| 02 | [Ingesta](img/02-ingesta.png) | Las 4 fuentes, sus problemas reales y los controles que evitan perder o duplicar |
| 03 | [Medallion](img/03-medallion.png) | Todas las tablas bronze → silver → gold → vistas, con la técnica de cada una |
| 04 | [Snapshot y métricas](img/04-snapshot-y-metricas.png) | Por qué el snapshot se reconstruye desde eventos, definición de mora, roll rates, cosechas |
| 05 | [Genie e IA](img/05-genie-e-ia.png) | Usuarios → agentes → fuentes gobernadas, evaluación continua, incidente #6 |
| 06 | [CI/CD y entornos](img/06-cicd-y-entornos.png) | Del Codespace a prod, qué corre la CI, dev vs. prod |
| 07 | [Gobierno y seguridad](img/07-gobierno-y-seguridad.png) | Permisos por grupo, máscaras de PII, secretos de Key Vault |
| 08 | [Incidentes](img/08-incidentes.png) | El ciclo de 8 pasos y los 6 incidentes provocados |
| 09 | [Modelo de datos](img/09-modelo-de-datos.png) | Entidades del core, eventos, snapshot y Metric View |
| 10 | [Orquestación](img/10-orquestacion.png) | Los 3 jobs y sus dependencias |
| 11 | [Casos, escenario ciego y datos reales](img/11-casos-y-escenario-ciego.png) | Cómo se garantiza que el análisis no esté "arreglado" y el método de cada caso |
| 12 | [Plataforma en Azure](img/12-plataforma-azure.png) | Dónde corre cada cosa: GitHub, Entra ID, el resource group, Unity Catalog y Neon, con las conexiones |
| 13 | [Medallón explicado](img/13-medallon-explicado.png) | Qué es cada capa, su regla y por qué, con un pago real recorriéndolas |
| 14 | [Reproducible: up / down](img/14-reproducible-up-down.png) | Los 10 pasos que levantan todo y los 4 que lo borran, con un botón |
| 15 | [Por qué cada tecnología](img/15-por-que-cada-tecnologia.png) | Para qué, por qué esa, qué alternativa se descartó y qué cambiaría con 10× datos |

## 01 · General
![](img/01-general.png)
## 02 · Ingesta
![](img/02-ingesta.png)
## 03 · Medallion
![](img/03-medallion.png)
## 04 · Snapshot y métricas
![](img/04-snapshot-y-metricas.png)
## 05 · Genie e IA
![](img/05-genie-e-ia.png)
## 06 · CI/CD y entornos
![](img/06-cicd-y-entornos.png)
## 07 · Gobierno y seguridad
![](img/07-gobierno-y-seguridad.png)
## 08 · Incidentes
![](img/08-incidentes.png)
## 09 · Modelo de datos
![](img/09-modelo-de-datos.png)
## 10 · Orquestación
![](img/10-orquestacion.png)
## 11 · Casos, escenario ciego y datos reales
![](img/11-casos-y-escenario-ciego.png)
## 12 · Plataforma en Azure
![](img/12-plataforma-azure.png)
## 13 · Medallón explicado
![](img/13-medallon-explicado.png)
## 14 · Reproducible: up / down
![](img/14-reproducible-up-down.png)
## 15 · Por qué cada tecnología
![](img/15-por-que-cada-tecnologia.png)
