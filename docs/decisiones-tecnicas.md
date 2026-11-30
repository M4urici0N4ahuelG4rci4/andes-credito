# Decisiones técnicas en profundidad (y qué cambiaría a 10x)

Este documento explica **cada decisión importante** del proyecto con el formato de un *Architecture Decision
Record* (ADR): el contexto, las opciones reales que había, qué se eligió, **qué se pierde** con esa elección
(nada es gratis) y **en qué momento la cambiaría**. Al final, un análisis de qué se rompe si todo crece 10 veces
y cómo lo rediseñaría.

> Regla para leerlo: una decisión técnica sin *trade-off* no es una decisión, es una preferencia. Cada ADR dice
> qué se sacrificó.

## Índice

| # | Decisión | Elegido |
|---|---|---|
| ADR-01 | Simular la empresa en vez de usar un dataset | simulador con economía real + escenario sellado |
| ADR-02 | Plataforma de datos | Azure Databricks |
| ADR-03 | Base del core | Postgres en Neon |
| ADR-04 | CDC del core | `updated_at` + solapamiento + outbox |
| ADR-05 | Zona landing de archivos antes de bronze | JSON en un Volume |
| ADR-06 | Motor de transformación | Lakeflow Declarative Pipelines (no dbt, no notebooks) |
| ADR-07 | Estado actual en silver | AUTO CDC SCD1 + SCD2 solo del estado del préstamo (no MERGE manual) |
| ADR-08 | Idempotencia de pagos | materialized view agrupada por `payment_id` |
| ADR-09 | Snapshot diario | job con `INSERT REPLACE WHERE` + lookback 7 días |
| ADR-10 | Definición de la mora | Metric View en Unity Catalog |
| ADR-11 | Tiempo real | Event Hubs (Kafka) → streaming table, pipeline *triggered* |
| ADR-12 | Orquestación | Lakeflow Jobs (no Airflow, no ADF) |
| ADR-13 | Despliegue | Terraform para Azure + bundles para Databricks |
| ADR-14 | Autenticación de la CI | OIDC (sin secretos) |
| ADR-15 | Compute | serverless en todo |
| ADR-16 | PII | máscaras de columna |
| ADR-17 | IA para negocio | Genie como código + Metric View + benchmark |
| ADR-18 | Calidad | controles propios con 3 niveles + expectations |
| ADR-19 | API de la empresa | Container Apps (no App Service, no AKS) |
| ADR-20 | Reproducibilidad | up/down determinístico + GitOps |

---

## ADR-01 · Simular la empresa en vez de usar un dataset

**Contexto.** Un proyecto de portfolio con datos de Kaggle tiene tres problemas: los datos están limpios (no hay
nada que ingerir de verdad), son estáticos (no hay incremental ni tiempo real) y no hay forma de saber si un
análisis es correcto.

**Opciones.** (a) Dataset público de préstamos (Lending Club); (b) datos sintéticos aleatorios con Faker;
(c) un simulador con modelo de negocio y verdad conocida.

**Decisión.** (c): un simulador cuyo riesgo depende de datos macro **reales** (INDEC/BCRA, con rezago de 2 meses
y suavizado) y de eventos internos (política, banco, tasa…) sorteados en secreto y **sellados con SHA-256**.

**Trade-offs.** Más trabajo (el simulador es casi un proyecto en sí). El modelo de riesgo es una simplificación
(hazard exponencial en el score). Un entrevistador puede decir "son datos inventados": la respuesta es que los
*problemas* son reales y que hay una verdad para validar el análisis.

**Cuándo lo cambiaría.** Con acceso a datos reales anonimizados, el simulador quedaría para **tests de
regresión** y caos (seguiría siendo valioso: permite reproducir incidentes sin tocar producción).

## ADR-02 · Azure Databricks como plataforma

**Opciones.** Snowflake + dbt + Airflow; Microsoft Fabric; Synapse; BigQuery; Databricks.

**Decisión.** Azure Databricks: un solo lugar para ingesta, streaming, transformación declarativa, gobierno
(Unity Catalog), BI (AI/BI) e IA sobre los datos (Genie), con compute serverless.

**Trade-offs.** *Lock-in* en features propietarias (AUTO CDC, Metric Views, Genie). Costo de DBU más alto que un
warehouse puro para SQL simple. El formato (Delta) es abierto y el SQL es mayormente estándar, lo que acota el
lock-in a la capa de orquestación/semántica.

**Cuándo lo cambiaría.** Si el equipo fuera 100 % analistas SQL sin streaming ni Python, Snowflake + dbt sería
más simple de operar. Si la empresa ya fuera 100 % Microsoft 365/Power BI, evaluaría Fabric.

## ADR-03 · Postgres en Neon para el core

**Decisión.** Neon serverless: se crea y se borra por API en segundos, escala a cero (gratis en reposo), es
Postgres real (tipos `NUMERIC`, triggers, `ON CONFLICT`).

**Trade-offs.** Sin acceso al WAL (no se puede hacer CDC por log en el plan gratis); latencia de arranque en frío;
región en AWS (`us-east-1`) porque Neon dejó de ofrecer Azure: hay tráfico entre nubes (despreciable acá).

**Cuándo lo cambiaría.** En producción, Azure Database for PostgreSQL Flexible Server con replicación lógica
habilitada, para hacer CDC por log (ver ADR-04).

## ADR-04 · CDC del core: `updated_at` + solapamiento + outbox

**Opciones.** (a) Full dump diario; (b) incremental por `updated_at`; (c) CDC por log (Debezium / Lakeflow Connect
para Postgres); (d) triggers que escriben todo en una tabla de cambios.

**Decisión.** (b) con **10 minutos de solapamiento** + (d) **solo para los `DELETE`** (outbox `core.deleted_records`).

**Por qué el solapamiento.** Una transacción que empieza a las 10:00 y commitea a las 10:06 escribe filas con
`updated_at = 10:00`. Si el extractor leyó a las 10:05 con watermark 10:00, la fila no existía todavía; en la
corrida siguiente el watermark ya es 10:05 y la fila con 10:00 **se pierde para siempre**. Restar 10 minutos al
watermark la vuelve a traer; el duplicado se elimina en silver con AUTO CDC.

**Trade-offs.** Re-lee 10 minutos de datos cada corrida (barato). Depende de que la aplicación **siempre**
actualice `updated_at` (si alguien hace un `UPDATE` manual sin tocarlo, el cambio no viaja): la conciliación
de conteos y sumas contra la fuente es la red de seguridad. No captura estados intermedios (si una fila cambia dos
veces entre corridas, solo se ve la última): aceptable para SCD1.

**Cuándo lo cambiaría.** Con más de ~1.000 cambios/segundo, transacciones largas frecuentes o necesidad de
historia completa (SCD2 / auditoría): CDC por log (replicación lógica → Lakeflow Connect o Debezium → Event Hubs).

## ADR-05 · Landing de archivos JSON antes de bronze

**Decisión.** Los extractores escriben JSON en un Volume; bronze lee esos archivos con Auto Loader.

**Por qué.** Desacopla: si cambia una regla de bronze, se reprocesa desde los archivos **sin volver a consultar
la fuente** (el buró cobra por consulta; el core no debería recibir dumps a cada rato). Los archivos son además
auditoría ("¿qué nos mandó exactamente la API el martes?"). Montos como **string** en el JSON para que ningún
lector los convierta a `float`.

**Trade-offs.** Una copia más de los datos (barata en ADLS); un salto más de latencia (minutos, aceptable para la
corrida horaria; los pagos en vivo no pasan por acá, van por Kafka).

**Cuándo lo cambiaría.** Si la latencia objetivo fuera de segundos para todo, escribiría directo a una cola
(Event Hubs) también desde el core.

## ADR-06 · Lakeflow Declarative Pipelines (y no dbt ni notebooks)

**Opciones.** (a) Notebooks/PySpark orquestados por jobs; (b) dbt (dbt-databricks); (c) Lakeflow Declarative
Pipelines.

**Decisión.** (c).

**Por qué.** El motor resuelve el grafo de dependencias, los checkpoints de streaming, la incrementalidad de las
materialized views y los reintentos; las **expectations** de calidad quedan registradas en el *event log*
(el job de calidad las lee). AUTO CDC reemplaza un `MERGE` artesanal propenso a errores (orden, duplicados,
borrados). Streaming y batch en el mismo pipeline.

**Trade-offs.** Menos portable que dbt (es de Databricks). Menos ecosistema de paquetes/tests que dbt
(`dbt_utils`, `dbt-expectations`). Debuggear un pipeline declarativo es distinto a debuggear código imperativo.

**Cuándo usaría dbt.** Para la **capa gold de negocio** si el equipo de analytics crece: dbt da documentación,
tests declarativos y un flujo de PR que los analistas conocen. Una arquitectura razonable: Lakeflow para
bronze/silver (ingesta, streaming, CDC) y dbt para gold/semántica (ver el plan del próximo proyecto).

## ADR-07 · AUTO CDC: SCD1 para el estado, SCD2 solo para el estado del préstamo

**Decisión.** Silver guarda el **estado actual** (SCD1) de clientes, solicitudes, préstamos y cuotas, y además
`silver.loans_history` en **SCD2 con `TRACK HISTORY ON status`**: solo se versiona cuando cambia el estado del
préstamo (ACTIVO → CANCELADO / ANULADO).

**Por qué.** Las preguntas de negocio son sobre el estado vigente o sobre la **foto diaria** (que ya guarda el
snapshot). Versionar todas las columnas de todas las tablas multiplicaría el almacenamiento para historia que el
snapshot resuelve mejor. El estado del préstamo sí necesita auditoría ("¿cuándo se canceló?"), y `TRACK HISTORY ON`
evita versiones nuevas por cambios irrelevantes (un `updated_at` que se movió sin cambiar nada).

**Trade-offs.** No se puede responder "¿qué tasa tenía este préstamo antes de la refinanciación?" desde silver.

**Cuándo lo cambiaría.** Si aparecen refinanciaciones o cambios de condiciones que importan para el análisis:
agregar esas columnas al `TRACK HISTORY ON` (cambio de una línea con AUTO CDC).

## ADR-08 · Pagos idempotentes con una materialized view por `payment_id`

**Contexto.** El procesador entrega **al menos una vez** (reenvía) y los reversos llegan días después.

**Decisión.** Bronze guarda todos los eventos (incluidos los duplicados, para medirlos). Silver es una MV que
agrupa por `payment_id` y calcula el estado final (REVERTIDO > APROBADO > RECHAZADO).

**Trade-offs.** La MV se recalcula sobre todos los eventos (con incrementalización cuando el motor puede). Con
1 millón de eventos es trivial; con 1.000 millones no (ver 10x).

**Cuándo lo cambiaría.** A gran volumen: streaming table con AUTO CDC por `payment_id` y `SEQUENCE BY event_ts`
con lógica de precedencia, o una MV particionada por mes con ventana de reversos (los reversos > 90 días se tratan
como ajuste manual).

## ADR-09 · Snapshot diario con `INSERT REPLACE WHERE` + lookback

**Decisión.** Job que recalcula los últimos 7 días (`REPLACE WHERE snapshot_date BETWEEN ...`), backfill por mes.

**Por qué.** Idempotente (correr dos veces = una), corrige reversos tardíos dentro de la ventana, foto estable
fuera de ella (lo que se reportó al directorio el mes pasado no cambia solo).

**Trade-offs.** Un reverso de hace 20 días **no** corrige el snapshot automáticamente: requiere el job de
reproceso (runbook). Es una decisión de negocio explícita (cierre contable), no un descuido.

## ADR-10 · La mora en una Metric View

**Decisión.** `gold.mv_cartera` con dimensiones, medidas, comentarios y sinónimos. `Mora = MEASURE(Saldo en mora)
/ MEASURE(Saldo de capital)`.

**Por qué.** Un ratio se agrega **después** de sumar numerador y denominador; promediar ratios o sumar stocks
entre fechas da números incorrectos. La Metric View encapsula eso y la consumen igual el dashboard, las alertas y
Genie. Tiene dueño (Riesgo) en un contrato ([`metricas.yml`](contratos-de-datos/metricas.yml)).

**Trade-offs.** Feature reciente (sintaxis YAML en evolución); herramientas externas a Databricks no la
entienden todavía (habría que exponerla como vista común o vía la capa semántica de la herramienta).

**Alternativa.** dbt Semantic Layer / MetricFlow si el consumo fuera mayormente fuera de Databricks.

## ADR-11 · Tiempo real con Event Hubs (Kafka) y pipeline *triggered*

**Decisión.** Webhooks → API (valida HMAC, responde 202) → Event Hubs → `append_flow` Kafka en bronze. El
pipeline corre **triggered** cada hora (no continuo).

**Por qué.** Event Hubs desacopla: el webhook nunca espera al lakehouse y los eventos esperan (retención) si algo
está caído. Triggered porque el negocio decide con la foto horaria/diaria: un pipeline continuo costaría ~24x en
compute para una latencia que nadie usa.

**Trade-offs.** La latencia efectiva es de hasta una hora. Event Hubs Standard es lo más caro de lo fijo
(~USD 0,75/día).

**Cuándo lo cambiaría.** Si Cobranzas necesitara saber en minutos que un cliente pagó (para no llamarlo):
pipeline continuo solo para `payment_events → silver.payments` o **Real-Time Mode** de Structured Streaming.

## ADR-12 · Orquestación con Lakeflow Jobs (no Airflow, no ADF)

**Decisión.** Tres jobs en el bundle con dependencias, reintentos por tarea, schedule, mails y tarea de pipeline.

**Por qué.** Todo el trabajo corre en Databricks: un orquestador externo agregaría un servicio que operar, pagar
y asegurar, sin beneficio. Los reintentos son **por tarea** (el buró tiene 0, el core 2).

**Trade-offs.** Si mañana hay que orquestar cosas fuera de Databricks (un ERP, un SFTP, un modelo en otro lado),
Lakeflow Jobs es más limitado que Airflow.

**Cuándo usaría Airflow.** Con muchas dependencias **entre sistemas** (no solo Databricks), sensores sobre
sistemas externos, o un equipo de plataforma que ya opera Airflow (Astronomer / Azure Managed Airflow).

## ADR-13 · Terraform para Azure + bundles para Databricks

**Decisión.** Terraform crea la infraestructura (workspace, storage, Event Hubs, Key Vault, API); los bundles
despliegan lo que vive **dentro** de Databricks.

**Por qué esa frontera.** El ciclo de vida es distinto: la infra cambia poco y la crea un perfil de plataforma;
los pipelines cambian todos los días y los despliega el equipo de datos. Los bundles entienden pipelines,
dashboards y wheels mejor que el provider de Terraform de Databricks.

**Trade-offs.** Dos herramientas y una "costura": el setup de Unity Catalog (storage credential, external
location, catálogo) quedó en un script de Python con el SDK porque cruza las dos (depende de la infra y de la
cuenta de Databricks).

**Cuándo lo cambiaría.** Con varios workspaces y metastores: Unity Catalog (credenciales, external locations,
catálogos, grupos) pasaría al provider `databricks` de Terraform a nivel cuenta.

## ADR-14 · CI sin secretos (OIDC)

**Decisión.** Credencial federada: GitHub pide un token de corta vida por corrida; Azure solo lo acepta si viene
del repo y del environment `azure`.

**Por qué.** No hay secreto de Azure en GitHub que se pueda filtrar o que haya que rotar.

**Trade-offs.** Configuración inicial más difícil (el formato del *subject* cambió y dio `AADSTS700213`).

## ADR-15 · Serverless en todo

**Decisión.** Jobs, pipeline y SQL warehouse serverless.

**Por qué.** Arranque en segundos, sin tuning de clusters, se paga por uso (nada prendido entre corridas).

**Trade-offs.** Menos control (no se elige tipo de máquina, ni librerías nativas raras); costo por DBU mayor que
un cluster bien dimensionado y muy usado.

**Cuándo lo cambiaría.** Cargas constantes 24/7 de alto volumen: un cluster clásico dimensionado puede ser más
barato. Se mide con `system.billing` antes de decidir.

## ADR-16 · PII con máscaras de columna

**Decisión.** `MASK ops.mask_pii` en las columnas de PII de silver; gold no tiene PII (salvo lo que Cobranzas
necesita para llamar, también enmascarado según grupo).

**Trade-offs.** La lógica de quién ve qué vive en una función SQL (hay que testearla). Identidades técnicas que
necesitan el dato real deben estar en el grupo explícitamente (pasó con el job del buró).

**Alternativa a escala.** ABAC con *tags* de Unity Catalog (políticas por etiqueta `pii=true`) en vez de máscara
columna por columna.

## ADR-17 · Genie como código + Metric View + benchmark

**Decisión.** Tres agentes en YAML, por público, que leen la mora de la Metric View, con instrucciones explícitas
para ambigüedad y causalidad, y evaluación automática en cada deploy.

**Por qué.** Un LLM sobre tablas crudas inventa definiciones (pasó: contaba préstamos). La Metric View + las
instrucciones + el benchmark convierten "un chat" en un producto medible.

**Trade-offs.** El benchmark compara el **primer número** de la respuesta con tolerancia: no evalúa la calidad del
razonamiento. Genie sigue siendo probabilístico: la misma pregunta puede variar.

**Cuándo lo mejoraría.** Evaluación con MLflow (jueces LLM para el razonamiento, no solo el número), monitoreo de
preguntas reales de usuarios y *feedback loop* (las preguntas mal respondidas pasan al benchmark).

## ADR-18 · Calidad: controles propios + expectations, 3 niveles

**Decisión.** Expectations en el pipeline (fila a fila) + un job de controles de negocio (conciliación,
frescura, costo, credibilidad) con OK/WARN/FAIL; FAIL hace fallar el job.

**Trade-offs.** Código propio que mantener. No hay *anomaly detection* (umbrales fijos).

**Cuándo lo cambiaría.** Lakehouse Monitoring (perfiles y drift automáticos) o DQX para reglas declarativas;
umbrales dinámicos por estacionalidad.

## ADR-19 · API en Container Apps

**Decisión.** Container Apps con 1 réplica mínima, imagen en ACR, identidad administrada.

**Por qué.** App Service tenía **cuota 0** en la suscripción nueva (incluso F1). Container Apps cobra por uso, trae
HTTPS y escala.

**Trade-offs.** `min_replicas = 1` cuesta aunque no haya tráfico (los webhooks no pueden esperar un arranque en frío).

## ADR-20 · Up/down determinístico + GitOps

**Decisión.** Un workflow levanta y borra todo; los datos de cada `up` son iguales (semilla + `SIM_NOW` fijos);
`infra/estado.yml` declara el estado deseado.

**Por qué.** Costo cero cuando no se usa, demostración reproducible, y el historial de git es el historial de
operaciones.

**Trade-offs.** Un `up` tarda ~45 min (el workspace de Databricks es lo lento). La cuenta de Databricks no se
puede crear por código (requiere un Administrador Global la primera vez).

---

# ¿Qué pasa a 10x?

"10x" no es solo más datos. Hay cuatro ejes, y cada uno rompe cosas distintas:

| Eje | Hoy | 10x |
|---|---|---|
| **Volumen** | 45.700 préstamos, 507.000 cuotas, 1 M eventos de pago | 457.000 préstamos, 5 M cuotas, 10 M eventos (y 100 M en 2 años) |
| **Velocidad** | ~decenas de eventos/min, corrida horaria | ~cientos de eventos/s en picos (día de cobro), Cobranzas quiere minutos |
| **Organización** | 1 equipo de datos, 3 públicos | 4-5 equipos de datos, 10+ dominios, 200 usuarios de Genie |
| **Fuentes** | 4 sistemas | 15+ (bancos, partners, WhatsApp, scoring propio, ERP) |

## Qué se rompe primero y cómo lo arreglaría

### 1. La extracción del core (volumen + velocidad)

- **Se rompe:** el incremental por `updated_at` con 10 min de solapamiento empieza a re-leer mucho, y una
  transacción de 15 minutos (cierre de mes) se escapa del solapamiento. Postgres sufre con el `SELECT` incremental
  en horario pico.
- **Cambio:** **CDC por log** (replicación lógica de Postgres → Lakeflow Connect o Debezium → Event Hubs/Kafka).
  Cero carga de consultas en el core, captura de todos los cambios (incluidos `DELETE` sin outbox) y latencia de
  segundos. Leer desde una **réplica de lectura** mientras tanto.

### 2. Silver de pagos (volumen)

- **Se rompe:** la MV que agrupa *todos* los eventos por `payment_id` crece con la historia (100 M eventos).
- **Cambio:** streaming table con AUTO CDC por `payment_id` (estado incremental), **ventana de reversos** de 90
  días (después de eso, ajuste contable manual con su propio flujo), y clustering por `loan_id`.

### 3. El snapshot (volumen)

- **Se rompe:** 457.000 préstamos × 365 días = 167 M filas por año; recalcular 7 días cada hora es caro.
- **Cambio:** snapshot **incremental por préstamo afectado** (solo recalcular los préstamos con eventos nuevos en
  la ventana, no toda la cartera); corrida horaria sin snapshot y snapshot diario al cierre; agregados
  pre-calculados para el dashboard (la Metric View con *materialización*).

### 4. Latencia de Cobranzas (velocidad)

- **Se rompe:** "llamé a un cliente que pagó hace 40 minutos".
- **Cambio:** flujo continuo solo para `pagos → estado del préstamo → lista de cobranza` (Real-Time Mode o
  pipeline continuo acotado), servido desde **Lakebase** (Postgres administrado de Databricks) o una tabla
  sincronizada para que la app del call center consulte en milisegundos. El resto sigue horario.

### 5. Event Hubs (velocidad)

- **Se rompe:** 2 particiones y 1 TU limitan a ~1 MB/s de entrada.
- **Cambio:** más particiones (definidas por `loan_id` para mantener orden por préstamo), *auto-inflate* de TUs,
  y consumo con `maxOffsetsPerTrigger` controlado.

### 6. El buró (costo)

- **Se rompe:** 10x consultas = 10x costo.
- **Cambio:** caché con vencimiento (un informe de hace 30 días sirve para seguimiento), consultar solo en
  originación y en eventos de riesgo (no por barrido), y un modelo propio de score que reduzca consultas.

### 7. Organización: un pipeline para todos no escala

- **Se rompe:** 5 equipos tocando el mismo pipeline y el mismo bundle; un cambio de Cobranzas rompe Riesgo.
- **Cambio:** **data mesh liviano**: un catálogo por dominio (`riesgo`, `cobranzas`, `pagos`), cada equipo con su
  bundle y su CI; **contratos de datos ejecutables** entre dominios (los `.yml` de `docs/contratos-de-datos`
  validados en la CI, que rompen el build si un productor cambia un tipo); dbt para la capa gold de cada dominio.

### 8. Gobierno a escala

- **Cambio:** ABAC con tags (`pii`, `confidencial`) en vez de máscaras columna por columna; grupos sincronizados
  desde Entra ID con SCIM; *data owners* por tabla con SLA publicado; auditoría con `system.access`.

### 9. Genie con 200 usuarios

- **Se rompe:** preguntas que nadie previó, respuestas inconsistentes, costo del warehouse.
- **Cambio:** benchmark que crece con las preguntas reales (las mal respondidas se agregan), evaluación con jueces
  LLM en MLflow, monitoreo de uso y feedback, warehouse dedicado con límites, y agentes por dominio con
  **Knowledge Assistant** (documentos: políticas de crédito, manuales) + **Supervisor Agent** que enruta entre el
  agente de datos y el de documentos.

### 10. Observabilidad y costo

- **Cambio:** tablas de sistema (`system.billing`, `system.lakeflow`) para costo por job/pipeline/equipo con
  *tags* de costo; SLOs de frescura por tabla con alertas; Lakehouse Monitoring para drift; *on-call* con runbooks
  (ya existen) y postmortems obligatorios.

## Lo que **no** cambiaría a 10x

- La arquitectura medallón y la frontera bronze crudo / silver idempotente / gold de negocio.
- Montos en `DECIMAL`, idempotencia en todos lados, conciliación contra la fuente.
- La Metric View como única definición de la mora.
- Todo como código (Terraform + bundles + Genie como código) y CI sin secretos.

Eso es lo que separa un proyecto que escala de uno que hay que rehacer.
