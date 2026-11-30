from pathlib import Path

import pytest

from andes_credito import sqlfile

SQL_DIR = Path(__file__).resolve().parents[1] / "src" / "sql"


def test_split_respeta_strings_dollar_y_comentarios():
    sql = """
    -- comentario; con punto y coma
    SELECT 'a;b' AS x;
    CREATE VIEW v AS $$ version: 1.1; algo $$;
    SELECT 1
    """
    stmts = sqlfile.split_statements(sql)
    assert len(stmts) == 3
    assert "'a;b'" in stmts[0]
    assert "version: 1.1; algo" in stmts[1]


def test_render_falla_si_falta_parametro():
    with pytest.raises(KeyError):
        sqlfile.render("SELECT * FROM ${catalog}.x WHERE d = '${fecha}'", {"catalog": "c"})


@pytest.mark.parametrize("path", sorted(SQL_DIR.rglob("*.sql")), ids=lambda p: p.name)
def test_todos_los_sql_renderizan(path):
    params = {"catalog": "andes_credito_dev", "start_date": "2026-01-01", "end_date": "2026-01-31"}
    stmts = sqlfile.load(path, params)
    assert stmts, f"{path} no tiene sentencias"
    assert all("${" not in s for s in stmts)


def test_metric_view_es_una_sola_sentencia_con_yaml_valido():
    import yaml

    stmts = sqlfile.load(SQL_DIR / "gold" / "views.sql", {"catalog": "c"})
    mv = [s for s in stmts if "WITH METRICS" in s]
    assert len(mv) == 1
    body = mv[0].split("$$")[1]
    spec = yaml.safe_load(body)
    names = {m["name"] for m in spec["measures"]}
    assert {"Mora", "Saldo de capital", "Saldo en mora"} <= names
    mora = next(m for m in spec["measures"] if m["name"] == "Mora")
    assert "Saldo en mora" in mora["expr"] and "Saldo de capital" in mora["expr"]
