"""Cliente HTTP con reintentos controlados.

Lecciones de los incidentes #4 (buró: reintentos sin control = costo x3) y del
429 de la API de cobranzas: siempre timeout, backoff exponencial con jitter,
respetar ``Retry-After`` y un tope duro de intentos.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

log = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class RetryExhausted(RuntimeError):
    pass


@dataclass
class RetryPolicy:
    max_attempts: int = 5
    base_delay: float = 0.5
    max_delay: float = 30.0
    retry_on_timeout: bool = True
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False)

    def delay_for(self, attempt: int, retry_after: str | None = None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), self.max_delay)
            except ValueError:
                pass
        exp = self.base_delay * (2 ** (attempt - 1))
        return min(self.max_delay, exp) * (0.5 + random.random() / 2)


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    policy: RetryPolicy,
    on_attempt: Callable[[int], None] | None = None,
    **kwargs,
) -> httpx.Response:
    """Hace el request reintentando solo errores transitorios. 4xx (salvo 429) no se reintenta."""
    last_exc: Exception | None = None
    for attempt in range(1, policy.max_attempts + 1):
        if on_attempt:
            on_attempt(attempt)
        try:
            resp = client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            last_exc = exc
            if not policy.retry_on_timeout:
                raise
            log.warning("timeout %s %s (intento %s)", method, url, attempt)
            if attempt < policy.max_attempts:
                policy.sleep(policy.delay_for(attempt))
            continue
        except httpx.TransportError as exc:
            last_exc = exc
            log.warning("error de red %s %s: %s (intento %s)", method, url, exc, attempt)
            if attempt < policy.max_attempts:
                policy.sleep(policy.delay_for(attempt))
            continue

        if resp.status_code in RETRYABLE_STATUS:
            last_exc = httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
            log.warning("HTTP %s en %s (intento %s)", resp.status_code, url, attempt)
            if attempt < policy.max_attempts:
                policy.sleep(policy.delay_for(attempt, resp.headers.get("Retry-After")))
            continue
        resp.raise_for_status()
        return resp
    raise RetryExhausted(f"{method} {url} falló tras {policy.max_attempts} intentos") from last_exc
