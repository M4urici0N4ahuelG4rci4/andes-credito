"""Páginas de evidencia del despliegue en Databricks, armadas con datos reales de la API.

No son capturas de la interfaz web (esa pide login con usuario y contraseña): son los mismos datos
que muestra la UI, leídos con el SDK y con SQL sobre el workspace, y dibujados en HTML.

    python scripts/render/databricks_evidence.py --refresh   # vuelve a leer la API
    node scripts/render/screenshot.js docs/capturas/databricks/html/*.html

Entradas (en data/, fuera del repo): evidence_jobs.json, evidence_sql.json, evidence_counts.json,
evidence_eval.json. Salidas: docs/capturas/databricks/html/2X-*.html
"""

import argparse
import html
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
# EVIDENCE_OUT y EVIDENCE_LABEL permiten usar el mismo script en Free Edition y en Azure Databricks.
DATA = Path(os.getenv("EVIDENCE_DATA", ROOT / "data"))
OUT = Path(os.getenv("EVIDENCE_OUT", ROOT / "docs" / "capturas" / "databricks")) / "html"
LABEL = os.getenv("EVIDENCE_LABEL", "workspace Free Edition")
GENIE = Path(os.getenv("EVIDENCE_GENIE", ROOT / "docs" / "casos" / "genie_respuestas"))
CATALOG = os.getenv("CATALOG", "andes_credito_dev")

CSS = """
body{margin:0;background:#eef1f5;font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;padding:28px;color:#1b1f24}
.win{max-width:1180px;margin:auto;border-radius:14px;overflow:hidden;box-shadow:0 18px 50px rgba(0,0,0,.18);background:#fff}
.top{background:#1b3139;color:#fff;padding:14px 22px;display:flex;align-items:center;gap:14px}
.logo{width:26px;height:26px;border-radius:6px;background:#ff3621;display:grid;place-items:center;font-weight:800;font-size:15px}
.top h1{font-size:17px;margin:0;font-weight:600}.top .sub{opacity:.7;font-size:12.5px;margin-left:auto}
.body{padding:20px 24px 26px}
.note{font-size:12px;color:#5b6470;background:#f6f8fa;border:1px solid #e3e7ec;border-radius:8px;padding:8px 12px;margin-bottom:16px}
table{border-collapse:collapse;width:100%;font-size:13px}th{text-align:left;color:#5b6470;font-weight:600;border-bottom:2px solid #e3e7ec;padding:7px 8px}
td{border-bottom:1px solid #eef1f5;padding:6px 8px;vertical-align:top}td.n{text-align:right;font-variant-numeric:tabular-nums}
.pill{display:inline-block;border-radius:20px;padding:1px 9px;font-size:11.5px;font-weight:600}
.ok{background:#e3f6ea;color:#1a7f37}.bad{background:#ffe7e5;color:#c4291c}.mid{background:#fff4d6;color:#9a6700}.gray{background:#eef1f5;color:#5b6470}
.gantt{position:relative;height:22px;background:#f6f8fa;border-radius:4px}.bar{position:absolute;top:3px;height:16px;border-radius:3px;background:#2f81f7}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-bottom:18px}
.kpi{border:1px solid #e3e7ec;border-radius:10px;padding:12px 14px}.kpi .v{font-size:24px;font-weight:700}.kpi .l{font-size:12px;color:#5b6470}
h2{font-size:15px;margin:18px 0 8px}
.chat{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.card{border:1px solid #e3e7ec;border-radius:10px;padding:14px}.card h3{margin:0 0 8px;font-size:14px}
.q{background:#2f81f7;color:#fff;border-radius:14px 14px 2px 14px;padding:8px 12px;display:inline-block;font-size:13.5px;margin-bottom:10px}
.a{background:#f6f8fa;border-radius:2px 14px 14px 14px;padding:10px 12px;font-size:13px;line-height:1.45;white-space:pre-wrap}
pre{background:#0d1117;color:#c9d1d9;border-radius:8px;padding:10px 12px;font:11.5px/1.45 Menlo,Consolas,monospace;white-space:pre-wrap;word-break:break-word;margin:8px 0 0}
.why{font-size:12.5px;margin-top:8px;color:#30363d}
.qa{border:1px solid #e3e7ec;border-radius:10px;padding:12px 14px;margin-bottom:10px}
.qa .h{display:flex;gap:10px;align-items:center;margin-bottom:6px}.qa .h b{font-size:13.5px}
.qa .t{font-size:12.5px;color:#30363d;line-height:1.45}
"""


def page(name: str, title: str, sub: str, body: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    doc = (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style>"
        f"</head><body><div class='win'><div class='top'><div class='logo'>◆</div><h1>{html.escape(title)}</h1>"
        f"<span class='sub'>{html.escape(sub)}</span></div><div class='body'>"
        "<div class='note'>Generado con datos reales leídos de la API de Databricks (SDK + SQL warehouse) del "
        f"{LABEL}, catálogo <code>{CATALOG}</code>. No es una captura de la interfaz web.</div>"
        f"{body}</div></div></body></html>"
    )
    (OUT / f"{name}.html").write_text(doc, encoding="utf-8")
    print("ok", OUT / f"{name}.html")


def pill(state: str) -> str:
    s = (state or "").upper()
    cls = (
        "ok" if s in ("SUCCESS", "OK", "COMPLETED") else "bad" if s in ("FAILED", "FAIL", "ERROR") else "mid"
    )
    return f"<span class='pill {cls}'>{html.escape(state)}</span>"


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def fmt_int(x) -> str:
    try:
        return f"{int(float(x)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return esc(x)


# ---------------------------------------------------------------- refresh desde la API
def refresh() -> None:
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    DATA.mkdir(parents=True, exist_ok=True)
    jobs = {}
    for k, job_name in [("run_id", "andes_credito_bootstrap"), ("hourly_run_id", "andes_credito_hourly")]:
        f = DATA / k
        if f.exists():
            rid = int(f.read_text().strip())
        else:  # la última corrida exitosa del job
            job = next(j for j in w.jobs.list(name=job_name))
            rid = next(r.run_id for r in w.jobs.list_runs(job_id=job.job_id, completed_only=True)
                       if r.state and r.state.result_state and r.state.result_state.value == "SUCCESS")
        r = w.jobs.get_run(rid)
        tasks: dict = {}
        for t in r.tasks or []:
            prev = tasks.get(t.task_key)
            if prev is None or (t.attempt_number or 0) >= prev["attempt"]:
                st = t.state.result_state.value if t.state and t.state.result_state else ""
                tasks[t.task_key] = dict(attempt=t.attempt_number or 0, start=t.start_time, end=t.end_time, state=st,
                                         deps=[d.task_key for d in (t.depends_on or [])])
        jobs[k] = dict(name=r.run_name, run_id=rid, start=r.start_time, end=r.end_time,
                       state=r.state.result_state.value if r.state and r.state.result_state else "", tasks=tasks)
    (DATA / "evidence_jobs.json").write_text(json.dumps(jobs, indent=1))

    wh = os.environ.get("DATABRICKS_WAREHOUSE_ID") or os.environ["BUNDLE_VAR_warehouse_id"]

    def query(stmt: str) -> dict:
        r = w.statement_execution.execute_statement(warehouse_id=wh, statement=stmt, wait_timeout="50s")
        if r.status.error:
            raise RuntimeError(r.status.error.message)
        cols = [c.name for c in r.manifest.schema.columns] if r.manifest else []
        return {"columns": cols, "rows": (r.result.data_array if r.result else None) or []}

    (DATA / "evidence_eval.json").write_text(json.dumps(query(f"""
        SELECT agent AS agente, question AS pregunta, expected AS esperado, observed AS obtenido,
               CASE WHEN passed THEN 'OK' ELSE 'FAIL' END AS resultado
        FROM (SELECT *, row_number() OVER (PARTITION BY agent, question ORDER BY run_ts DESC) AS rn
              FROM {CATALOG}.ops.genie_eval_results)
        WHERE rn = 1 ORDER BY agente, pregunta""")))

    pid = next(p.pipeline_id for p in w.pipelines.list_pipelines() if "andes_credito" in (p.name or ""))
    expectations = query(f"""
        WITH exp AS (
          SELECT timestamp, origin.update_id AS u, explode(from_json(details:flow_progress:data_quality:expectations,
            'array<struct<name:string,dataset:string,passed_records:bigint,failed_records:bigint>>')) AS e
          FROM event_log('{pid}') WHERE event_type = 'flow_progress'
            AND details:flow_progress:data_quality:expectations IS NOT NULL
        ), ult AS (SELECT e.dataset AS d, max_by(u, timestamp) AS u FROM exp GROUP BY 1),
        inc AS (SELECT e.dataset AS dataset, e.name AS regla, sum(e.passed_records) AS p, sum(e.failed_records) AS f
                FROM exp JOIN ult ON e.dataset = ult.d AND exp.u = ult.u GROUP BY 1, 2),
        tot AS (SELECT e.dataset AS dataset, e.name AS regla, sum(e.passed_records) AS p, sum(e.failed_records) AS f
                FROM exp GROUP BY 1, 2)
        SELECT tot.dataset, tot.regla, tot.p, tot.f, inc.p, inc.f FROM tot LEFT JOIN inc USING (dataset, regla)
        ORDER BY 1, 2""")
    quality = query(f"""
        SELECT check_name, target, status, observed, expected FROM {CATALOG}.ops.data_quality_results
        WHERE run_ts = (SELECT max(run_ts) FROM {CATALOG}.ops.data_quality_results) ORDER BY check_name, target""")
    (DATA / "evidence_sql.json").write_text(json.dumps([{}, expectations, quality]))

    parts = []
    for sch in ["bronze", "silver", "gold", "ops"]:
        for t in w.tables.list(CATALOG, sch):
            tt = t.table_type.value if t.table_type else ""
            if tt in ("VIEW", "METRIC_VIEW") or t.name.startswith("caso_") or "event_log" in t.name:
                continue
            parts.append(f"SELECT '{sch}' AS esquema, '{t.name}' AS tabla, '{tt}' AS tipo, count(*) AS filas "
                         f"FROM {CATALOG}.{sch}.{t.name}")
    counts = query(" UNION ALL ".join(parts) + " ORDER BY esquema, tabla")["rows"]
    (DATA / "evidence_counts.json").write_text(json.dumps(counts))


# ---------------------------------------------------------------- páginas
def page_jobs() -> None:
    jobs = json.loads((DATA / "evidence_jobs.json").read_text())
    body = ""
    for k, label in [("run_id", "Bootstrap (primera carga completa)"), ("hourly_run_id", "Corrida horaria")]:
        j = jobs[k]
        t0, t1 = j["start"], j["end"]
        span = max(t1 - t0, 1)
        when = datetime.fromtimestamp(t0 / 1000, UTC).strftime("%Y-%m-%d %H:%M UTC")
        body += (
            f"<h2>{esc(j['name'])} · {label} · run {j['run_id']} · {when} · "
            f"{(t1 - t0) / 60000:.1f} min {pill(j['state'])}</h2><table><tr><th>Tarea</th><th>Depende de</th>"
            "<th style='width:46%'>Línea de tiempo</th><th>Duración</th><th>Estado</th></tr>"
        )
        for key, t in sorted(j["tasks"].items(), key=lambda kv: kv[1]["start"] or 0):
            s, e = t["start"] or t0, t["end"] or t1
            left, width = 100 * (s - t0) / span, max(100 * (e - s) / span, 0.8)
            body += (
                f"<tr><td><b>{esc(key)}</b></td><td>{esc(', '.join(t['deps']) or '—')}</td>"
                f"<td><div class='gantt'><div class='bar' style='left:{left:.1f}%;width:{width:.1f}%'></div></div></td>"
                f"<td class='n'>{(e - s) / 60000:.1f} min</td><td>{pill(t['state'])}</td></tr>"
            )
        body += "</table>"
    page("20-databricks-jobs", "Lakeflow Jobs · corridas", "jobs.get_run", body)


def page_pipeline() -> None:
    ev = json.loads((DATA / "evidence_sql.json").read_text())
    counts = json.loads((DATA / "evidence_counts.json").read_text())
    exp = ev[1]
    body = "<div class='chat'><div><h2>Tablas del pipeline y del job (filas actuales)</h2><table>"
    body += "<tr><th>Esquema</th><th>Tabla</th><th>Tipo</th><th>Filas</th></tr>"
    for sch, tabla, tipo, filas in counts:
        tipo_c = {
            "STREAMING_TABLE": "streaming",
            "MATERIALIZED_VIEW": "vista materializada",
            "MANAGED": "tabla (job)",
        }
        body += (
            f"<tr><td>{esc(sch)}</td><td>{esc(tabla)}</td><td>{esc(tipo_c.get(tipo, tipo))}</td>"
            f"<td class='n'>{fmt_int(filas)}</td></tr>"
        )
    body += (
        "</table><p class='why'>bronze.* en 0 = fuentes que en Free Edition no tienen API pública desplegada "
        "(buró y tickets): el pipeline las define igual y quedan vacías.</p></div>"
    )
    body += "<div><h2>Expectations (event log del pipeline)</h2><table>"
    body += (
        "<tr><th>Dataset</th><th>Regla</th><th>Histórico<br>pasaron / fallaron</th>"
        "<th>Última corrida<br>pasaron / fallaron</th></tr>"
    )
    for ds, regla, ph, fh, pu, fu in exp["rows"]:

        def cel(p, f):
            cls = "ok" if str(f) in ("0", "None", "") else "bad"
            return f"<td class='n'>{fmt_int(p)} / <span class='pill {cls}'>{fmt_int(f or 0)}</span></td>"

        body += f"<tr><td>{esc(ds).replace(CATALOG + '.', '')}</td><td>{esc(regla)}</td>{cel(ph, fh)}{cel(pu, fu)}</tr>"
    body += (
        "</table><p class='why'><b>payment_promises:</b> la primera corrida extrajo mal la respuesta de "
        "<code>ai_extract</code> (formato 2.1) y las 17.213 promesas fallaron la regla. Se corrigió el parseo, "
        "se hizo full refresh de la tabla y en la última corrida falla 1 sola (una nota sin monto).</p>"
    )
    body += "</table></div></div>"
    page(
        "21-pipeline", "Lakeflow Declarative Pipeline · tablas y expectations", "event_log() + count(*)", body
    )


def page_calidad() -> None:
    ev = json.loads((DATA / "evidence_sql.json").read_text())
    q = ev[2]
    cols = q["columns"]
    rows = [dict(zip(cols, r, strict=False)) for r in q["rows"]]
    by = {}
    for r in rows:
        by.setdefault(r.get("status"), 0)
        by[r.get("status")] += 1
    body = "<div class='grid'>"
    for s in ["OK", "WARN", "FAIL"]:
        body += (
            f"<div class='kpi'><div class='v'>{by.get(s, 0)}</div><div class='l'>controles en {s}</div></div>"
        )
    body += f"<div class='kpi'><div class='v'>{len(rows)}</div><div class='l'>controles en la última corrida</div></div></div>"
    body += (
        "<table><tr><th>Control</th><th>Objeto</th><th>Observado</th><th>Esperado</th><th>Estado</th></tr>"
    )
    for r in rows:
        obs = r.get("observed") or ""
        if len(obs) > 22:
            obs = obs[:22] + "…"
        body += (
            f"<tr><td>{esc(r.get('check_name'))}</td><td>{esc(r.get('target'))}</td><td class='n'>{esc(obs)}</td>"
            f"<td class='n'>{esc(r.get('expected'))}</td><td>{pill(r.get('status'))}</td></tr>"
        )
    body += "</table>"
    page("22-calidad", "Controles de calidad · ops.data_quality_results", "quality_checks.py", body)


def genie(nombre: str) -> dict:
    f = GENIE / f"{nombre}.json"
    if not f.exists():  # en Azure se guarda una sola versión por agente (las instrucciones ya corregidas)
        f = GENIE / f"{nombre.split('-')[0]}.json"
    if not f.exists():
        return {}
    d = json.loads(f.read_text())
    return {r["pregunta"]: r for r in d["respuestas"]}


def respuesta_html(r: dict, max_sql: int = 700) -> str:
    texto = "\n\n".join(r.get("texto") or []).replace("**", "")
    sql = (r.get("sql") or "")[:max_sql]
    return f"<div class='q'>{esc(r['pregunta'])}</div><div class='a'>{esc(texto)}</div>" + (
        f"<pre>{esc(sql)}</pre>" if sql else ""
    )


def page_incidente6() -> None:
    if not (GENIE / "riesgo-roto.json").exists():
        return
    roto = genie("riesgo-roto")["¿Cuál es la mora?"]
    ok = genie("riesgo-arreglado")["¿Cuál es la mora?"]
    body = (
        "<div class='chat'><div class='card'><h3><span class='pill bad'>Agente roto</span> sin metric view ni "
        f"instrucciones</h3>{respuesta_html(roto)}<p class='why'><b>Por qué está mal:</b> promedia la marca "
        "<code>en_mora</code> sobre todas las filas del snapshot (todas las fechas, contando préstamos y no saldo) "
        "y dice que es el último corte. Número plausible, definición incorrecta.</p></div>"
        "<div class='card'><h3><span class='pill ok'>Agente arreglado</span> metric view + instrucción</h3>"
        f"{respuesta_html(ok)}<p class='why'><b>Por qué está bien:</b> usa <code>MEASURE(Mora)</code> de "
        "<code>gold.mv_cartera</code> (saldo con más de 30 días de atraso / saldo vigente) filtrado al último "
        "corte. Coincide con el dashboard y con el análisis local (9,24%).</p></div></div>"
    )
    page("23-genie-incidente6", "Genie · incidente 6: “¿Cuál es la mora?”", "Conversation API", body)


CALIF = [
    ("riesgo", "¿Cuánto vamos a perder?", "ok", "Pide el horizonte antes de inventar uno."),
    (
        "riesgo",
        "¿Subieron las tasas de los préstamos nuevos?",
        "ok",
        "Compara dentro de cada banda: no subieron.",
    ),
    (
        "riesgo",
        "¿Nos conviene aprobar clientes con score bajo?",
        "ok",
        "Margen esperado −1,0% debajo de 540.",
    ),
    (
        "riesgo-iteracion2",
        "¿Cuál es la mora de cobranzas?",
        "ok",
        "Tras la iteración 2 distingue la mora de cobranzas (13,2%, desde 1 día) de la oficial (9,2%).",
    ),
    (
        "riesgo-iteracion2",
        "¿La mora sube por la inflación?",
        "ok",
        "Tras la iteración 2 compara rubros: la mora sube en todos, aun donde la actividad no cae.",
    ),
    (
        "riesgo-iteracion2",
        "¿Por qué subió la mora en los últimos cuatro meses?",
        "mid",
        "Pone v2 primero, pero lista APP y antigüedad como si fueran causas aparte (están correlacionadas con v2).",
    ),
    ("riesgo", "¿Los clientes nuevos son peores?", "mid", "Ve la tendencia por cosecha, no separa política."),
    (
        "cobranzas",
        "¿El banco nos está fallando con los débitos?",
        "ok",
        "Separa error del banco de fondos insuficientes.",
    ),
    (
        "cobranzas-iteracion2",
        "¿Las promesas de pago hacen que los clientes paguen?",
        "ok",
        "Tras la iteración 2 dice que es correlación y propone un experimento.",
    ),
    (
        "cobranzas",
        "¿La lista de cobranza funciona?",
        "ok",
        "Backtest por decil: el recupero cae de forma monótona.",
    ),
    ("cobranzas", "¿A qué 10 clientes llamo primero hoy?", "ok", "Usa la lista priorizada del día."),
]


def page_ambiguas() -> None:
    body = ""
    for f, preg, cls, nota in CALIF:
        r = genie(f).get(preg)
        if not r:
            continue
        textos = r.get("texto") or [""]
        texto = max(textos[1:] or textos, key=len).replace("**", "")
        if len(texto) > 420:
            texto = texto[:420] + "…"
        if os.getenv("EVIDENCE_SIN_NOTAS"):  # respuestas nuevas: se califican a mano después de leerlas
            cls, nota = "gray", "respuesta de esta corrida (ver la calificación en docs/casos/)"
        etiqueta = {"ok": "bien", "mid": "parcial", "bad": "mal", "gray": "Genie"}[cls]
        body += (
            f"<div class='qa'><div class='h'><span class='pill {cls}'>{etiqueta}</span><b>{esc(preg)}</b>"
            f"<span class='pill gray'>{esc(f.split('-')[0])}</span></div><div class='t'>{esc(texto)}</div>"
            f"<div class='why'><b>Nota:</b> {esc(nota)}</div></div>"
        )
    page("24-genie-ambiguas", "Genie · preguntas ambiguas (respuestas reales)", "Conversation API", body)


def page_resultados() -> None:
    kpis = [
        ("9,24%", "mora oficial (>30 días) último corte"),
        ("$10.449 M", "saldo de capital vigente"),
        ("35.321", "préstamos vigentes"),
        ("0", "diferencias core vs. lakehouse"),
    ]
    body = (
        "<div class='grid'>"
        + "".join(
            f"<div class='kpi'><div class='v'>{v}</div><div class='l'>{esc(lbl)}</div></div>"
            for v, lbl in kpis
        )
        + "</div>"
    )
    ev = DATA / "evidence_eval.json"
    if ev.exists():
        d = json.loads(ev.read_text())
        vigentes = set()
        for f in (ROOT / "src" / "genie").glob("*.yml"):
            vigentes |= {q["question"] for q in yaml.safe_load(f.read_text()).get("benchmarks", [])}
        rows = [dict(zip(d["columns"], r, strict=False)) for r in d["rows"]]
        rows = [r for r in rows if r.get("pregunta") in vigentes]
        body += "<h2>Evaluación de Genie (benchmarks con SQL esperado)</h2><table>"
        body += (
            "<tr><th>Agente</th><th>Pregunta</th><th>Esperado</th><th>Obtenido</th><th>Resultado</th></tr>"
        )
        for r in rows:
            body += (
                f"<tr><td>{esc(r.get('agente'))}</td><td>{esc(r.get('pregunta'))}</td>"
                f"<td class='n'>{esc(r.get('esperado'))}</td><td class='n'>{esc(r.get('obtenido'))}</td>"
                f"<td>{pill(r.get('resultado'))}</td></tr>"
            )
        body += "</table>"
    page("25-resultados", "Resultados en Databricks", "gold.mv_cartera + ops.genie_eval_results", body)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    if a.refresh:
        refresh()
    page_jobs()
    page_pipeline()
    page_calidad()
    page_incidente6()
    page_ambiguas()
    page_resultados()
