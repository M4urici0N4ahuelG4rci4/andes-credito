"""Integración con Postgres real: simulador → core → API → extractores.

Necesita un Postgres (local o el service de CI). Usa la base ``andes_test``.
"""

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def env(pg_dsn, tmp_path_factory):
    import psycopg

    admin = pg_dsn
    test_dsn = pg_dsn.rsplit("/", 1)[0] + "/andes_test"
    with psycopg.connect(admin, autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = 'andes_test'").fetchone():
            c.execute("CREATE DATABASE andes_test")
    landing = tmp_path_factory.mktemp("landing")

    from generators import config, seed

    cfg = config.SimConfig(pg_dsn=test_dsn, landing_target=str(landing), scale=0.02)
    seed.CONFIG = cfg
    now = (datetime.now(UTC) - timedelta(days=1)).replace(microsecond=0)
    argv = sys.argv
    sys.argv = ["seed", "--reset", "--scale", "0.02", "--now", now.isoformat()]
    try:
        seed.main()
    finally:
        sys.argv = argv
    return {"dsn": test_dsn, "landing": landing, "cfg": cfg}


@pytest.fixture(scope="module")
def api(env, monkeypatch_module):
    monkeypatch_module.setenv("PG_DSN", env["dsn"])
    monkeypatch_module.setenv("LOCAL_EVENTS_DIR", str(env["landing"] / "eh"))
    for m in [m for m in sys.modules if m.startswith("source_apis.app.")]:
        if not m.endswith("bureau_model"):
            del sys.modules[m]
    from fastapi.testclient import TestClient

    from source_apis.app.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_seed_cuenta_la_historia(env):
    import psycopg

    with psycopg.connect(env["dsn"]) as c:
        loans, inst = c.execute("SELECT (SELECT count(*) FROM core.loans), (SELECT count(*) FROM core.installments)").fetchone()
        pol = dict(c.execute("SELECT policy_version, count(*) FROM core.applications GROUP BY 1").fetchall())
    assert loans > 300 and inst > loans * 6
    assert set(pol) == {"v1", "v2"}
    files = list((env["landing"] / "payments" / "backfill").glob("*.jsonl"))
    assert files
    first = json.loads(files[0].open().readline())
    assert isinstance(first["amount"], str)  # montos como string, nunca float


def test_api_token_paginacion_y_total(api):
    from andes_credito.clients.collections import CollectionsClient, IncompleteExtraction
    from andes_credito.http import RetryPolicy

    client = CollectionsClient("http://testserver", "databricks-ingesta", "dev-secret", page_size=250,
                               policy=RetryPolicy(max_attempts=3, base_delay=0, sleep=lambda s: None), http_client=api)
    items = list(client.iter_actions(None))
    assert len(items) == len({i["action_id"] for i in items}) > 250

    api.put("/admin/chaos", json={"pagination_mode": "page"}, headers={"X-Admin-Token": "dev-admin-token"})
    try:
        import source_apis.app.chaos as ch

        ch._cache["ts"] = 0
        with pytest.raises(IncompleteExtraction):
            list(client.iter_actions(None))
    finally:
        api.delete("/admin/chaos", headers={"X-Admin-Token": "dev-admin-token"})


def test_api_rechaza_sin_token_y_firma_invalida(api):
    assert api.get("/cobranzas/v1/gestiones").status_code == 401
    assert api.post("/webhooks/pagos", content=b"{}", headers={"X-Andes-Signature": "x"}).status_code == 401


def test_webhook_firmado_se_publica(api, env):
    from generators.sinks import sign

    ev = {"event_id": "evt_t", "payment_id": "Pt", "event_type": "payment.approved", "loan_id": 1, "installment_id": 1,
          "amount": "10.00", "event_ts": datetime.now(UTC).isoformat()}
    body = json.dumps(ev).encode()
    r = api.post("/webhooks/pagos", content=body, headers={"X-Andes-Signature": sign("dev-webhook-secret", body)})
    assert r.status_code == 202
    published = list((env["landing"] / "eh").glob("*.jsonl"))
    assert any("evt_t" in p.read_text() for p in published)


def test_buro_cobra_y_registra(api, env):
    import psycopg

    r = api.get("/buro/v1/informes/30123456", headers={"X-API-Key": "dev-bureau-key"})
    assert r.status_code == 200 and r.headers["X-Query-Cost"] == "350.00"
    with psycopg.connect(env["dsn"]) as c:
        assert c.execute("SELECT count(*) FROM buro.query_log WHERE dni = '30123456'").fetchone()[0] >= 1


def test_extraccion_incremental_y_hard_delete(env):
    import psycopg

    from andes_credito.extract.core import extract_core

    root = env["landing"] / "x"
    s1 = extract_core(env["dsn"], str(root))
    assert s1["tables"]["loans"]["rows"] > 0
    s2 = extract_core(env["dsn"], str(root))
    assert s2["tables"]["loans"]["rows"] < s1["tables"]["loans"]["rows"]  # incremental (solo el solapamiento)

    with psycopg.connect(env["dsn"]) as c:
        lid = c.execute("SELECT loan_id FROM core.loans ORDER BY loan_id DESC LIMIT 1").fetchone()[0]
        n_inst = c.execute("SELECT count(*) FROM core.installments WHERE loan_id = %s", (lid,)).fetchone()[0]
        c.execute("DELETE FROM sim.payment_plan WHERE loan_id = %s", (lid,))
        c.execute("DELETE FROM core.loans WHERE loan_id = %s", (lid,))
    s3 = extract_core(env["dsn"], str(root))
    assert s3["deletes"] == {"loans": 1, "installments": n_inst}
    deletes = [json.loads(line) for f in (root / "core" / "loans").glob("loans-deletes-*.jsonl") for line in f.open()]
    assert deletes[0]["loan_id"] == lid and deletes[0]["_op"] == "DELETE"
    ctl = sorted((root / "core" / "_control").glob("*.json"))[-1]
    assert json.loads(ctl.read_text())["tables"]["loans"]["count"] >= 1


def test_live_tick_emite_pagos_e_idempotencia_de_eventos(env, monkeypatch):
    from generators import live

    monkeypatch.setattr(live, "CONFIG", env["cfg"])
    stats = live.tick(0.02, "files")
    assert stats["aprobados"] > 0
    files = list((env["landing"] / "payments" / "live").glob("*.jsonl"))
    events = [json.loads(line) for f in files for line in f.open()]
    assert {e["event_type"] for e in events} <= {"payment.approved", "payment.rejected", "payment.reversed"}
    # El segundo tick no reenvía lo ya enviado (el plan quedó marcado)
    stats2 = live.tick(0.02, "files")
    assert stats2["aprobados"] < stats["aprobados"]


def test_dashboard_y_genie_usan_tablas_que_existen():
    root = Path(__file__).resolve().parents[1]
    sql = "\n".join(p.read_text() for p in (root / "src").rglob("*.sql"))
    for name in ["portfolio_snapshot", "cosechas", "pagos_diarios", "priorizacion_cobranza", "roll_rates",
                 "promesas_pago", "costos_buro_diario", "mv_cartera", "dim_prestamos", "conciliacion_core"]:
        assert name in sql, name


def test_originacion_en_vivo_en_horario_comercial(env):
    """Bug real: las originaciones en vivo (solo de 8 a 21 hs) dejaban el plan sin banderas y fallaba el COPY."""
    import psycopg

    from generators import live
    from generators.escenario import historia
    from generators.model import AR_OFFSET

    with psycopg.connect(env["dsn"]) as conn:
        sim = live.load_simulator(conn, 7)
        sim.esc = historia()
        now = datetime(2026, 11, 20, 15, tzinfo=UTC) + AR_OFFSET
        n = live.originate(conn, sim, now - timedelta(hours=6), now, scale=0.05)
        conn.commit()
        assert n > 0
        pend = conn.execute("SELECT count(*) FROM sim.payment_plan WHERE NOT pay_done AND loan_id IN "
                            "(SELECT loan_id FROM core.loans ORDER BY loan_id DESC LIMIT %s)", (n,)).fetchone()[0]
        assert pend > 0
