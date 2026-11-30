# Valores que necesitan los pasos siguientes (API, Databricks, capturas). Ninguno es secreto:
# los secretos quedan en Key Vault y se leen de ahí.

output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "location" {
  value = azurerm_resource_group.main.location
}

output "acr_login_server" {
  value = azurerm_container_registry.main.login_server
}

output "app_name" {
  value = var.api_image == "" ? "" : azurerm_container_app.api[0].name
}

output "api_url" {
  value = local.api_url
}

output "key_vault" {
  value = azurerm_key_vault.main.name
}

output "eventhubs_namespace" {
  value = azurerm_eventhub_namespace.main.name
}

output "storage_account" {
  value = azurerm_storage_account.lake.name
}

output "access_connector_id" {
  value = azurerm_databricks_access_connector.main.id
}

output "databricks_host" {
  value = "https://${azurerm_databricks_workspace.main.workspace_url}"
}

output "databricks_resource_id" {
  value = azurerm_databricks_workspace.main.id
}
