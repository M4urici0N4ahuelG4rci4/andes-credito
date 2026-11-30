from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _json_env(name: str, default: dict) -> dict:
    raw = os.getenv(name)
    return json.loads(raw) if raw else default


@dataclass(frozen=True)
class Settings:
    pg_dsn: str = os.getenv("PG_DSN", "postgresql://andes:andes@localhost:5432/andes")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-jwt-secret")
    # {"client_id": "client_secret"} para OAuth2 client-credentials (API de cobranzas)
    oauth_clients: dict = field(default_factory=lambda: _json_env("OAUTH_CLIENTS", {"databricks-ingesta": "dev-secret"}))
    # API keys del buró → nombre del cliente
    bureau_api_keys: dict = field(default_factory=lambda: _json_env("BUREAU_API_KEYS", {"dev-bureau-key": "andescredito"}))
    bureau_cost_ars: str = os.getenv("BUREAU_COST_ARS", "350.00")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "dev-webhook-secret")
    admin_token: str = os.getenv("ADMIN_TOKEN", "dev-admin-token")
    eventhub_conn: str | None = os.getenv("EVENTHUB_CONNECTION_STRING")
    eventhub_name: str = os.getenv("EVENTHUB_NAME", "pagos")
    local_events_dir: str = os.getenv("LOCAL_EVENTS_DIR", "./data/eventhub_local")


SETTINGS = Settings()
