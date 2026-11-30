"""Diagnóstico de la última corrida en Databricks: imprime en el log de GitHub los errores reales.

Cuando una tarea de tipo pipeline falla, el job solo dice "mirá el pipeline". Este script va a buscar:
- las tareas fallidas de la última corrida de cada job (con su mensaje de error y salida);
- los eventos de nivel ERROR / WARN del pipeline (event log): ahí está el error de cada tabla.

    python scripts/plataforma/diagnostico.py
"""

from databricks.sdk import WorkspaceClient


def main() -> None:
    w = WorkspaceClient()
    for nombre in ["andes_credito_bootstrap", "andes_credito_hourly"]:
        job = next(iter(w.jobs.list(name=nombre)), None)
        run = next(iter(w.jobs.list_runs(job_id=job.job_id, limit=1)), None) if job else None
        if not run:
            continue
        run = w.jobs.get_run(run.run_id)
        print(f"\n=== {nombre} · run {run.run_id} · {run.state.result_state if run.state else ''}")
        for t in run.tasks or []:
            estado = t.state.result_state.value if t.state and t.state.result_state else ""
            print(f"  - {t.task_key}: {estado}")
            if estado not in ("SUCCESS", ""):
                try:
                    out = w.jobs.get_run_output(t.run_id)
                    if out.error:
                        print(f"    error: {out.error[:1500]}")
                    if out.error_trace:
                        print(f"    trace (final): {out.error_trace[-1200:]}")
                except Exception as exc:  # noqa: BLE001
                    print(f"    (sin salida: {str(exc)[:200]})")

    for p in w.pipelines.list_pipelines():
        if "andes_credito" not in (p.name or ""):
            continue
        print(f"\n=== pipeline {p.name} ({p.pipeline_id}) · estado {p.state}")
        # Solo la última actualización del pipeline (las anteriores ya se diagnosticaron)
        ultima = None
        n = 0
        for ev in w.pipelines.list_pipeline_events(p.pipeline_id, max_results=250,
                                                   order_by=["timestamp desc"]):
            upd = ev.origin.update_id if ev.origin else None
            if ultima is None:
                ultima = upd
                print(f"  última actualización: {ultima}")
            if upd != ultima:
                break
            nivel = ev.level.value if ev.level else ""
            if nivel not in ("ERROR", "WARN"):
                continue
            origen = ev.origin.flow_name if ev.origin and ev.origin.flow_name else ""
            print(f"  [{nivel}] {ev.timestamp} {origen}: {(ev.message or '')[:400]}")
            if ev.error and ev.error.exceptions:
                for exc in ev.error.exceptions[:2]:
                    print(f"      {exc.class_name}: {(exc.message or '').splitlines()[0][:600]}")
            n += 1
            if n >= 12:
                break


if __name__ == "__main__":
    main()
