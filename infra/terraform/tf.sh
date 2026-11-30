#!/usr/bin/env bash
# =====================================================================
# Envoltorio de Terraform para AndesCrédito (lo usa .github/workflows/plataforma.yml; también sirve en local
# después de `az login`).
#
#   bash infra/terraform/tf.sh apply     # crea el storage del estado si falta, init, plan y apply
#   bash infra/terraform/tf.sh destroy   # destroy y después borra el storage del estado (no queda nada)
#   bash infra/terraform/tf.sh plan      # solo muestra qué cambiaría
#
# Requiere PG_DSN (Neon) para apply/plan. Opcional: BUDGET_EMAIL.
# Las salidas (nombres de recursos, URLs; ningún secreto) se escriben en infra/azure/.outputs.env y,
# en GitHub Actions, en $GITHUB_ENV con los mismos nombres que usan los pasos siguientes.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")"

ACTION="${1:-plan}"
PREFIX="${PREFIX:-andescredito}"
LOCATION="${LOCATION:-eastus2}"
SUB_ID=$(az account show --query id -o tsv)
SUFFIX=$(echo -n "${PREFIX}${SUB_ID}" | md5sum | cut -c1-5)
STATE_RG="rg-${PREFIX}-tfstate"
STATE_SA="st${PREFIX}tf${SUFFIX}"
OUT="../azure/.outputs.env"

export ARM_SUBSCRIPTION_ID="$SUB_ID"
# En GitHub Actions: Terraform usa el token OIDC de GitHub directamente.
if [ -n "${ACTIONS_ID_TOKEN_REQUEST_URL:-}" ]; then
  export ARM_USE_OIDC=true ARM_CLIENT_ID="${AZURE_CLIENT_ID}" ARM_TENANT_ID="${AZURE_TENANT_ID}"
else
  export ARM_USE_CLI=true
fi

state_storage() {
  # Proveedores que usa el proyecto: en suscripciones nuevas vienen sin registrar.
  for rp in Microsoft.App Microsoft.ContainerRegistry Microsoft.OperationalInsights Microsoft.ManagedIdentity; do
    az provider register --namespace "$rp" --wait -o none
  done
  echo "==> Storage del estado de Terraform ($STATE_RG / $STATE_SA)"
  az group create -n "$STATE_RG" -l "$LOCATION" --tags proyecto=andes-credito uso=terraform-state -o none
  az storage account show -g "$STATE_RG" -n "$STATE_SA" -o none 2>/dev/null || \
    az storage account create -g "$STATE_RG" -n "$STATE_SA" -l "$LOCATION" --sku Standard_LRS \
      --min-tls-version TLS1_2 --allow-blob-public-access false -o none
  KEY=$(az storage account keys list -g "$STATE_RG" -n "$STATE_SA" --query "[0].value" -o tsv)
  az storage container create --account-name "$STATE_SA" --account-key "$KEY" -n tfstate -o none
}

init() {
  terraform init -input=false -reconfigure \
    -backend-config="resource_group_name=$STATE_RG" \
    -backend-config="storage_account_name=$STATE_SA" \
    -backend-config="container_name=tfstate"
}

tfvars() {
  export TF_VAR_pg_dsn="${PG_DSN:?Definí PG_DSN (connection string de Neon)}"
  export TF_VAR_prefix="$PREFIX" TF_VAR_location="$LOCATION" TF_VAR_budget_email="${BUDGET_EMAIL:-}"
}

export_outputs() {
  local j; j=$(terraform output -json)
  python3 - "$j" "$OUT" <<'PY'
import json, os, sys
o = {k: v["value"] for k, v in json.loads(sys.argv[1]).items()}
env = {
    "RG": o["resource_group"], "LOCATION": o["location"], "APP": o["app_name"], "API_URL": o["api_url"],
    "KEY_VAULT": o["key_vault"], "EVENTHUBS_NAMESPACE": o["eventhubs_namespace"],
    "STORAGE_ACCOUNT": o["storage_account"], "ACCESS_CONNECTOR_ID": o["access_connector_id"],
    "DATABRICKS_HOST": o["databricks_host"], "DATABRICKS_AZURE_RESOURCE_ID": o["databricks_resource_id"],
}
text = "".join(f"{k}={v}\n" for k, v in env.items())
open(sys.argv[2], "w").write(text)
if os.getenv("GITHUB_ENV"):
    open(os.environ["GITHUB_ENV"], "a").write(text)
print(text)
PY
}

case "$ACTION" in
  plan)
    state_storage; init; tfvars
    terraform plan -input=false
    ;;
  apply)
    state_storage; init; tfvars
    # 1.ª pasada: solo el registro de imágenes (ACR) y la identidad que la API usa para bajar la imagen.
    terraform apply -input=false -auto-approve \
      -target=azurerm_container_registry.main -target=azurerm_role_assignment.api_acr_pull
    # Construir la imagen de la API (source_apis/Dockerfile) y subirla al ACR.
    ACR="acr${PREFIX}${SUFFIX}"
    TAG=$(git rev-parse --short HEAD 2>/dev/null || date +%s)
    IMAGE="$(az acr show -n "$ACR" --query loginServer -o tsv)/andes-credito-api:${TAG}"
    echo "==> Imagen de la API: $IMAGE"
    az acr login -n "$ACR"
    docker build -q -f ../../source_apis/Dockerfile -t "$IMAGE" ../..
    docker push -q "$IMAGE"
    # 2.ª pasada: todo lo demás, con la Container App apuntando a esa imagen.
    export TF_VAR_api_image="$IMAGE"
    terraform apply -input=false -auto-approve
    export_outputs
    ;;
  destroy)
    if ! az group exists -n "$STATE_RG" | grep -q true; then
      echo "No hay estado de Terraform: nada que destruir."
      exit 0
    fi
    init
    # Para destruir no hace falta el DSN real, pero la variable es obligatoria.
    export TF_VAR_pg_dsn="${PG_DSN:-destroy}" TF_VAR_prefix="$PREFIX" TF_VAR_location="$LOCATION"
    terraform destroy -input=false -auto-approve
    echo "==> Borrando el storage del estado (ya no hay nada que recordar)"
    az group delete -n "$STATE_RG" --yes
    ;;
  *)
    echo "Uso: tf.sh plan|apply|destroy"; exit 1 ;;
esac
