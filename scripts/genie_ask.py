"""Le hace preguntas a un Genie Agent y muestra la respuesta en texto, el SQL generado y las primeras filas.

    python scripts/genie_ask.py --catalog andes_credito_dev --agent riesgo "¿Por qué subió la mora?" ["otra"...]
    (--json guarda todo en docs/casos/genie_respuestas/<agente>.json)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy_genie import find_space, load_agent  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "casos" / "genie_respuestas"
OUT = Path(os.getenv("GENIE_OUT", OUT))


def ask(w, space_id: str, question: str) -> dict:
    msg = w.genie.start_conversation_and_wait(space_id, question)
    res = {"pregunta": question, "texto": [], "sql": None, "columnas": [], "filas": [], "estado": str(msg.status)}
    for att in msg.attachments or []:
        if att.text and att.text.content:
            res["texto"].append(att.text.content)
        if att.query:
            res["sql"] = att.query.query
            if att.query.description:
                res["texto"].append(att.query.description)
            try:
                q = w.genie.get_message_attachment_query_result(space_id, msg.conversation_id, msg.message_id,
                                                                att.attachment_id)
                sr = q.statement_response
                res["columnas"] = [c.name for c in sr.manifest.schema.columns] if sr and sr.manifest else []
                res["filas"] = (sr.result.data_array or [])[:12] if sr and sr.result else []
            except Exception as exc:  # noqa: BLE001
                res["filas"] = [[f"(sin resultado: {exc})"]]
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--agent", required=True, choices=["riesgo", "cobranzas", "dataops"])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--etiqueta", default="", help="sufijo del archivo json (ej. 'roto')")
    ap.add_argument("preguntas", nargs="+")
    a = ap.parse_args()
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    cfg = load_agent(a.agent, a.catalog)
    space_id = find_space(w, cfg["title"])
    out = []
    for q in a.preguntas:
        r = ask(w, space_id, q)
        out.append(r)
        print(f"\n### {q}\n" + "\n".join(r["texto"]))
        print(f"SQL: {' '.join((r['sql'] or '-').split())}")
        print(f"columnas: {r['columnas']}")
        for f in r["filas"][:6]:
            print("  ", f)
    if a.json:
        OUT.mkdir(parents=True, exist_ok=True)
        name = a.agent + (f"-{a.etiqueta}" if a.etiqueta else "")
        (OUT / f"{name}.json").write_text(json.dumps({"agente": cfg["title"], "fecha": datetime.now(UTC).isoformat(),
                                                      "respuestas": out}, indent=1, ensure_ascii=False))
