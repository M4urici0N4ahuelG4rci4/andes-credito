variable "prefix" {
  description = "Prefijo de los nombres de los recursos"
  type        = string
  default     = "andescredito"
}

variable "location" {
  description = "Región de Azure. eastus2: misma zona geográfica que el proyecto de Neon (aws-us-east-1, Virginia) y con cómputo serverless de Databricks"
  type        = string
  default     = "eastus2"
}

variable "pg_dsn" {
  description = "Connection string del core en Neon (sale de infra/neon/neon.py). Se guarda solo en Key Vault y en la config de la API"
  type        = string
  sensitive   = true
}

variable "databricks_sku" {
  description = "trial = Premium gratis 14 días (Unity Catalog incluido); premium para uso permanente"
  type        = string
  default     = "trial"
}

variable "budget_email" {
  description = "Mail para la alerta de presupuesto. Vacío = sin alerta"
  type        = string
  default     = ""
}

variable "budget_usd" {
  description = "Presupuesto mensual en USD (avisa al 80 %)"
  type        = number
  default     = 30
}

variable "api_image" {
  description = "Imagen de la API en el ACR (la construye y sube tf.sh). Vacío = primera pasada: solo se crea el registro"
  type        = string
  default     = ""
}
