"""Genera src/dashboards/directorio.lvdash.json (dashboard AI/BI de Directorio).

Se genera con código para no escribir a mano el JSON (y para revisarlo en PRs).
Las consultas usan nombres de tabla sin catálogo/esquema: el bundle los completa
con dataset_catalog / dataset_schema según el entorno (dev / prod).

    python scripts/build_dashboard.py
"""

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "dashboards" / "directorio.lvdash.json"

PCT = {"type": "number-percent", "decimalPlaces": {"type": "max", "places": 1}}
ARS = {"type": "number-currency", "currencyCode": "ARS", "abbreviation": "compact",
       "decimalPlaces": {"type": "max", "places": 1}}


def lines(sql: str) -> list[str]:
    return [ln + "\n" for ln in sql.strip().splitlines()]


datasets = [
    {
        "name": "ds_kpi",
        "displayName": "KPIs de cartera",
        "queryLines": lines("""
WITH ult AS (SELECT max(snapshot_date) AS d FROM portfolio_snapshot),
hoy AS (
  SELECT sum(outstanding_principal) AS saldo,
         sum(outstanding_principal) FILTER (WHERE dpd > 30) AS saldo_mora,
         count(*) FILTER (WHERE dpd > 30) AS prestamos_mora,
         count(*) AS prestamos
  FROM portfolio_snapshot WHERE snapshot_date = (SELECT d FROM ult)
),
antes AS (
  SELECT sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) AS mora
  FROM portfolio_snapshot WHERE snapshot_date = (SELECT date_sub(d, 120) FROM ult)
)
SELECT hoy.saldo, hoy.saldo_mora, hoy.prestamos, hoy.prestamos_mora,
       hoy.saldo_mora / hoy.saldo AS mora_oficial,
       antes.mora AS mora_hace_4_meses
FROM hoy CROSS JOIN antes
"""),
    },
    {
        "name": "ds_mora",
        "displayName": "Mora por cierre de mes",
        "queryLines": lines("""
SELECT snapshot_date AS fecha, policy_version AS politica, collection_channel AS canal, bank AS banco,
       segment AS segmento, activity AS actividad,
       sum(outstanding_principal) AS saldo,
       coalesce(sum(outstanding_principal) FILTER (WHERE dpd > 30), 0) AS saldo_mora
FROM portfolio_snapshot
WHERE snapshot_date = last_day(snapshot_date)
   OR snapshot_date = (SELECT max(snapshot_date) FROM portfolio_snapshot)
GROUP BY ALL
ORDER BY fecha
"""),
        "columns": [
            {"displayName": "Mora", "description": "Mora oficial: saldo +30 días / saldo total",
             "expression": "SUM(`saldo_mora`) / SUM(`saldo`)"},
        ],
    },
    {
        "name": "ds_cosechas",
        "displayName": "Cosechas",
        "queryLines": lines("""
SELECT cosecha, policy_version AS politica, mob, saldo_mora30, monto_originado
FROM cosechas
WHERE mob BETWEEN 1 AND 12
ORDER BY mob
"""),
        "columns": [
            {"displayName": "Mora 30+ sobre originado", "description": "Saldo +30 días / monto originado",
             "expression": "SUM(`saldo_mora30`) / SUM(`monto_originado`)"},
        ],
    },
    {
        "name": "ds_debitos",
        "displayName": "Débitos rechazados por error del banco",
        "queryLines": lines("""
SELECT date_trunc('MONTH', fecha) AS mes, banco,
       sum(rechazos_error_banco) AS rechazos_error_banco,
       sum(intentos_rechazados) AS intentos_rechazados,
       sum(pagos_aprobados) AS pagos_aprobados
FROM pagos_diarios
WHERE canal = 'DEBITO_AUTOMATICO' OR rechazos_error_banco > 0
GROUP BY ALL
ORDER BY mes
"""),
    },
    {
        "name": "ds_cobranza",
        "displayName": "Priorización de cobranza",
        "queryLines": lines("""
SELECT prioridad, loan_id, cliente, telefono, dpd, bucket, overdue_amount, prob_pago, recupero_esperado,
       tiene_promesa_abierta, ultima_gestion, collection_channel, bank
FROM priorizacion_cobranza
WHERE prioridad <= 200
ORDER BY prioridad
"""),
    },
]


def counter(name, title, field, fmt, x, y):
    return {
        "widget": {
            "name": name,
            "queries": [{"name": "main_query", "query": {
                "datasetName": "ds_kpi", "fields": [{"name": field, "expression": f"`{field}`"}],
                "disaggregated": True}}],
            "spec": {"version": 2, "widgetType": "counter",
                     "encodings": {"value": {"fieldName": field, "displayName": title, "format": fmt}},
                     "frame": {"showTitle": True, "title": title}},
        },
        "position": {"x": x, "y": y, "width": 3, "height": 3},
    }


def text(name, md_lines, y, h=1):
    return {"widget": {"name": name, "multilineTextboxSpec": {"lines": md_lines}},
            "position": {"x": 0, "y": y, "width": 12, "height": h}}


def line_chart(name, title, ds, x_field, x_expr, measure, color, x, y, w=6, h=6, x_type="temporal"):
    fields = [{"name": x_field, "expression": x_expr},
              {"name": f"measure({measure})", "expression": f"MEASURE(`{measure}`)"}]
    enc = {"x": {"fieldName": x_field, "scale": {"type": x_type}, "displayName": x_field},
           "y": {"fieldName": f"measure({measure})", "scale": {"type": "quantitative"}, "displayName": measure,
                 "format": PCT}}
    if color:
        fields.append({"name": color, "expression": f"`{color}`"})
        enc["color"] = {"fieldName": color, "scale": {"type": "categorical"}, "displayName": color}
    return {
        "widget": {
            "name": name,
            "queries": [{"name": "main_query", "query": {"datasetName": ds, "fields": fields,
                                                         "disaggregated": False}}],
            "spec": {"version": 3, "widgetType": "line", "encodings": enc,
                     "frame": {"showTitle": True, "title": title}},
        },
        "position": {"x": x, "y": y, "width": w, "height": h},
    }


layout = [
    text("titulo", ["# AndesCrédito · Cartera y mora\n", "\n",
                    "Mora oficial = saldo de capital con más de 30 días de atraso / saldo de capital total "
                    "(Metric View `gold.mv_cartera`, dueño: Riesgo)."], 0, 2),
    counter("kpi-mora", "Mora oficial (hoy)", "mora_oficial", PCT, 0, 2),
    counter("kpi-mora-antes", "Mora hace 4 meses", "mora_hace_4_meses", PCT, 3, 2),
    counter("kpi-saldo", "Saldo de capital", "saldo", ARS, 6, 2),
    counter("kpi-saldo-mora", "Saldo en mora", "saldo_mora", ARS, 9, 2),
    text("sec-porque", ["## ¿Por qué subió la mora?"], 5),
    line_chart("mora-politica", "Mora por política de originación", "ds_mora", "fecha", "`fecha`", "Mora",
               "politica", 0, 6),
    line_chart("mora-actividad", "Mora por actividad", "ds_mora", "fecha", "`fecha`", "Mora", "actividad", 6, 6),
    line_chart("cosechas", "Cosechas: mora 30+ sobre originado por meses en libros", "ds_cosechas", "mob",
               "`mob`", "Mora 30+ sobre originado", "politica", 0, 12, x_type="quantitative"),
    {
        "widget": {
            "name": "debitos-banco",
            "queries": [{"name": "main_query", "query": {"datasetName": "ds_debitos", "fields": [
                {"name": "mes", "expression": "`mes`"},
                {"name": "sum(rechazos_error_banco)", "expression": "SUM(`rechazos_error_banco`)"},
                {"name": "banco", "expression": "`banco`"}], "disaggregated": False}}],
            "spec": {"version": 3, "widgetType": "bar", "encodings": {
                "x": {"fieldName": "mes", "scale": {"type": "temporal"}, "displayName": "Mes"},
                "y": {"fieldName": "sum(rechazos_error_banco)", "scale": {"type": "quantitative"},
                      "displayName": "Débitos rechazados por error del banco"},
                "color": {"fieldName": "banco", "scale": {"type": "categorical"}, "displayName": "Banco"}},
                "frame": {"showTitle": True, "title": "Débitos rechazados por ERROR_ARCHIVO_DEBITO"}},
        },
        "position": {"x": 6, "y": 12, "width": 6, "height": 6},
    },
    text("sec-cobranza", ["## Cobranza de hoy: a quién llamar primero"], 18),
    {
        "widget": {
            "name": "tabla-cobranza",
            "queries": [{"name": "main_query", "query": {"datasetName": "ds_cobranza", "fields": [
                {"name": c, "expression": f"`{c}`"} for c in
                ["prioridad", "loan_id", "cliente", "telefono", "dpd", "bucket", "overdue_amount", "prob_pago",
                 "recupero_esperado", "tiene_promesa_abierta", "ultima_gestion", "bank"]],
                "disaggregated": True}}],
            "spec": {"version": 2, "widgetType": "table", "encodings": {"columns": [
                {"fieldName": "prioridad", "displayName": "#"},
                {"fieldName": "loan_id", "displayName": "Préstamo"},
                {"fieldName": "cliente", "displayName": "Cliente"},
                {"fieldName": "telefono", "displayName": "Teléfono"},
                {"fieldName": "dpd", "displayName": "Días de atraso"},
                {"fieldName": "bucket", "displayName": "Bucket"},
                {"fieldName": "overdue_amount", "displayName": "Vencido", "format": ARS},
                {"fieldName": "prob_pago", "displayName": "Prob. de pago", "format": PCT},
                {"fieldName": "recupero_esperado", "displayName": "Recupero esperado", "format": ARS},
                {"fieldName": "tiene_promesa_abierta", "displayName": "Promesa vigente"},
                {"fieldName": "ultima_gestion", "displayName": "Última gestión"},
                {"fieldName": "bank", "displayName": "Banco"}]},
                "frame": {"showTitle": True, "title": "Top 200 por recupero esperado"}},
        },
        "position": {"x": 0, "y": 19, "width": 12, "height": 8},
    },
]

dashboard = {
    "datasets": datasets,
    "pages": [{"name": "cartera", "displayName": "Cartera y mora", "pageType": "PAGE_TYPE_CANVAS",
               "layoutVersion": "GRID_V1", "layout": layout}],
    "uiSettings": {"theme": {
        "canvasBackgroundColor": {"light": "#FCFCFC", "dark": "#1F272D"},
        "widgetBackgroundColor": {"light": "#FFFFFF", "dark": "#11171C"},
        "widgetBorderColor": {"light": "#FFFFFF", "dark": "#11171C"},
        "fontColor": {"light": "#11171C", "dark": "#E8ECF0"},
        "selectionColor": {"light": "#2272B4", "dark": "#8ACAFF"},
        "visualizationColors": ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#D55E00", "#56B4E9", "#F0E442"],
        "widgetHeaderAlignment": "LEFT"}},
}

if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"escrito {OUT}")
