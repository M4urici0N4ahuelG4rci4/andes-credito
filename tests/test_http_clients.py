import base64
import json
from decimal import Decimal

import httpx
import pytest

from andes_credito.clients.bureau import BureauClient
from andes_credito.clients.collections import CollectionsClient, IncompleteExtraction
from andes_credito.http import RetryExhausted, RetryPolicy, request_with_retry

NO_SLEEP = RetryPolicy(max_attempts=4, base_delay=0, sleep=lambda s: None)


def test_retry_respeta_retry_after_y_no_reintenta_4xx():
    calls, sleeps = [], []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"ok": True})

    c = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")
    pol = RetryPolicy(max_attempts=5, sleep=sleeps.append)
    assert request_with_retry(c, "GET", "/a", pol).json() == {"ok": True}
    assert sleeps == [7.0, 7.0]

    c2 = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400)), base_url="http://x")
    with pytest.raises(httpx.HTTPStatusError):
        request_with_retry(c2, "GET", "/a", NO_SLEEP)


def test_retry_tiene_tope():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)), base_url="http://x")
    with pytest.raises(RetryExhausted):
        request_with_retry(c, "GET", "/a", NO_SLEEP)


class FakeCollections:
    """API de cobranzas falsa: 1.234 gestiones, cursor, token que se revoca una vez."""

    def __init__(self, total=1234, mode="cursor", revoke_after=3):
        self.items = [{"action_id": i, "updated_at": f"2026-01-01T00:00:{i % 60:02d}Z"} for i in range(total)]
        self.mode, self.calls, self.tokens, self.revoke_after = mode, 0, 0, revoke_after

    def __call__(self, req: httpx.Request):
        if req.url.path == "/oauth/token":
            self.tokens += 1
            return httpx.Response(200, json={"access_token": f"t{self.tokens}", "expires_in": 3600})
        self.calls += 1
        if self.calls == self.revoke_after and req.headers["Authorization"] == "Bearer t1":
            return httpx.Response(401)
        if self.calls == 2:
            return httpx.Response(429, headers={"Retry-After": "0"})
        limit = int(req.url.params["limit"])
        headers = {"X-Total-Count": str(len(self.items))}
        if self.mode == "page":
            return httpx.Response(200, headers=headers, json={"data": self.items[:limit], "next_page": 2})
        start = int(base64.b64decode(req.url.params["cursor"])) if "cursor" in req.url.params else 0
        page = self.items[start:start + limit]
        nxt = base64.b64encode(str(start + limit).encode()).decode() if start + limit < len(self.items) else None
        return httpx.Response(200, headers=headers, json={"data": page, "next_cursor": nxt})


def make_client(fake):
    http = httpx.Client(transport=httpx.MockTransport(fake), base_url="http://api")
    return CollectionsClient("http://api", "id", "secret", policy=NO_SLEEP, page_size=100, http_client=http)


def test_cursor_completo_con_429_y_token_revocado():
    fake = FakeCollections()
    items = list(make_client(fake).iter_actions(None))
    assert len(items) == 1234
    assert len({i["action_id"] for i in items}) == 1234
    assert fake.tokens == 2  # renovó el token después del 401


def test_cambio_de_paginacion_se_detecta():
    with pytest.raises(IncompleteExtraction):
        list(make_client(FakeCollections(mode="page", revoke_after=-1)).iter_actions(None))


def test_buro_cache_presupuesto_y_timeouts():
    attempts = {"n": 0}

    def handler(req):
        attempts["n"] += 1
        dni = req.url.path.rsplit("/", 1)[1]
        if dni.endswith("9"):
            raise httpx.ReadTimeout("lento", request=req)
        return httpx.Response(200, headers={"X-Query-Cost": "350.00"}, json={"dni": dni, "score": 700})

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://b")
    c = BureauClient("http://b", "k", max_queries=3, max_cost=Decimal("10000"),
                     policy=RetryPolicy(max_attempts=2, base_delay=0, sleep=lambda s: None), http_client=http)
    dnis = ["30000001", "30000002", "30000009", "30000003", "30000004", "30000005"]
    out = c.fetch_many(dnis, already_cached={"30000002"})
    assert [r["dni"] for r in out] == ["30000001", "30000003", "30000004"]
    assert c.stats.cache_hits == 1
    assert c.stats.failures == 1
    assert attempts["n"] == 2 + 3  # el DNI lento se intentó 2 veces, no 5
    assert c.stats.cost == Decimal("1050.00")
    assert json.dumps(out)  # serializable


def test_token_corto_no_se_pide_en_cada_request():
    """Bug encontrado con el caos de token de 60 s: el margen fijo de renovación (60 s) renovaba siempre."""
    from andes_credito.clients.collections import TokenManager

    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, json={"access_token": f"t{calls['n']}", "expires_in": 60})

    tm = TokenManager(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x"), "/oauth/token", "a", "b")
    tokens = {tm.token() for _ in range(50)}
    assert calls["n"] == 1 and tokens == {"t1"}
