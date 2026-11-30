"""Extracción incremental del core de préstamos (Postgres).

Estrategia:
- Por tabla, se leen las filas con ``updated_at > watermark - solapamiento``.
  El solapamiento cubre transacciones que commitean tarde con un updated_at
  anterior al watermark. Los duplicados que genera se resuelven en silver
  (AUTO CDC por clave + secuencia).
- Los borrados físicos (hard delete) no dejan rastro en ``updated_at``. El core
  tiene un trigger que los registra en ``core.deleted_records`` (outbox), que
  leemos por id incremental → eventos ``_op = 'DELETE'`` (incidente #5).
- Cada corrida deja un archivo de control con conteos y sumas por tabla, que el
  job de calidad compara contra silver (conciliación, incidentes #3 y #5).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.rows import dict_row

from andes_credito.landing import LandingWriter, StateStore

log = logging.getLogger(__name__)

OVERLAP = timedelta(minutes=10)


@dataclass(frozen=True)
class TableSpec:
    name: str
    key: str
    control_sum: str | None = None  # columna monetaria a conciliar


TABLES = [
    TableSpec("clients", "client_id"),
    TableSpec("applications", "application_id", "requested_amount"),
    TableSpec("loans", "loan_id", "principal"),
    TableSpec("installments", "installment_id", "total_amount"),
]


def _iter_rows(conn: psycopg.Connection, sql: str, params: tuple) -> Iterator[dict]:
    with conn.cursor(name="extract", row_factory=dict_row) as cur:
        cur.itersize = 20_000
        cur.execute(sql, params)
        yield from cur


def extract_core(dsn: str, landing_root: str, full: bool = False) -> dict:
    writer = LandingWriter(landing_root)
    state_store = StateStore(landing_root, "core_extract")
    state = {} if full else state_store.load()
    run_started = datetime.now(UTC)
    summary: dict = {"run_started": run_started.isoformat(), "tables": {}}

    with psycopg.connect(dsn) as conn:
        conn.execute("SET TIME ZONE 'UTC'")
        for spec in TABLES:
            wm_raw = state.get(spec.name, {}).get("watermark")
            since = datetime.fromisoformat(wm_raw) - OVERLAP if wm_raw else datetime(1970, 1, 1, tzinfo=UTC)
            max_seen = datetime.fromisoformat(wm_raw) if wm_raw else since
            count = 0

            def gen(spec=spec, since=since):
                nonlocal max_seen, count
                sql = f"SELECT * FROM core.{spec.name} WHERE updated_at > %s ORDER BY updated_at"
                for row in _iter_rows(conn, sql, (since,)):
                    count += 1
                    if row["updated_at"] > max_seen:
                        max_seen = row["updated_at"]
                    row["_op"] = "UPSERT"
                    row["_extracted_at"] = run_started
                    yield row

            files = writer.write_jsonl(f"core/{spec.name}", gen(), prefix=spec.name)
            state.setdefault(spec.name, {})["watermark"] = max_seen.isoformat()
            summary["tables"][spec.name] = {"rows": count, "files": len(files)}
            log.info("core.%s: %s filas en %s archivos", spec.name, count, len(files))

        # Borrados físicos (outbox)
        last_id = int(state.get("deleted_records", {}).get("last_id", 0))
        deletes = list(
            _iter_rows(
                conn,
                "SELECT id, table_name, record_id, deleted_at FROM core.deleted_records WHERE id > %s ORDER BY id",
                (last_id,),
            )
        )
        by_table: dict[str, list[dict]] = {}
        for d in deletes:
            last_id = max(last_id, d["id"])
            spec = next(s for s in TABLES if s.name == d["table_name"])
            by_table.setdefault(spec.name, []).append(
                {spec.key: d["record_id"], "updated_at": d["deleted_at"], "_op": "DELETE", "_extracted_at": run_started}
            )
        for table, recs in by_table.items():
            writer.write_jsonl(f"core/{table}", recs, prefix=f"{table}-deletes")
        state["deleted_records"] = {"last_id": last_id}
        summary["deletes"] = {t: len(r) for t, r in by_table.items()}

        # Archivo de control para conciliación (estado completo del core en este momento)
        control: dict = {"extracted_at": run_started, "tables": {}}
        with conn.cursor() as cur:
            for spec in TABLES:
                if spec.control_sum:
                    cur.execute(f"SELECT count(*), coalesce(sum({spec.control_sum}), 0) FROM core.{spec.name}")
                    cnt, total = cur.fetchone()
                    control["tables"][spec.name] = {"count": cnt, "sum_column": spec.control_sum, "sum": total}
                else:
                    cur.execute(f"SELECT count(*) FROM core.{spec.name}")
                    control["tables"][spec.name] = {"count": cur.fetchone()[0]}
            cur.execute("SELECT coalesce(sum(paid_amount), 0) FROM core.installments")
            control["tables"]["installments"]["paid_amount_sum"] = cur.fetchone()[0]
        writer.write_json("core/_control", f"control-{run_started.strftime('%Y%m%dT%H%M%S')}.json", control)

    state_store.save(state)
    summary["state"] = state
    return summary
