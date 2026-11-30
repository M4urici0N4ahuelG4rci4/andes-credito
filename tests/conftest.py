import os

import pytest

PG_DSN = os.getenv("TEST_PG_DSN", os.getenv("PG_DSN", "postgresql://andes:andes@localhost:5432/andes"))


@pytest.fixture(scope="session")
def spark(tmp_path_factory):
    pyspark = pytest.importorskip("pyspark")  # noqa: F841
    from pyspark.sql import SparkSession

    wh = tmp_path_factory.mktemp("warehouse")
    s = (
        SparkSession.builder.master("local[2]")
        .appName("andes-tests")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.sql.warehouse.dir", str(wh))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    yield s
    s.stop()


@pytest.fixture(scope="session")
def pg_dsn():
    psycopg = pytest.importorskip("psycopg")
    try:
        with psycopg.connect(PG_DSN, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception:
        pytest.skip("Postgres no disponible (definí TEST_PG_DSN)")
    return PG_DSN
