"""Job: gestiones de cobranza (API REST con OAuth2 y cursor) → landing/collections.

Secretos: andes-credito/cobranzas-client-id, cobranzas-client-secret, api-base-url
"""

import argparse
import logging
from datetime import UTC, datetime, timedelta

from andes_credito.clients.collections import CollectionsClient
from andes_credito.landing import LandingWriter, StateStore
from andes_credito.runtime import get_secret

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("extract_collections")


def run(landing_root: str, base_url: str, client_id: str, client_secret: str) -> dict:
    store = StateStore(landing_root, "collections_extract")
    state = store.load()
    since = state.get("updated_since")
    if since:  # solapamiento de 10 min: transacciones que commitean tarde. Los duplicados se resuelven en silver.
        since = (datetime.fromisoformat(since.replace("Z", "+00:00")) - timedelta(minutes=10)).isoformat()
    client = CollectionsClient(base_url, client_id, client_secret)
    extracted_at = datetime.now(UTC)
    max_seen = state.get("updated_since")
    rows = []
    for item in client.iter_actions(since):
        item["_extracted_at"] = extracted_at
        rows.append(item)
        if max_seen is None or item["updated_at"] > max_seen:
            max_seen = item["updated_at"]
    # Solo se avanza el watermark si la extracción completa validó contra X-Total-Count
    files = LandingWriter(landing_root).write_jsonl("collections/actions", rows, prefix="actions")
    if max_seen:
        state["updated_since"] = max_seen
    store.save(state)
    return {"rows": len(rows), "files": len(files), "updated_since": state.get("updated_since")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--landing-root", required=True)
    ap.add_argument("--secret-scope", default="andes-credito")
    a = ap.parse_args()
    try:
        base_url = get_secret(a.secret_scope, "api-base-url", "API_URL")
    except Exception as exc:  # Free Edition: la API corre fuera de Databricks y la ingesta se hace desde ahí
        # Nota: en Databricks un SystemExit (incluso 0) marca la tarea como fallida: se usa return.
        log.warning("API de cobranzas no configurada en este entorno (%s): se omite; los archivos llegan a landing "
                    "desde fuera (scripts/upload_landing.py)", exc)
        return
    out = run(
        a.landing_root,
        base_url,
        get_secret(a.secret_scope, "cobranzas-client-id", "COBRANZAS_CLIENT_ID"),
        get_secret(a.secret_scope, "cobranzas-client-secret", "COBRANZAS_CLIENT_SECRET"),
    )
    log.info("resultado: %s", out)


if __name__ == "__main__":
    main()
