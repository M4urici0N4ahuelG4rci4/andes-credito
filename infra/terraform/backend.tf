# Dónde guarda Terraform su estado: un blob en un storage de Azure.
# Los valores (resource group, cuenta, contenedor) se pasan en `terraform init -backend-config=...`
# porque dependen de la suscripción. Los crea el workflow antes del init (infra/terraform/state.sh).
#
# Por qué remoto y no un archivo local: cada corrida de GitHub Actions arranca en una máquina nueva; sin un
# estado compartido, Terraform no sabría qué creó la corrida anterior y no podría borrarlo con `down`.
terraform {
  backend "azurerm" {
    key = "andes-credito.tfstate"
  }
}
