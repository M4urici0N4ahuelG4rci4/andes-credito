# =====================================================================
# Infraestructura de Azure de AndesCrédito con Terraform.
#
# Qué hace Terraform acá: describe en código TODOS los recursos de Azure (qué existen y cómo se configuran).
# `terraform apply` los crea o los ajusta hasta que coincidan con el código; `terraform destroy` borra
# exactamente lo que creó. El "estado" (qué creó y con qué ID) se guarda en un storage de Azure aparte
# (ver backend.tf), así cualquier corrida de GitHub Actions sabe qué hay.
#
# Lo que NO hace Terraform: lo de adentro de Databricks (jobs, pipeline, dashboard, Genie). Eso lo despliegan
# los Declarative Automation Bundles (databricks.yml), que son la herramienta nativa para eso.
# =====================================================================

terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.14"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "azurerm" {
  # Autenticación: en GitHub Actions por OIDC (variables ARM_USE_OIDC, ARM_CLIENT_ID, ARM_TENANT_ID,
  # ARM_SUBSCRIPTION_ID). En tu máquina, con `az login`. Ninguna contraseña en el código.
  features {
    key_vault {
      # Al destruir, purgar el Key Vault: si no, queda en "soft delete" 7 días y el nombre no se puede reusar.
      purge_soft_delete_on_destroy    = true
      recover_soft_deleted_key_vaults = true
    }
    resource_group {
      # Databricks crea cosas propias dentro del RG; permitir borrarlo igual.
      prevent_deletion_if_contains_resources = false
    }
  }
}
