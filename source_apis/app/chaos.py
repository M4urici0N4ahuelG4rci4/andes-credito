"""Perillas de caos de la API, guardadas en Postgres (sim.state) para que
apliquen a todas las instancias de la API. Los scripts de
``generators/chaos`` las cambian con ``PUT /admin/chaos``."""

from __future__ import annotations

import time

DEFAULTS = {
    "pagination_mode": "cursor",      # cursor | page  (incidente: la API cambia la paginación)
    "rate_limit_per_min": "600",      # requests por minuto por cliente (429 si se supera)
    "token_ttl_s": "3600",            # duración del token OAuth
    "bureau_timeout_rate": "0.0",     # fracción de consultas al buró que tardan 8 s (y COBRAN igual)
    "bureau_error_rate": "0.0",       # fracción de 503 del buró
}

_cache: dict = {"ts": 0.0, "values": dict(DEFAULTS)}


def get_chaos(pool) -> dict:
    if time.time() - _cache["ts"] < 5:
        return _cache["values"]
    values = dict(DEFAULTS)
    with pool.connection() as conn:
        for k, v in conn.execute("SELECT key, value FROM sim.state WHERE key LIKE 'api.%'").fetchall():
            values[k.removeprefix("api.")] = v
    _cache.update(ts=time.time(), values=values)
    return values


def set_chaos(pool, updates: dict) -> dict:
    unknown = set(updates) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"perillas desconocidas: {sorted(unknown)}")
    with pool.connection() as conn:
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO sim.state (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (f"api.{k}", str(v)),
            )
    _cache["ts"] = 0.0
    return get_chaos(pool)


def reset_chaos(pool) -> dict:
    with pool.connection() as conn:
        conn.execute("DELETE FROM sim.state WHERE key LIKE 'api.%'")
    _cache["ts"] = 0.0
    return get_chaos(pool)
