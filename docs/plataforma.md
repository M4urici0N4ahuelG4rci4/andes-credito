# Plataforma: levantar y borrar todo con un botón

Toda la nube de AndesCrédito (Neon + Azure + Databricks) se crea y se destruye desde GitHub Actions con
[`.github/workflows/plataforma.yml`](../.github/workflows/plataforma.yml). Diagrama:
[14 · up / down](arquitectura/img/14-reproducible-up-down.png) y [12 · plataforma en Azure](arquitectura/img/12-plataforma-azure.png).

| Acción | Qué hace | Tiempo |
|---|---|---|
| `up` | Neon → core con 16 meses de historia → Azure (Event Hubs, Container Apps, Key Vault, storage, Databricks) → API → catálogo y secretos → bundle → carga completa → empresa en vivo → corrida horaria → Genie (deploy, evaluación, preguntas ambiguas) → capturas commiteadas al repo | 60-90 min |
| `capturas` | Vuelve a sacar las capturas (con la plataforma levantada) | 10 min |
| `down` | Borra catálogo y credenciales de Unity Catalog, el usuario de capturas, el resource group entero y el proyecto de Neon | 15 min |

**Los datos son siempre los mismos**: el core se genera con el escenario ya revelado
(`--escenario revelado`, sello verificado) y la misma fecha de corte. El generador es determinístico: dos `up`
dan exactamente los mismos números (verificado: 45.432 préstamos y 504.291 cuotas las dos veces).

> Nota honesta: los números de los casos salieron de la corrida original, hecha antes de un último ajuste del
> generador; aquella tenía 45.546 préstamos (0,25 % más). Las conclusiones no cambian; las cifras exactas de cada
> `up` quedan en las capturas de `docs/capturas/azure/`.

## Configuración (una sola vez, ~10 minutos)

### 1. Azure: identidad para GitHub (sin contraseñas)

1. Entrá a [portal.azure.com](https://portal.azure.com) con una suscripción activa (pay-as-you-go o la de prueba).
2. Abrí **Cloud Shell** (ícono `>_` arriba) → **Bash**.
3. Corré:
   ```bash
   curl -sL https://raw.githubusercontent.com/TU_USUARIO/TU_REPO/main/infra/azure/bootstrap_github_oidc.sh \
     | bash -s -- TU_USUARIO/TU_REPO
   ```
4. Al final imprime 4 valores: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_DOMAIN`.
   **No son secretos**: sin el token que GitHub emite solo para este repo, no sirven para nada.

> **Si el login a Azure falla con `AADSTS700213`**: GitHub usa un formato nuevo de identidad que incluye números
> de dueño y de repo (`repo:OWNER@123/REPO@456:environment:azure`). El error muestra el valor exacto: volvé a
> correr el script pasándolo como segundo argumento, o agregá esa credencial federada en Entra ID → App
> registrations → gh-andes-credito → Certificates & secrets → Federated credentials. **Si copiás el proyecto a
> otro repositorio**, corré el script de nuevo con el nombre del repo nuevo.

Qué crea: una *app registration* con credencial federada para el environment `azure` de este repo, los roles
*Contributor* y *Role Based Access Control Administrator* en la suscripción, y el permiso de Graph para crear y
borrar el usuario temporal de las capturas. Para deshacerlo: el mismo script con `--remove`.

### 2. Neon: API key

[console.neon.tech](https://console.neon.tech) → tu avatar → **Account settings → API keys → Create**.

### 3. GitHub

En el repo → **Settings → Environments → New environment** → `azure`. Dentro del environment (o en
*Secrets and variables → Actions*):

| Tipo | Nombre | Valor |
|---|---|---|
| Variable | `AZURE_CLIENT_ID` | lo que imprimió el script |
| Variable | `AZURE_TENANT_ID` | ídem |
| Variable | `AZURE_SUBSCRIPTION_ID` | ídem |
| Variable | `AZURE_DOMAIN` | ídem (ej. `tuusuario.onmicrosoft.com`) |
| Variable (opcional) | `BUDGET_EMAIL` | mail para la alerta de presupuesto y las fallas de jobs |
| **Secret** | `NEON_API_KEY` | la API key de Neon |

### 4. Databricks: activar la cuenta (una sola vez en la vida del tenant)

La primera vez que se crea un workspace de Azure Databricks en tu organización, se crea también la **cuenta de
Databricks**, pero queda sin dueño hasta que un **Administrador Global** de Entra ID entra una vez (regla de
seguridad de Databricks). Hasta entonces la API responde `Did not find workspace with specified org ID`.

Después del primer `up` (cuando Terraform ya creó el workspace):
1. portal.azure.com → **dbw-andescredito** → **Launch Workspace** (entrar y cerrar).
2. https://accounts.azuredatabricks.net → **Sign in with Microsoft Entra ID** (quedás como account admin).
3. Volver a correr `up`.

No hace falta repetirlo: aunque `down` borre todo, la cuenta de Databricks queda activa.


### Tablas de sistema (opcional, para el agente DataOps)

Las funciones `ops.ultimas_fallas_de_job`, `ops.tareas_fallidas` y `ops.costo_dbu_por_job` leen las tablas de sistema
de Databricks (`system.lakeflow`, `system.billing`). En una cuenta nueva solo un **admin del metastore** puede
habilitarlas y dar permiso. Si no hay acceso, el despliegue las omite con un aviso y todo lo demás funciona.
Para habilitarlas: como account admin, en el SQL editor del workspace corré
`GRANT USE CATALOG ON CATALOG system TO \`account users\`` y
`GRANT USE SCHEMA, SELECT ON SCHEMA system.lakeflow TO \`account users\`` (idem `system.billing`), y volvé a correr `up`.

## Usarlo

- **Botón:** Actions → **plataforma** → *Run workflow* → `up` / `capturas` / `down`.
- **GitOps:** cambiar `accion:` en [`infra/estado.yml`](../infra/estado.yml) y hacer push.

Las capturas quedan en [`docs/capturas/azure/`](capturas/azure/) y las respuestas de Genie en
`docs/casos/genie_respuestas/azure/`, commiteadas por el propio workflow.

## Terraform: qué hace y cómo leerlo

La infraestructura de Azure está en [`infra/terraform/`](../infra/terraform/):

| Archivo | Qué tiene |
|---|---|
| `versions.tf` | versión de Terraform y de los providers (azurerm, random) y cómo se autentica (OIDC en GitHub, `az login` en local) |
| `backend.tf` | dónde guarda el estado: un blob en un storage de Azure aparte (`rg-andescredito-tfstate`) |
| `variables.tf` | lo configurable: prefijo, región, DSN de Neon (sensible), SKU de Databricks, presupuesto |
| `main.tf` | los recursos: resource group, Event Hubs, registro de imágenes (ACR) y Container Apps para la API, Key Vault y secretos, storage ADLS Gen2, Access Connector con su rol, workspace de Databricks y presupuesto |
| `outputs.tf` | nombres y URLs que usan los pasos siguientes (ningún secreto) |
| `tf.sh` | envoltorio: crea el storage del estado si falta, `init`, `plan`/`apply`/`destroy`, y exporta las salidas |

Cómo funciona en cada `up`: `tf.sh apply` hace `terraform init` contra el estado remoto, compara el código con lo que
existe en Azure y crea o ajusta solo la diferencia. En `down`, `tf.sh destroy` borra todo lo que figura en el
estado y después borra el propio storage del estado.

En tu máquina: `az login`, `export PG_DSN=...` y `bash infra/terraform/tf.sh plan` para ver qué haría sin tocar nada.

## Costos

| Recurso | Costo aproximado prendido |
|---|---|
| Container Apps (API, 0,5 vCPU) + ACR Basic | ~USD 0,2-0,5/día (Container Apps tiene un cupo gratis mensual) |
| Event Hubs Standard (1 unidad; Basic no habla Kafka) | ~USD 0,75/día |
| Storage, Key Vault | centavos |
| Azure Databricks (trial) | DBUs gratis 14 días; serverless se cobra aparte del trial según la región |
| Neon | gratis (plan free) |

Con `BUDGET_EMAIL`, una alerta avisa al 80 % de USD 30/mes. **Después de sacar las capturas, `down`.**

## Cómo se hace con seguridad

- Cero contraseñas de Azure: GitHub firma un token OIDC y Entra ID lo cambia por uno de Azure válido 1 hora,
  solo para el environment `azure` de este repo.
- Los secretos que genera la plataforma (claves de la API, conexión de Event Hubs, DSN de Neon) se guardan solo
  en Key Vault y se enmascaran en los logs. El repo y los logs no tienen ninguno.
- El usuario de capturas tiene una clave aleatoria que vive solo dentro del job y se borra con `down`.
- Unity Catalog vive a nivel cuenta: `down` borra catálogo, external location y credencial **antes** del
  resource group, para que un `up` posterior no encuentre restos rotos.

## Si algo falla

El workflow es idempotente: corregís y volvés a correr `up`, reusa lo que ya existe (incluidos los secretos de
Key Vault). Los errores típicos de una primera corrida y cómo se resolvieron están en el
la tabla de errores típicos de abajo.
