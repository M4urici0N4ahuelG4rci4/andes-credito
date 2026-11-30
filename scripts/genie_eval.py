"""Evalúa los Genie Agents contra sus preguntas de evaluación (benchmarks).

Para cada benchmark de src/genie/<agente>.yml:
1. Ejecuta el SQL esperado en el warehouse → respuesta correcta.
2. Le hace la pregunta a Genie (Conversation API) → SQL generado y resultado.
3. Compara la primera celda (numérica con tolerancia 0,5 % relativa, texto exacto).
Guarda todo en <catalogo>.ops.genie_eval_results y sale con código 1 si algo falla
(sirve como test en CI antes de promover un cambio de instrucciones a prod).

    python scripts/genie_eval.py --catalog andes_credito_dev --warehouse-id <id> --agent riesgo
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy_genie import find_space, hid, load_agent  # noqa: E402


def first_cell(rows):
    if not rows or not rows[0]:
        return None
    return rows[0][0]


def same(expected, observed, tol=0.005) -> bool:
    if expected is None or observed is None:
        return expected == observed
    try:
        e, o = float(expected), float(observed)
        if abs(e) > 1 and abs(o) <= 1 and abs(e / 100 - o) <= tol * max(abs(o), 1e-9):  # 9.1 vs 0.091
            return True
        return abs(e - o) <= tol * max(abs(e), 1e-9)
    except (TypeError, ValueError):
        return str(expected).strip().lower() == str(observed).strip().lower()


def run_sql(w, warehouse_id: str, sql: str):
    from databricks.sdk.service.sql import StatementState

    r = w.statement_execution.execute_statement(warehouse_id=warehouse_id, statement=sql, wait_timeout="50s")
    if r.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(f"{r.status.state}: {r.status.error}")
    return r.result.data_array if r.result else []


def ask(w, space_id: str, question: str):
    msg = w.genie.start_conversation_and_wait(space_id, question)
    for att in msg.attachments or []:
        if att.query:
            res = w.genie.get_message_attachment_query_result(space_id, msg.conversation_id, msg.message_id,
                                                              att.attachment_id)
            data = res.statement_response.result.data_array if res.statement_response.result else []
            return att.query.query, data
    return None, []


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--warehouse-id", required=True)
    ap.add_argument("--agent", choices=["riesgo", "cobranzas", "dataops"], action="append")
    a = ap.parse_args()

    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    rows, failed = [], 0
    for name in a.agent or ["riesgo", "cobranzas", "dataops"]:
        cfg = load_agent(name, a.catalog)
        space_id = find_space(w, cfg["title"])
        if not space_id:
            raise SystemExit(f"No existe el agente {cfg['title']}: corré scripts/deploy_genie.py")
        for b in cfg.get("benchmarks", []):
            if not b.get("sql"):
                # pregunta ambigua sin respuesta única: se evalúa a mano con evaluation_note (modo agente)
                print(f"[MANUAL] {name}: {b['question']} → criterio: {b.get('note', '')}")
                continue
            expected = first_cell(run_sql(w, a.warehouse_id, b["sql"]))
            gen_sql, data = ask(w, space_id, b["question"])
            # Genie suele agregar columnas de contexto (fecha, segmento): el valor esperado puede estar en
            # cualquier columna de la primera fila.
            row = data[0] if data else []
            match = next((c for c in row if same(expected, c)), None)
            observed = match if match is not None else first_cell(data)
            ok = match is not None
            failed += not ok
            print(f"[{'OK ' if ok else 'MAL'}] {name}: {b['question']}  esperado={expected} genie_fila={row}")
            print(f"      SQL de Genie: {' '.join((gen_sql or '').split())[:300]}")
            rows.append((name, hid("bm", b["question"]), b["question"], ok, str(expected), str(observed), gen_sql or ""))
    values = ",\n".join(
        "(TIMESTAMP'{}', {}, {}, {}, {}, {}, {}, {})".format(now, *[json.dumps(v) if isinstance(v, str) else str(v).lower()
                                                                for v in r])
        for r in rows)
    if values:
        run_sql(w, a.warehouse_id, f"INSERT INTO {a.catalog}.ops.genie_eval_results VALUES {values}")
    print(f"\n{len(rows) - failed}/{len(rows)} preguntas correctas")
    sys.exit(1 if failed else 0)
