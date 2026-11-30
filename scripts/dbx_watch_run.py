"""Sigue una corrida de job de Databricks e imprime el estado de cada tarea hasta que termine.

    python scripts/dbx_watch_run.py <run_id> [--timeout 1800]
"""

import argparse
import time

from databricks.sdk import WorkspaceClient

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id", type=int)
    ap.add_argument("--timeout", type=int, default=1800)
    a = ap.parse_args()
    w = WorkspaceClient()
    t0, last = time.time(), {}
    while True:
        run = w.jobs.get_run(a.run_id)
        latest = {}
        for t in run.tasks or []:  # una corrida reparada trae varios intentos por tarea: quedarse con el último
            if t.task_key not in latest or (t.start_time or 0) >= (latest[t.task_key].start_time or 0):
                latest[t.task_key] = t
        run.tasks = list(latest.values())
        for t in run.tasks or []:
            st = f"{t.state.life_cycle_state.value if t.state and t.state.life_cycle_state else '?'}" \
                 f"/{t.state.result_state.value if t.state and t.state.result_state else '-'}"
            if last.get(t.task_key) != st:
                print(f"[{int(time.time() - t0):4d}s] {t.task_key:24s} {st}", flush=True)
                last[t.task_key] = st
        life = run.state.life_cycle_state.value if run.state and run.state.life_cycle_state else ""
        if life in ("TERMINATED", "SKIPPED", "INTERNAL_ERROR"):
            print("RESULTADO:", run.state.result_state.value if run.state.result_state else life, "-",
                  run.state.state_message or "")
            for t in run.tasks or []:
                if t.state and t.state.result_state and t.state.result_state.value in ("FAILED", "TIMEDOUT", "CANCELED"):
                    try:
                        out = w.jobs.get_run_output(t.run_id)
                        print(f"\n--- {t.task_key}: {out.error}\n{(out.error_trace or '')[-2500:]}")
                    except Exception as exc:  # noqa: BLE001
                        print(f"--- {t.task_key}: (sin salida: {exc})")
            break
        if time.time() - t0 > a.timeout:
            print("timeout del watcher (la corrida sigue)")
            break
        time.sleep(15)
