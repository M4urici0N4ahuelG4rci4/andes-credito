"""Validaciones estáticas del bundle, dashboard y Genie (corren en CI sin workspace)."""

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_yaml(p):
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def test_bundle_targets():
    b = load_yaml(ROOT / "databricks.yml")
    assert set(b["targets"]) == {"dev", "prod"}
    assert b["targets"]["dev"]["variables"]["catalog"].endswith("_dev")
    assert b["targets"]["prod"]["variables"]["catalog"].endswith("_prod")
    assert b["targets"]["prod"]["mode"] == "production"


def test_archivos_referenciados_por_jobs_existen():
    jobs = load_yaml(ROOT / "resources" / "jobs.yml")["resources"]["jobs"]
    for job in jobs.values():
        for t in job["tasks"]:
            if "spark_python_task" in t:
                path = (ROOT / "resources" / t["spark_python_task"]["python_file"]).resolve()
                assert path.exists(), path
                params = t["spark_python_task"].get("parameters", [])
                if "--files" in params:
                    for f in params[params.index("--files") + 1:]:
                        if f.startswith("--"):
                            break
                        assert (ROOT / "src" / f).exists(), f


def test_bureau_sin_reintentos_automaticos():
    jobs = load_yaml(ROOT / "resources" / "jobs.yml")["resources"]["jobs"]
    t = next(t for t in jobs["andes_credito_hourly"]["tasks"] if t["task_key"] == "extract_bureau")
    assert t["max_retries"] == 0  # incidente #4


def test_dashboard_campos_coinciden():
    d = json.loads((ROOT / "src" / "dashboards" / "directorio.lvdash.json").read_text(encoding="utf-8"))
    ds = {x["name"]: x for x in d["datasets"]}
    for page in d["pages"]:
        assert page["layoutVersion"] == "GRID_V1"
        rows: dict[int, int] = {}
        for item in page["layout"]:
            p = item["position"]
            rows[p["y"]] = rows.get(p["y"], 0) + p["width"]
            w = item["widget"]
            if "spec" not in w:
                continue
            q = w["queries"][0]["query"]
            assert q["datasetName"] in ds
            names = {f["name"] for f in q["fields"]}
            enc = w["spec"]["encodings"]
            used = [c["fieldName"] for c in enc.get("columns", [])] + [
                v["fieldName"] for k, v in enc.items() if isinstance(v, dict) and "fieldName" in v]
            assert set(used) <= names, (w["name"], set(used) - names)
        assert all(v == 12 for v in rows.values()), rows
    for x in d["datasets"]:
        sql = "".join(x["queryLines"])
        assert not re.search(r"\b(gold|silver|bronze)\.", sql), "las queries del dashboard no llevan esquema"


@pytest.mark.parametrize("agent", ["riesgo", "cobranzas", "dataops"])
def test_genie_serialized_space(agent):
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from deploy_genie import build_serialized_space, load_agent

    cfg = load_agent(agent, "andes_credito_dev")
    s = build_serialized_space(cfg)
    ids = [q["id"] for q in s["config"]["sample_questions"]]
    assert ids == sorted(ids) and all(re.fullmatch(r"[0-9a-f]{32}", i) for i in ids)
    assert len(s["instructions"]["text_instructions"]) == 1
    ex = [e["id"] for e in s["instructions"]["example_question_sqls"]]
    assert ex == sorted(ex)
    assert s["benchmarks"]["questions"], "cada agente necesita preguntas de evaluación"
    assert "{catalog}" not in json.dumps(s)
    if agent == "riesgo":
        assert s["data_sources"]["metric_views"][0]["identifier"].endswith("gold.mv_cartera")
        broken = build_serialized_space(cfg, broken=True)
        assert "instructions" not in broken and "metric_views" not in broken["data_sources"]


def test_contratos_de_datos_bien_formados():
    files = list((ROOT / "docs" / "contratos-de-datos").glob("*.yml"))
    assert len(files) >= 4
    for f in files:
        c = load_yaml(f)
        assert {"fuente", "dueño", "frecuencia", "sla"} <= set(c), f.name


def test_postmortems_y_runbooks():
    pm = sorted((ROOT / "docs" / "postmortems").glob("0*.md"))
    assert len(pm) >= 6
    for p in pm:
        t = p.read_text(encoding="utf-8")
        for h in ["## Impacto", "## Causa raíz", "## Detección", "## Solución", "## Cómo evitamos que vuelva"]:
            assert h in t, (p.name, h)
