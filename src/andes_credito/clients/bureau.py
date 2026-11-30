"""Cliente del buró de crédito (API externa que COBRA por consulta).

Controles de costo (incidente #4):
- Caché: no se consulta un DNI que ya tiene informe en los últimos ``ttl_days``.
- Tope de intentos por DNI (``max_attempts``), sin reintentar timeouts en loop.
- Presupuesto por corrida (``max_queries`` y ``max_cost``): si se alcanza, se corta.
- Se registra el costo informado por la API en cada respuesta (``X-Query-Cost``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

import httpx

from andes_credito.http import RetryExhausted, RetryPolicy, request_with_retry

log = logging.getLogger(__name__)


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class BureauRunStats:
    queried: int = 0
    attempts: int = 0
    cache_hits: int = 0
    failures: int = 0
    not_found: int = 0
    cost: Decimal = field(default_factory=lambda: Decimal("0"))


class BureauClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        max_queries: int = 2_000,
        max_cost: Decimal = Decimal("500000"),
        policy: RetryPolicy | None = None,
        http_client: httpx.Client | None = None,
    ):
        self.http = http_client or httpx.Client(base_url=base_url, timeout=httpx.Timeout(5.0))
        self.api_key = api_key
        self.max_queries = max_queries
        self.max_cost = max_cost
        self.policy = policy or RetryPolicy(max_attempts=2, base_delay=1.0)
        self.stats = BureauRunStats()

    def _check_budget(self) -> None:
        if self.stats.queried >= self.max_queries:
            raise BudgetExceeded(f"Tope de consultas por corrida alcanzado ({self.max_queries})")
        if self.stats.cost >= self.max_cost:
            raise BudgetExceeded(f"Tope de costo por corrida alcanzado (${self.max_cost})")

    def _count_attempt(self, _attempt: int) -> None:
        self.stats.attempts += 1

    def fetch(self, dni: str) -> dict | None:
        self._check_budget()
        try:
            resp = request_with_retry(
                self.http,
                "GET",
                f"/buro/v1/informes/{dni}",
                self.policy,
                on_attempt=self._count_attempt,
                headers={"X-API-Key": self.api_key},
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                self.stats.not_found += 1
                return None
            raise
        except RetryExhausted:
            self.stats.failures += 1
            log.warning("buró sin respuesta para dni=***%s, se reintenta en la próxima corrida", dni[-3:])
            return None
        self.stats.queried += 1
        self.stats.cost += Decimal(resp.headers.get("X-Query-Cost", "0"))
        body = resp.json()
        body["_queried_at"] = datetime.now(UTC).isoformat()
        body["_query_cost"] = resp.headers.get("X-Query-Cost", "0")
        return body

    def fetch_many(self, dnis: list[str], already_cached: set[str]) -> list[dict]:
        out: list[dict] = []
        for dni in dnis:
            if dni in already_cached:
                self.stats.cache_hits += 1
                continue
            try:
                rep = self.fetch(dni)
            except BudgetExceeded as exc:
                log.warning("%s. Se procesaron %s DNIs.", exc, self.stats.queried)
                break
            if rep is not None:
                out.append(rep)
        return out
