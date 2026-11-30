"""Helpers de Postgres para el simulador."""

from __future__ import annotations

from pathlib import Path

import psycopg

SCHEMA_SQL = Path(__file__).resolve().parents[1] / "infra" / "postgres" / "01_schema.sql"

COLUMNS = {
    "core.clients": ["client_id", "dni", "full_name", "email", "phone", "birth_date", "province", "segment", "activity",
                     "created_at", "updated_at"],
    "core.applications": ["application_id", "client_id", "requested_amount", "term_months", "origin_channel",
                          "policy_version", "bureau_score", "decision", "rejection_reason", "created_at", "updated_at"],
    "core.loans": ["loan_id", "application_id", "client_id", "principal", "annual_rate", "term_months", "disbursed_at",
                   "status", "collection_channel", "bank", "created_at", "updated_at"],
    "core.installments": ["installment_id", "loan_id", "installment_number", "due_date", "principal_amount",
                          "interest_amount", "total_amount", "paid_amount", "status", "paid_at", "updated_at"],
    "sim.payment_plan": ["installment_id", "loan_id", "client_id", "amount", "due_date", "channel", "bank", "attempt_ts",
                         "attempt_reason", "planned_ts", "pay_channel", "reverse_ts", "attempt_done", "pay_done",
                         "reverse_done"],
    "cobranzas.actions": ["action_id", "loan_id", "client_id", "collector_id", "action_ts", "channel", "result", "notes",
                          "updated_at"],
}


def apply_schema(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA_SQL.read_text(encoding="utf-8"))


def copy_rows(conn: psycopg.Connection, table: str, rows: list[dict]) -> int:
    """COPY masivo. Los triggers de updated_at solo corren en UPDATE, así que se respetan los timestamps."""
    cols = COLUMNS[table]
    with conn.cursor() as cur, cur.copy(f"COPY {table} ({', '.join(cols)}) FROM STDIN") as cp:
        for r in rows:
            cp.write_row([r.get(c) for c in cols])
    return len(rows)


def get_state(conn: psycopg.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM sim.state WHERE key = %s", (key,)).fetchone()
    return row[0] if row else default


def set_state(conn: psycopg.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO sim.state (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, value),
    )
