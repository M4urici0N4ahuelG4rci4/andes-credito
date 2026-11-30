# AndesCrédito · Plataforma de datos de una fintech

**Azure · Databricks** (Unity Catalog, Lakeflow Declarative Pipelines, Metric Views, Genie, AI Functions) **·
Terraform · Event Hubs (Kafka) · Container Apps · PostgreSQL · FastAPI · GitHub Actions**

Plataforma de datos completa para una fintech de microcréditos, construida de punta a punta y **desplegada de
verdad en Azure**. Todas las capturas de este repositorio las generó la propia plataforma; después se borró todo
con un comando (un ciclo completo cuesta menos de USD 5).

![Dashboard en Azure Databricks](docs/capturas/azure/34-ui-dashboard.png)

---

## El problema

AndesCrédito presta entre $100.000 y $1.500.000 a monotributistas, emprendedores y pymes. **La mora subió de 5,8 %
a 9,2 % en cuatro meses** y nadie coincide ni en el número: Riesgo mide saldo con más de 30 días de atraso,
Cobranzas cuenta desde el día 1 y el dashboard viejo contaba préstamos. Los datos viven en cuatro sistemas con
problemas reales:

| Fuente | Acceso | Problema que resuelve la plataforma |
|---|---|---|
| Core de préstamos | PostgreSQL | anula préstamos con `DELETE` físico → outbox + `APPLY AS DELETE` |
| Procesador de pagos | webhooks firmados → Event Hubs | reenvía eventos y los reversos llegan tarde → idempotencia por `payment_id` |
| Sistema de cobranzas | API OAuth2 con cursor | cambia la paginación y limita requests → validación de completitud y backoff |
| Buró de crédito | API paga por consulta | timeouts que se cobran → presupuesto diario y cero reintentos |

Además, el riesgo de los clientes se mueve con **datos reales de la economía argentina** (INDEC y BCRA).

## Qué construí

| Capa | Qué hay |
|---|---|
| **Ingesta** | extractores en Python (empaquetados como wheel): incremental con solapamiento, outbox de borrados, OAuth2, backoff con jitter; pagos en tiempo real por Kafka |
| **Lakehouse medallón** | bronze con esquema explícito y `_rescued_data`; silver con AUTO CDC, pagos idempotentes, `ai_extract` y máscaras de PII; gold para negocio |
| **Métricas** | snapshot diario idempotente (`INSERT REPLACE WHERE`, corrige reversos tardíos) y **una Metric View con la mora oficial** |
| **Consumo** | dashboard AI/BI, alertas y **3 asistentes de Genie definidos como código**, con evaluación automática de sus respuestas |
| **Calidad** | conciliación al centavo contra la fuente, unicidad, frescura, esquema y costo en cada corrida (OK / WARN / FAIL) |
| **Plataforma** | Terraform (Azure), Databricks Asset Bundles, CI/CD con GitHub Actions y **OIDC sin contraseñas**; toda la plataforma se levanta y se borra con un botón |

![Arquitectura](docs/arquitectura/img/12-plataforma-azure.png)

## Funcionando (capturas reales)

| Jobs y pipelines | Pipeline medallón (27 tablas, expectations) |
|---|---|
| ![](docs/capturas/azure/30-ui-jobs.png) | ![](docs/capturas/azure/33-ui-pipeline.png) |
| **Genie responde con la definición oficial** | **Genie detecta un problema de calidad real** |
| ![](docs/capturas/azure/40-ui-genie.png) | ![](docs/capturas/azure/43-ui-genie.png) |
| **Unity Catalog** | **Linaje** |
| ![](docs/capturas/azure/35-ui-catalogo.png) | ![](docs/capturas/azure/36-ui-linaje.png) |
| **Azure Databricks en el portal** | **Terraform: 25 recursos creados** |
| ![](docs/capturas/azure/51-portal-databricks.png) | ![](docs/capturas/azure/37-terraform-apply.png) |

Todas las capturas: [`docs/capturas/azure/`](docs/capturas/azure/).

## El análisis: ¿por qué subió la mora?

El simulador eligió en secreto qué le pasó a la empresa (entre 6 causas posibles) y publicó solo un hash SHA-256
de la respuesta. El análisis se hizo **a ciegas** y después se abrió el sobre: encontró las 2 causas reales con sus
fechas (política de crédito más laxa y recorte del call center), descartó las otras 4 y detectó un efecto mezcla
en las tasas. No separó la maduración natural de la cartera, que resultó ser la parte más grande de la suba.
Detalle en [`docs/casos/`](docs/casos/).

| Pregunta de negocio | Respuesta |
|---|---|
| ¿Cuál es la mora? | 5 definiciones dan de 6,1 % a 13,2 %; la oficial es 9,2 % |
| ¿Conviene prestarle a scores bajos? | debajo de 540 se pierde plata con el costo de fondeo real (BADLAR) |
| ¿Cuánto vamos a perder? | ≈ 13,8 % del saldo a 6 meses (matrices de transición) |
| ¿Es la economía? | entre rubros no hay relación con la actividad real; aporta ~0,4 puntos |

## Decisiones técnicas

Las 20 decisiones principales, con alternativas, trade-offs y qué cambiaría si el volumen fuera 10 veces mayor:
**[docs/decisiones-tecnicas.md](docs/decisiones-tecnicas.md)**. Algunas:

- **Lakeflow Declarative Pipelines y no dbt** para bronze/silver: streaming, CDC y Kafka nativos; dbt tendría
  sentido para la capa gold si la mantienen analistas.
- **Extracción por `updated_at` con 10 minutos de solapamiento** + outbox: prefiero duplicar y deduplicar en silver
  antes que perder filas; a 10x pasaría a CDC por log.
- **La mora en una Metric View**: un ratio se agrega después de sumar numerador y denominador; así el dashboard y
  la IA usan la misma definición.
- **Event Hubs Standard**: el plan más barato que habla Kafka (Basic no lo soporta; lo descubrí desplegando).

## Operación

Seis incidentes provocados a propósito, cada uno con test, reproceso y [postmortem](docs/postmortems/)
(webhooks reenviados, reverso tardío, montos en `double`, costo del buró x3, hard delete, Genie con la mora mal), y
[runbooks](docs/runbooks/) para cada falla. Cada fuente tiene su [contrato de datos](docs/contratos-de-datos/).

## Correrlo

**En local** (sin nube):

```bash
make install
docker compose up -d postgres
cp .env.example .env && set -a && . ./.env && set +a
make seed      # 16 meses de historia de la empresa
make api &     # API en http://localhost:8000/docs
make test      # tests unitarios, SQL con Spark local e integración con Postgres
```

**En Azure + Databricks**: [docs/plataforma.md](docs/plataforma.md) (configuración de una sola vez y después
`up` / `down` desde GitHub Actions).

## Estructura

```
generators/         simulador de la empresa (historia, tiempo real, escenario sellado, incidentes)
source_apis/        API de la empresa (FastAPI): cobranzas, buró, webhooks de pagos
infra/terraform/    infraestructura de Azure
src/andes_credito/  librería de ingesta (wheel)
src/pipelines/      pipeline medallón (bronze / silver / gold)
src/sql/            snapshot, vistas, Metric View, permisos
src/genie/          asistentes de Genie como código
resources/          Databricks Asset Bundle: jobs, pipeline, dashboard, alertas
tests/              unitarios, SQL con Spark local, integración con Postgres
.github/workflows/  CI, deploy y plataforma up/down
```

---

**Mauricio Nahuel García** · Data Engineer Jr
