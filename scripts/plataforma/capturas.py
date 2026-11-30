"""Capturas de la plataforma desplegada en Azure → docs/capturas/azure/.

1. Interfaz web de Azure Databricks (Playwright logueado con el usuario temporal): jobs, corrida, grafo del pipeline,
   dashboard publicado, catálogo y linaje, Genie respondiendo en vivo.
2. Evidencia desde la API (mismo generador que Free Edition): jobs, expectations, calidad, benchmarks de Genie.
3. Recursos de Azure del resource group (desde ARM: el portal de Azure exige MFA y no se puede automatizar).

Requiere: DATABRICKS_HOST (+ azure-cli auth), DATABRICKS_WAREHOUSE_ID, CAP_USER/CAP_PASS (databricks_azure.py), RG.
"""

import html
import json
import os
import subprocess
import tempfile
from pathlib import Path

from databricks.sdk import WorkspaceClient

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "capturas" / "azure"
CATALOG = os.getenv("CATALOG", "andes_credito_dev")
DASHBOARD = "AndesCrédito · Cartera y mora"
GENIE_PREGUNTAS = {
    "AndesCrédito · Riesgo": ["¿Cuál es la mora?", "¿Por qué subió la mora en los últimos cuatro meses?"],
    "AndesCrédito · Cobranzas": ["¿Las promesas de pago hacen que los clientes paguen?"],
    "AndesCrédito · DataOps": ["¿Qué falló en las últimas 24 horas?"],
}


def ultima_corrida(w: WorkspaceClient, nombre: str) -> tuple[int, int | None]:
    job = next(j for j in w.jobs.list(name=nombre))
    run = next(iter(w.jobs.list_runs(job_id=job.job_id, completed_only=True)), None)
    return job.job_id, run.run_id if run else None


def targets(w: WorkspaceClient) -> list[dict]:
    wh = os.environ["DATABRICKS_WAREHOUSE_ID"]
    t: list[dict] = [{"name": "30-ui-jobs", "path": "/jobs", "wait": 8000}]
    for nombre, n in [("andes_credito_bootstrap", "31-ui-corrida-bootstrap"), ("andes_credito_hourly", "32-ui-corrida-horaria")]:
        job_id, run_id = ultima_corrida(w, nombre)
        if run_id:
            t.append({"name": n, "path": f"/jobs/{job_id}/runs/{run_id}", "wait": 10000})
    pid = next(p.pipeline_id for p in w.pipelines.list_pipelines() if "andes_credito" in (p.name or ""))
    t.append({"name": "33-ui-pipeline", "path": f"/pipelines/{pid}", "wait": 15000})
    dash = next((d for d in w.lakeview.list() if d.display_name == DASHBOARD), None)
    if dash:
        w.lakeview.publish(dash.dashboard_id, warehouse_id=wh, embed_credentials=True)
        t.append({"name": "34-ui-dashboard", "path": f"/dashboardsv3/{dash.dashboard_id}/published", "wait": 25000})
    t.append({"name": "35-ui-catalogo", "path": f"/explore/data/{CATALOG}/gold", "wait": 10000})
    t.append({"name": "36-ui-linaje", "path": f"/explore/data/{CATALOG}/gold/portfolio_snapshot?activeTab=lineage",
              "wait": 15000})
    spaces = w.api_client.do("GET", "/api/2.0/genie/spaces").get("spaces", [])
    n = 40
    for titulo, preguntas in GENIE_PREGUNTAS.items():
        sid = next((s["space_id"] for s in spaces if s.get("title") == titulo), None)
        for q in preguntas if sid else []:
            t.append({"name": f"{n}-ui-genie", "path": f"/genie/rooms/{sid}", "wait": 8000, "genie": q,
                      "genieWait": 100000})
            n += 1
    t.extend(portal_targets())
    return t


def portal_targets() -> list[dict]:
    """Páginas reales del portal de Azure (el usuario de capturas tiene rol Lector sobre el resource group)."""
    dom, sub, rg = os.getenv("AZURE_DOMAIN"), os.getenv("AZURE_SUBSCRIPTION_ID"), os.getenv("RG")
    if not (dom and sub and rg):
        return []
    base = f"https://portal.azure.com/#@{dom}/resource/subscriptions/{sub}/resourceGroups/{rg}"
    prov = f"{base}/providers"
    paginas = [
        # la primera página del portal absorbe el login (y la campaña de Authenticator): el resource group va al final
        ("51-portal-databricks", f"{prov}/Microsoft.Databricks/workspaces/dbw-andescredito/overview"),
        ("52-portal-eventhubs", f"{prov}/Microsoft.EventHub/namespaces/{os.getenv('EVENTHUBS_NAMESPACE')}/overview"),
        ("53-portal-container-app", f"{prov}/Microsoft.App/containerApps/{os.getenv('APP')}/overview"),
        ("54-portal-storage", f"{prov}/Microsoft.Storage/storageAccounts/{os.getenv('STORAGE_ACCOUNT')}/containersList"),
        ("55-portal-key-vault", f"{prov}/Microsoft.KeyVault/vaults/{os.getenv('KEY_VAULT')}/overview"),
        ("56-portal-access-connector", f"{prov}/Microsoft.Databricks/accessConnectors/ac-andescredito/overview"),
        ("57-portal-iam", f"{base}/users"),
        ("50-portal-resource-group", f"{base}/overview"),
    ]
    return [{"name": n, "url": u, "wait": 20000} for n, u in paginas]


def terraform_captura() -> None:
    """Terminal con la salida REAL de `terraform apply` de esta corrida (paso 3 del workflow)."""
    log = Path(os.getenv("TF_LOG_FILE", "/tmp/tf-apply.log"))
    if not log.exists():
        return
    import re
    guid = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"   # IDs de suscripción: se ocultan
    lineas = [re.sub(guid, "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx", re.sub(r"\x1b\[[0-9;]*m", "", x))
              for x in log.read_text(errors="ignore").splitlines()]
    utiles = [x for x in lineas if re.search(r"(Creating|Creation complete|Plan:|Apply complete|will be created|==>|Still creating)", x)]
    utiles = [x for x in utiles if "Still creating" not in x][-48:]
    # `terraform state list` imprime una dirección por línea, sin espacios (las del apply tienen ": Creating...")
    estado = [x for x in lineas if re.fullmatch(r'(azurerm|random)_[\w.\[\]"-]+', x.strip())][:40]
    if not any("Creation complete" in x for x in utiles):
        utiles = []   # corrida sin cambios (acción capturas): no pisar la captura del apply real
    def bloque(xs):
        return "".join(f"<div>{html.escape(x)}</div>" for x in xs)
    for nombre, titulo, xs in [("37-terraform-apply", "terraform apply (salida real de la corrida)", utiles),
                               ("38-terraform-state", "terraform state list (recursos que maneja Terraform)", estado)]:
        if not xs:
            continue
        doc = f"""<!doctype html><html><head><meta charset='utf-8'><style>
body{{margin:0;background:#eef1f5;padding:28px;font-family:Segoe UI,Arial}}
.win{{max-width:1180px;margin:auto;border-radius:12px;overflow:hidden;box-shadow:0 18px 50px rgba(0,0,0,.25)}}
.top{{background:#2d2f36;color:#cfd3da;padding:10px 16px;font-size:13px}}
.term{{background:#1e1f24;color:#d7dae0;font:12.5px/1.55 Consolas,Menlo,monospace;padding:16px 20px;white-space:pre}}
</style></head><body><div class='win'><div class='top'>● ● ●&nbsp;&nbsp; {titulo}</div>
<div class='term'>{bloque(xs)}</div></div></body></html>"""
        h = OUT / "html" / f"{nombre}.html"
        h.parent.mkdir(parents=True, exist_ok=True)
        h.write_text(doc, encoding="utf-8")


def recursos_azure() -> None:
    rg = os.environ["RG"]
    rows = json.loads(subprocess.run(["az", "resource", "list", "-g", rg, "-o", "json"], check=True,
                                     capture_output=True, text=True).stdout)
    cuerpo = "".join(
        f"<tr><td><b>{html.escape(r['name'])}</b></td><td>{html.escape(r['type'])}</td>"
        f"<td>{html.escape(r.get('location', ''))}</td><td>{html.escape((r.get('sku') or {}).get('name', '') or '')}</td></tr>"
        for r in sorted(rows, key=lambda r: r["type"]))
    doc = f"""<!doctype html><html><head><meta charset='utf-8'><style>
body{{margin:0;background:#eef1f5;font-family:Segoe UI,Helvetica,Arial,sans-serif;padding:28px}}
.win{{max-width:1180px;margin:auto;border-radius:14px;overflow:hidden;box-shadow:0 18px 50px rgba(0,0,0,.18);background:#fff}}
.top{{background:#0f6cbd;color:#fff;padding:14px 22px;font-size:17px;font-weight:600}}.body{{padding:20px 24px}}
table{{border-collapse:collapse;width:100%;font-size:13px}}th{{text-align:left;color:#5b6470;border-bottom:2px solid #e3e7ec;padding:7px}}
td{{border-bottom:1px solid #eef1f5;padding:6px 7px}}.note{{font-size:12px;color:#5b6470;margin-bottom:12px}}</style></head>
<body><div class='win'><div class='top'>Azure · resource group {html.escape(rg)} ({len(rows)} recursos)</div><div class='body'>
<div class='note'>Leído de Azure Resource Manager (<code>az resource list</code>). Todo vive en un solo resource group:
<code>down</code> lo borra entero.</div><table><tr><th>Recurso</th><th>Tipo</th><th>Región</th><th>SKU</th></tr>{cuerpo}
</table></div></div></body></html>"""
    (OUT / "html").mkdir(parents=True, exist_ok=True)
    (OUT / "html" / "39-azure-recursos.html").write_text(doc, encoding="utf-8")


def main() -> None:
    w = WorkspaceClient()
    OUT.mkdir(parents=True, exist_ok=True)
    solo_portal = os.getenv("CAPTURAS_SOLO") == "portal"   # acción `portal`: solo las páginas del portal de Azure
    if solo_portal:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(portal_targets(), f, ensure_ascii=False)
        r = subprocess.run(["node", "scripts/render/databricks_ui.js", f.name, str(OUT)], cwd=ROOT,
                           env={**os.environ, "DBX_HOST": os.environ["DATABRICKS_HOST"]})
        if r.returncode:
            print("::warning::las capturas del portal fallaron (ver log)")
        return
    env = {**os.environ, "EVIDENCE_OUT": str(OUT), "EVIDENCE_LABEL": "workspace Azure Databricks",
           "EVIDENCE_GENIE": str(ROOT / "docs" / "casos" / "genie_respuestas" / "azure"), "EVIDENCE_SIN_NOTAS": "1",
           "EVIDENCE_DATA": str(ROOT / "data" / "azure")}
    subprocess.run(["python", "scripts/render/databricks_evidence.py", "--refresh"], check=True, env=env, cwd=ROOT)
    recursos_azure()
    terraform_captura()
    htmls = sorted(str(p) for p in (OUT / "html").glob("*.html"))
    subprocess.run(["node", "scripts/render/screenshot.js", *htmls], check=True, cwd=ROOT)

    if os.getenv("CAP_USER") and os.getenv("CAP_PASS"):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(targets(w), f, ensure_ascii=False)
        totp_out = Path(tempfile.gettempdir()) / "capturas-totp"
        r = subprocess.run(["node", "scripts/render/databricks_ui.js", f.name, str(OUT)], cwd=ROOT,
                           env={**os.environ, "DBX_HOST": os.environ["DATABRICKS_HOST"], "TOTP_OUT": str(totp_out)})
        if totp_out.exists() and os.getenv("KEY_VAULT"):   # clave de la app de autenticación → Key Vault
            subprocess.run(["az", "keyvault", "secret", "set", "--vault-name", os.environ["KEY_VAULT"],
                            "-n", "capturas-totp", "--file", str(totp_out), "-o", "none"], check=False)
            totp_out.unlink()
        if r.returncode:
            print("::warning::las capturas de la interfaz web fallaron (ver log); quedan las de la API")
    else:
        print("::warning::sin usuario de capturas: solo evidencia desde la API")


if __name__ == "__main__":
    main()
