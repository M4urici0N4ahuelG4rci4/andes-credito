"""Configuración del simulador (variables de entorno, ver .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class SimConfig:
    pg_dsn: str = os.getenv("PG_DSN", "postgresql://andes:andes@localhost:5432/andes")
    api_url: str = os.getenv("API_URL", "http://localhost:8000")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "dev-webhook-secret")
    # Dónde caen los archivos: carpeta local o "dbfs:/Volumes/<catalogo>/raw/landing"
    landing_target: str = os.getenv("LANDING_TARGET", "./data/landing")
    # webhook (API → Event Hubs) | eventhubs (directo) | files (Free Edition)
    payments_sink: str = os.getenv("PAYMENTS_SINK", "webhook")
    eventhub_conn: str | None = os.getenv("EVENTHUB_CONNECTION_STRING")
    eventhub_name: str = os.getenv("EVENTHUB_NAME", "pagos")
    seed: int = int(os.getenv("SIM_SEED", "42"))
    start_date: date = date.fromisoformat(os.getenv("SIM_START_DATE", "2025-08-01"))
    # 1.0 ≈ 3.000 préstamos/mes ≈ 35.000 activos. Usá 0.1 para Free Edition / pruebas.
    scale: float = float(os.getenv("SIM_SCALE", "1.0"))


CONFIG = SimConfig()
