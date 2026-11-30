"""Crea, consulta o borra el proyecto Neon del core usando la API de Neon (idempotente).

    NEON_API_KEY=... python infra/neon/neon.py up     # crea (o reusa) y escribe PG_DSN en $GITHUB_ENV / stdout
    NEON_API_KEY=... python infra/neon/neon.py down   # borra el proyecto (y con él, todos los datos)

Variables: NEON_PROJECT_NAME (default andes-credito), NEON_REGION (default aws-us-east-1: Virginia, la misma zona que eastus2 de Azure; Neon dejó de ofrecer regiones de Azure).
En GitHub Actions la connection string se enmascara en los logs y se pasa a los pasos siguientes por $GITHUB_ENV.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://console.neon.tech/api/v2"
NAME = os.getenv("NEON_PROJECT_NAME", "andes-credito")
REGION = os.getenv("NEON_REGION", "aws-us-east-1")


def call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {os.environ['NEON_API_KEY']}", "Accept": "application/json",
                 "Content-Type": "application/json"})
    for intento in range(6):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code in (423, 429, 503) and intento < 5:  # 423 = hay una operación en curso
                time.sleep(5 * (intento + 1))
                continue
            raise SystemExit(f"Neon API {method} {path}: {e.code} {e.read().decode()[:300]}") from e
    raise SystemExit("Neon API: sin respuesta")


def find() -> dict | None:
    for p in call("GET", f"/projects?search={NAME}&limit=100").get("projects", []):
        if p["name"] == NAME:
            return p
    return None


def export(dsn: str) -> None:
    if os.getenv("GITHUB_ACTIONS"):
        print(f"::add-mask::{dsn}")
        with open(os.environ["GITHUB_ENV"], "a") as f:
            f.write(f"PG_DSN={dsn}\n")
        print("PG_DSN exportado a los pasos siguientes")
    else:
        print(dsn)


def up() -> None:
    p = find()
    if p is None:
        r = call("POST", "/projects", {"project": {"name": NAME, "region_id": REGION, "pg_version": 16}})
        p = r["project"]
        print(f"proyecto Neon creado: {p['id']} ({REGION})", file=sys.stderr)
        time.sleep(5)
    else:
        print(f"proyecto Neon existente: {p['id']}", file=sys.stderr)
    r = call("GET", f"/projects/{p['id']}/connection_uri?database_name=neondb&role_name=neondb_owner")
    dsn = r["uri"]
    export(dsn if "sslmode" in dsn else dsn + ("&" if "?" in dsn else "?") + "sslmode=require")


def down() -> None:
    p = find()
    if p is None:
        print("no hay proyecto Neon que borrar")
        return
    call("DELETE", f"/projects/{p['id']}")
    print(f"proyecto Neon {p['id']} borrado")


if __name__ == "__main__":
    {"up": up, "down": down}[sys.argv[1] if len(sys.argv) > 1 else "up"]()
