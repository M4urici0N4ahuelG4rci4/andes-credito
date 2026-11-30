"""Helpers de los scripts de caos."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from ticket import open_ticket  # noqa: E402,F401


def api_chaos(**knobs) -> dict:
    """Cambia las perillas de caos de la API (PUT /admin/chaos)."""
    url = os.getenv("API_URL", "http://localhost:8000")
    r = httpx.put(f"{url}/admin/chaos", json=knobs, headers={"X-Admin-Token": os.getenv("ADMIN_TOKEN", "dev-admin-token")},
                  timeout=10)
    r.raise_for_status()
    return r.json()


def api_chaos_reset() -> dict:
    url = os.getenv("API_URL", "http://localhost:8000")
    r = httpx.delete(f"{url}/admin/chaos", headers={"X-Admin-Token": os.getenv("ADMIN_TOKEN", "dev-admin-token")},
                     timeout=10)
    r.raise_for_status()
    return r.json()
