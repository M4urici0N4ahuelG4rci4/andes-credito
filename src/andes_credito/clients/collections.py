"""Cliente de la API del sistema de cobranzas.

- OAuth2 client-credentials, con renovación del token antes de que venza.
- Paginación por cursor (``next_cursor``). Nunca asumir ``page=N``: cuando la API
  cambió de paginación (ver runbook ``api-paginacion.md``) el job trajo una sola
  página sin error. Por eso validamos contra ``X-Total-Count``.
- 429 → backoff respetando ``Retry-After``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass

import httpx

from andes_credito.http import RetryPolicy, request_with_retry

log = logging.getLogger(__name__)


class IncompleteExtraction(RuntimeError):
    """La API informó más registros de los que pudimos leer."""


@dataclass
class TokenManager:
    client: httpx.Client
    token_url: str
    client_id: str
    client_secret: str
    refresh_margin_s: int = 60
    _token: str | None = None
    _expires_at: float = 0.0
    _margin: float = 0.0

    def token(self) -> str:
        if self._token is None or time.time() >= self._expires_at - self._margin:
            resp = self.client.post(
                self.token_url,
                data={"grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self.client_secret},
            )
            resp.raise_for_status()
            body = resp.json()
            ttl = int(body.get("expires_in", 3600))
            self._token = body["access_token"]
            self._expires_at = time.time() + ttl
            # Renovar un poco antes de que venza, pero nunca con un margen mayor al 20 % del TTL:
            # con tokens cortos (60 s) un margen fijo de 60 s pedía un token nuevo en CADA request.
            self._margin = min(self.refresh_margin_s, ttl * 0.2)
        return self._token

    def invalidate(self) -> None:
        self._token = None


class CollectionsClient:
    def __init__(
        self,
        base_url: str,
        client_id: str,
        client_secret: str,
        policy: RetryPolicy | None = None,
        page_size: int = 500,
        http_client: httpx.Client | None = None,
    ):
        self.http = http_client or httpx.Client(base_url=base_url, timeout=httpx.Timeout(20.0))
        self.tokens = TokenManager(self.http, "/oauth/token", client_id, client_secret)
        self.policy = policy or RetryPolicy()
        self.page_size = page_size

    def _get(self, path: str, params: dict) -> httpx.Response:
        for _ in range(2):
            headers = {"Authorization": f"Bearer {self.tokens.token()}"}
            try:
                return request_with_retry(self.http, "GET", path, self.policy, params=params, headers=headers)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 401:
                    log.warning("401: token vencido o revocado, renuevo y reintento")
                    self.tokens.invalidate()
                    continue
                raise
        raise RuntimeError("No se pudo autenticar contra la API de cobranzas")

    def iter_actions(self, updated_since: str | None) -> Iterator[dict]:
        """Itera todas las gestiones con ``updated_at > updated_since`` y valida el total."""
        params: dict = {"limit": self.page_size}
        if updated_since:
            params["updated_since"] = updated_since
        expected: int | None = None
        seen = 0
        cursor: str | None = None
        while True:
            if cursor:
                params["cursor"] = cursor
            resp = self._get("/cobranzas/v1/gestiones", params)
            if expected is None and "X-Total-Count" in resp.headers:
                expected = int(resp.headers["X-Total-Count"])
            body = resp.json()
            for item in body["data"]:
                seen += 1
                yield item
            cursor = body.get("next_cursor")
            if not cursor:
                break
        if expected is not None and seen < expected:
            raise IncompleteExtraction(f"La API informó {expected} gestiones y se leyeron {seen}")
        log.info("gestiones leídas: %s (esperadas %s)", seen, expected)
