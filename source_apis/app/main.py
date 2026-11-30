"""APIs de los sistemas de AndesCrédito (se despliega en Azure Container Apps).

Tres "sistemas" en una sola app para mantener bajo el costo:

- ``/oauth/token`` + ``/cobranzas/v1/gestiones``: sistema de cobranzas. OAuth2
  client-credentials, paginación por cursor, rate limit (429 + Retry-After).
- ``/buro/v1/informes/{dni}``: buró de crédito externo. API key, COBRA por
  consulta (header ``X-Query-Cost``), a veces lento.
- ``/webhooks/pagos``: recibe los webhooks del procesador de pagos (firma HMAC)
  y los publica en Event Hubs. No deduplica a propósito: la idempotencia es
  responsabilidad del lakehouse (incidente #1).

Correr local:  uvicorn source_apis.app.main:app --reload
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import random
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from source_apis.app import chaos
from source_apis.app.bureau_model import bureau_profile
from source_apis.app.events import EventPublisher
from source_apis.app.settings import SETTINGS

log = logging.getLogger("andes-api")
logging.basicConfig(level=logging.INFO)

state: dict = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    state["pool"] = ConnectionPool(SETTINGS.pg_dsn, min_size=1, max_size=8, kwargs={"autocommit": True}, open=True)
    state["publisher"] = EventPublisher(SETTINGS.eventhub_conn, SETTINGS.eventhub_name, SETTINGS.local_events_dir)
    yield
    state["pool"].close()


app = FastAPI(title="AndesCrédito — APIs operacionales", version="1.0.0", lifespan=lifespan)


def pool() -> ConnectionPool:
    return state["pool"]


# ----------------------------------------------------------------------------- utilidades
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(client_id: str, ttl: int) -> str:
    payload = _b64(json.dumps({"sub": client_id, "exp": int(time.time()) + ttl}).encode())
    sig = _b64(hmac.new(SETTINGS.jwt_secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_token(token: str) -> str:
    try:
        payload, sig = token.split(".")
    except ValueError as exc:
        raise HTTPException(401, "token inválido") from exc
    expected = _b64(hmac.new(SETTINGS.jwt_secret.encode(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(401, "firma inválida")
    body = json.loads(_unb64(payload))
    if body["exp"] < time.time():
        raise HTTPException(401, "token vencido")
    return body["sub"]


class RateLimiter:
    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str, per_min: int) -> float | None:
        now = time.time()
        with self.lock:
            q = self.hits[key]
            while q and q[0] < now - 60:
                q.popleft()
            if len(q) >= per_min:
                return 60 - (now - q[0])
            q.append(now)
        return None


limiter = RateLimiter()


def oauth_client(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "falta Bearer token")
    client = verify_token(authorization.removeprefix("Bearer "))
    retry = limiter.check(client, int(chaos.get_chaos(pool())["rate_limit_per_min"]))
    if retry is not None:
        raise HTTPException(429, "rate limit excedido", headers={"Retry-After": str(max(1, int(retry)))})
    return client


# ----------------------------------------------------------------------------- generales
@app.get("/health")
def health() -> dict:
    with pool().connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "ts": datetime.now(UTC).isoformat()}


@app.post("/oauth/token")
async def token(request: Request) -> dict:
    form = await request.form()
    if form.get("grant_type") != "client_credentials":
        raise HTTPException(400, "grant_type no soportado")
    cid, secret = form.get("client_id"), form.get("client_secret")
    if SETTINGS.oauth_clients.get(cid) != secret:
        raise HTTPException(401, "credenciales inválidas")
    ttl = int(chaos.get_chaos(pool())["token_ttl_s"])
    return {"access_token": issue_token(cid, ttl), "token_type": "Bearer", "expires_in": ttl}


# ----------------------------------------------------------------------------- cobranzas
def _encode_cursor(updated_at: datetime, action_id: int) -> str:
    return _b64(json.dumps([updated_at.isoformat(), action_id]).encode())


def _decode_cursor(cursor: str) -> tuple[datetime, int]:
    ts, aid = json.loads(_unb64(cursor))
    return datetime.fromisoformat(ts), int(aid)


@app.get("/cobranzas/v1/gestiones")
def gestiones(
    response: Response,
    updated_since: datetime | None = None,
    cursor: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=500, ge=1, le=1000),
    _client: str = Depends(oauth_client),
) -> dict:
    since = updated_since or datetime(1970, 1, 1, tzinfo=UTC)
    mode = chaos.get_chaos(pool())["pagination_mode"]
    cols = ("a.action_id, a.loan_id, a.client_id, a.collector_id, c.full_name AS collector_name, c.team AS collector_team,"
            " a.action_ts, a.channel, a.result, a.notes, a.updated_at")
    with pool().connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT count(*) AS n FROM cobranzas.actions WHERE updated_at > %s", (since,))
        total = cur.fetchone()["n"]
        response.headers["X-Total-Count"] = str(total)
        if mode == "page":
            # Contrato "nuevo" (incidente de paginación): numerado, sin next_cursor.
            cur.execute(f"SELECT {cols} FROM cobranzas.actions a JOIN cobranzas.collectors c USING (collector_id) "
                        "WHERE a.updated_at > %s ORDER BY a.updated_at, a.action_id LIMIT %s OFFSET %s",
                        (since, limit, (page - 1) * limit))
            rows = cur.fetchall()
            return {"data": rows, "page": page, "next_page": page + 1 if page * limit < total else None}
        if cursor:
            c_ts, c_id = _decode_cursor(cursor)
            cur.execute(f"SELECT {cols} FROM cobranzas.actions a JOIN cobranzas.collectors c USING (collector_id) "
                        "WHERE a.updated_at > %s AND (a.updated_at, a.action_id) > (%s, %s) "
                        "ORDER BY a.updated_at, a.action_id LIMIT %s", (since, c_ts, c_id, limit))
        else:
            cur.execute(f"SELECT {cols} FROM cobranzas.actions a JOIN cobranzas.collectors c USING (collector_id) "
                        "WHERE a.updated_at > %s ORDER BY a.updated_at, a.action_id LIMIT %s", (since, limit))
        rows = cur.fetchall()
    next_cursor = _encode_cursor(rows[-1]["updated_at"], rows[-1]["action_id"]) if len(rows) == limit else None
    return {"data": rows, "next_cursor": next_cursor}


# ----------------------------------------------------------------------------- buró
@app.get("/buro/v1/informes/{dni}")
async def informe(dni: str, response: Response, x_api_key: str = Header(default="")) -> dict:
    if x_api_key not in SETTINGS.bureau_api_keys:
        raise HTTPException(401, "API key inválida")
    if not dni.isdigit() or not 7 <= len(dni) <= 9:
        raise HTTPException(404, "persona no encontrada")
    knobs = chaos.get_chaos(pool())
    status = 200
    if random.random() < float(knobs["bureau_error_rate"]):
        status = 503
    # El buró cobra la consulta aunque después tarde o falle (así funcionan los contratos reales).
    await run_in_threadpool(_log_bureau_query, dni, x_api_key, status)
    if status == 503:
        raise HTTPException(503, "servicio no disponible")
    if random.random() < float(knobs["bureau_timeout_rate"]):
        import asyncio

        await asyncio.sleep(8)
    response.headers["X-Query-Cost"] = SETTINGS.bureau_cost_ars
    return {**bureau_profile(dni), "fecha_informe": datetime.now(UTC).date().isoformat()}


def _log_bureau_query(dni: str, key: str, status: int) -> None:
    with pool().connection() as conn:
        conn.execute("INSERT INTO buro.query_log (dni, api_key_hint, status, cost_ars) VALUES (%s, %s, %s, %s)",
                     (dni, key[:4] + "***", status, SETTINGS.bureau_cost_ars))


# ----------------------------------------------------------------------------- webhooks
REQUIRED = {"event_id", "payment_id", "event_type", "loan_id", "installment_id", "amount", "event_ts"}


@app.post("/webhooks/pagos", status_code=202)
async def webhook_pagos(request: Request, x_andes_signature: str = Header(default="")) -> dict:
    body = await request.body()
    expected = hmac.new(SETTINGS.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, x_andes_signature):
        raise HTTPException(401, "firma inválida")
    event = json.loads(body)
    missing = REQUIRED - event.keys()
    if missing:
        raise HTTPException(422, f"faltan campos: {sorted(missing)}")
    event["received_at"] = datetime.now(UTC).isoformat()
    await run_in_threadpool(state["publisher"].publish, event)
    return {"status": "accepted", "event_id": event["event_id"]}


# ----------------------------------------------------------------------------- admin (caos)
def admin(x_admin_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_admin_token, SETTINGS.admin_token):
        raise HTTPException(403, "solo admin")


@app.get("/admin/chaos", dependencies=[Depends(admin)])
def get_chaos() -> dict:
    return chaos.get_chaos(pool())


@app.put("/admin/chaos", dependencies=[Depends(admin)])
async def put_chaos(request: Request) -> dict:
    try:
        return chaos.set_chaos(pool(), await request.json())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/admin/chaos", dependencies=[Depends(admin)])
def delete_chaos() -> dict:
    return chaos.reset_chaos(pool())
