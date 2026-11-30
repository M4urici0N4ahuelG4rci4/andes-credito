"""Crea o actualiza los Genie Agents desde src/genie/*.yml (Genie como código).

    python scripts/deploy_genie.py --catalog andes_credito_dev --warehouse-id <id> [--agent riesgo]
    python scripts/deploy_genie.py ... --broken   # incidente #6: sin instrucciones ni metric view

Idempotente: busca el agente por título y lo actualiza; si no existe, lo crea.
Los IDs son determinísticos (hash del contenido), así el diff entre versiones es legible.
Requiere DATABRICKS_HOST / DATABRICKS_TOKEN (o un perfil del CLI).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import yaml

GENIE_DIR = Path(__file__).resolve().parents[1] / "src" / "genie"


def hid(*parts: str) -> str:
    return hashlib.md5("|".join(parts).encode()).hexdigest()


def load_agent(name: str, catalog: str) -> dict:
    raw = (GENIE_DIR / f"{name}.yml").read_text(encoding="utf-8").replace("{catalog}", catalog)
    return yaml.safe_load(raw)


def build_serialized_space(cfg: dict, broken: bool = False) -> dict:
    tables = [t for t in cfg["tables"] if ".mv_" not in t]
    metric_views = [t for t in cfg["tables"] if ".mv_" in t]
    if broken:
        # Así estaba el agente cuando el directorio levantó el ticket del incidente #6:
        # la tabla cruda del snapshot, sin metric view ni definición de mora.
        catalog = cfg["tables"][0].split(".")[0]
        tables = sorted(set(tables) | {f"{catalog}.gold.portfolio_snapshot"})
        metric_views = []
    space: dict = {
        "version": 2,
        "config": {"sample_questions": sorted(
            [{"id": hid("sq", q), "question": [q]} for q in cfg.get("sample_questions", [])], key=lambda x: x["id"])},
        "data_sources": {"tables": [{"identifier": t} for t in sorted(tables)]},
    }
    if metric_views:
        space["data_sources"]["metric_views"] = [{"identifier": t} for t in sorted(metric_views)]
    if not broken:
        space["instructions"] = {
            "text_instructions": [{"id": hid("ti", cfg["title"]), "content": [cfg["instructions"]]}],
            "example_question_sqls": sorted(
                [{"id": hid("ex", e["question"]), "question": [e["question"]], "sql": [e["sql"].strip()]}
                 for e in cfg.get("example_sqls", [])], key=lambda x: x["id"]),
        }
    bms = []
    for b in cfg.get("benchmarks", []):
        q = {"id": hid("bm", b["question"]), "question": [b["question"]],
             "answer": [{"format": "SQL", "content": [b["sql"].strip()] if b.get("sql") else []}]}
        if b.get("note"):
            q["evaluation_note"] = [b["note"]]
        bms.append(q)
    if bms:
        space["benchmarks"] = {"questions": sorted(bms, key=lambda x: x["id"])}
    return space


def find_space(w, title: str) -> str | None:
    token = None
    while True:
        resp = w.api_client.do("GET", "/api/2.0/genie/spaces", query={"page_token": token} if token else None)
        for s in resp.get("spaces", []):
            if s.get("title") == title:
                return s["space_id"]
        token = resp.get("next_page_token")
        if not token:
            return None


def accesibles(w, tables: list[str]) -> list[str]:
    """Deja solo las tablas que la identidad puede leer. Genie rechaza el espacio entero si falta acceso a una;
    el caso típico son las tablas de sistema (system.lakeflow) en una cuenta donde no están habilitadas."""
    ok = []
    for t in tables:
        try:
            w.tables.get(t)
            ok.append(t)
        except Exception as exc:  # noqa: BLE001
            print(f"   omitida {t}: sin acceso ({str(exc).splitlines()[0][:100]})")
    return ok


def deploy(w, name: str, catalog: str, warehouse_id: str, parent_path: str, broken: bool) -> str:
    cfg = load_agent(name, catalog)
    cfg["tables"] = accesibles(w, cfg["tables"])
    space = build_serialized_space(cfg, broken)
    body = {"title": cfg["title"], "description": cfg["description"], "warehouse_id": warehouse_id,
            "serialized_space": json.dumps(space, ensure_ascii=False)}
    space_id = find_space(w, cfg["title"])
    if space_id:
        w.api_client.do("PATCH", f"/api/2.0/genie/spaces/{space_id}", body=body)
        print(f"actualizado {cfg['title']} ({space_id})")
    else:
        w.workspace.mkdirs(parent_path)
        resp = w.api_client.do("POST", "/api/2.0/genie/spaces", body={**body, "parent_path": parent_path})
        space_id = resp["space_id"]
        print(f"creado {cfg['title']} ({space_id})")
    return space_id


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--warehouse-id", required=True)
    ap.add_argument("--agent", choices=["riesgo", "cobranzas", "dataops"], action="append")
    ap.add_argument("--parent-path", default="/Workspace/Shared/andes_credito/genie")
    ap.add_argument("--broken", action="store_true", help="reproduce el incidente #6 (solo para riesgo)")
    ap.add_argument("--dry-run", action="store_true", help="imprime el serialized_space y no despliega")
    a = ap.parse_args()
    agents = a.agent or ["riesgo", "cobranzas", "dataops"]
    if a.dry_run:
        for n in agents:
            print(json.dumps(build_serialized_space(load_agent(n, a.catalog), a.broken), indent=2, ensure_ascii=False))
        raise SystemExit(0)
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    ids = {n: deploy(w, n, a.catalog, a.warehouse_id, a.parent_path, a.broken) for n in agents}
    print(json.dumps(ids, indent=2))
