"""Utilidades para que el mismo job corra en Databricks y en local."""

from __future__ import annotations

import os


def in_databricks() -> bool:
    return "DATABRICKS_RUNTIME_VERSION" in os.environ


def get_secret(scope: str, key: str, env: str) -> str:
    """En Databricks lee del secret scope (respaldado por Azure Key Vault); en local, de la variable de entorno."""
    if os.getenv(env):
        return os.environ[env]
    if in_databricks():
        from databricks.sdk.runtime import dbutils  # type: ignore

        return dbutils.secrets.get(scope=scope, key=key)
    raise RuntimeError(f"Falta el secreto {scope}/{key} (o la variable de entorno {env})")
