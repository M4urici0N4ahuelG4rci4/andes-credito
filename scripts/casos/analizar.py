"""Resuelve los 8 casos de negocio con Spark local sobre los datos simulados.

1. Arma el lakehouse local (scripts/local_lakehouse.py: silver, dim, snapshot a cada cierre, macro real).
2. Crea las vistas de src/sql/gold/views.sql (roll_rates, cosechas) y src/sql/gold/casos.sql.
3. Calcula cada caso y guarda resultados en docs/casos/resultados.json y gráficos en docs/casos/img/.

    python scripts/casos/analizar.py
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from local_lakehouse import build, month_ends, snapshot  # noqa: E402

from andes_credito import sqlfile  # noqa: E402

OUT = ROOT / "docs" / "casos"
IMG = OUT / "img"
BLUE, RED, GRAY, AMBER, TEAL, VIOLET = "#1971c2", "#e03131", "#868e96", "#f08c00", "#099268", "#6741d9"


def pct(x, d=1):
    return None if x is None else round(float(x) * 100, d)


def plt_setup():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    if any("Inter" in f.name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = "Inter"
    plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.alpha": 0.25,
                         "axes.titleweight": "bold", "axes.titlesize": 14, "axes.titlelocation": "left",
                         "figure.dpi": 150})
    return plt


def views(spark):
    params = {"catalog": "spark_catalog"}
    for stmt in sqlfile.load(ROOT / "src/sql/gold/views.sql", params):
        if "gold.roll_rates" in stmt.split("AS", 1)[0] or "gold.cosechas" in stmt.split("AS", 1)[0]:
            spark.sql(stmt)
    for stmt in sqlfile.load(ROOT / "src/sql/gold/casos.sql", params):
        spark.sql(stmt)


def caso1(spark, plt, R):
    df = spark.sql("SELECT * FROM gold.caso_mora_descomposicion").toPandas()
    for c in df.columns[2:]:
        df[c] = df[c].astype(float)
    fechas = spark.sql("SELECT max(snapshot_date) t1, last_day(add_months(max(snapshot_date), -4)) t0 "
                       "FROM gold.portfolio_snapshot").first()
    tot = spark.sql(f"""SELECT snapshot_date, sum(outstanding_principal) FILTER (WHERE dpd > 30) / sum(outstanding_principal) m
                        FROM gold.portfolio_snapshot WHERE snapshot_date IN (DATE'{fechas.t0}', DATE'{fechas.t1}')
                        GROUP BY 1 ORDER BY 1""").collect()
    res = {"t0": str(fechas.t0), "t1": str(fechas.t1), "mora_t0": pct(tot[0].m, 2), "mora_t1": pct(tot[1].m, 2),
           "dimensiones": {}}
    for dim, g in df.groupby("dimension"):
        res["dimensiones"][dim] = {
            "efecto_mezcla_pp": round(g.efecto_mezcla.sum() * 100, 2),
            "efecto_tasa_pp": round(g.efecto_tasa.sum() * 100, 2),
            "segmentos": [{"segmento": r.segmento, "part_t0": pct(r.participacion_t0), "part_t1": pct(r.participacion_t1),
                           "mora_t0": pct(r.mora_t0), "mora_t1": pct(r.mora_t1), "aporte_pp": round(r.aporte_total * 100, 2)}
                          for r in g.sort_values("aporte_total", ascending=False).itertuples()],
        }
    R["caso1"] = res
    # gráfico: aporte por segmento en las dimensiones principales
    dims = ["politica", "canal_y_banco", "actividad", "canal_originacion", "plazo", "antiguedad"]
    fig, axes = plt.subplots(2, 3, figsize=(17, 9.5))
    for ax, dim in zip(axes.flat, dims, strict=True):
        g = df[df.dimension == dim].sort_values("aporte_total")
        g = g[g.aporte_total.abs() > 0.0002].tail(8)
        ax.barh(g.segmento, g.efecto_tasa * 100, color=RED, label="empeoró el segmento (tasa)")
        ax.barh(g.segmento, g.efecto_mezcla * 100, left=g.efecto_tasa * 100, color=BLUE, label="cambió su peso (mezcla)")
        ax.axvline(0, color="#333", lw=0.8)
        ax.set_title(dim.replace("_", " "))
        ax.set_xlabel("puntos de mora aportados")
    axes.flat[0].legend(frameon=False, fontsize=9, loc="lower right")
    fig.suptitle(f"Caso 1 · ¿Qué explica la suba de la mora? {res['mora_t0']}% ({res['t0']}) → {res['mora_t1']}% "
                 f"({res['t1']})".replace(".", ","), x=0.01, ha="left", fontsize=17, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(IMG / "caso1-descomposicion.png")
    plt.close(fig)


def caso1_detective(spark, plt, R):
    o = spark.sql("SELECT * FROM gold.caso_linea_tiempo_originacion ORDER BY cosecha").toPandas()
    c = spark.sql("SELECT * FROM gold.caso_intensidad_cobranza WHERE mes >= DATE'2025-09-01' ORDER BY mes").toPandas()
    for df_ in (o, c):
        for col in df_.columns[1:]:
            df_[col] = df_[col].astype(float)
    R["caso1_linea_tiempo"] = {
        "originacion": [{"cosecha": f"{r.cosecha:%Y-%m}", "prestamos": int(r.prestamos), "pct_v2": pct(r.pct_politica_v2),
                         "score": round(r.score_promedio), "tna": pct(r.tna_promedio), "pct_18m": pct(r.pct_18_meses),
                         "pct_partner": pct(r.pct_partner), "monto": round(r.monto_promedio),
                         "no_pago_1ra_partner": pct(r.no_pago_primera_partner), "no_pago_1ra_resto": pct(r.no_pago_primera_resto)}
                        for r in o.itertuples()],
        "cobranza": [{"mes": f"{r.mes:%Y-%m}", "gestiones": int(r.gestiones),
                      "gestiones_por_prestamo_en_atraso": None if r.gestiones_por_prestamo_en_atraso != r.gestiones_por_prestamo_en_atraso
                      else round(r.gestiones_por_prestamo_en_atraso, 2),
                      "pct_promesas": pct(r.pct_promesas), "cura_1_30": pct(r.cura_1_30), "cura_31_60": pct(r.cura_31_60)}
                     for r in c.itertuples()]}
    tb = spark.sql("""SELECT score_band, min(tna_promedio) mn, max(tna_promedio) mx FROM gold.caso_tna_por_banda
                      WHERE cosecha >= DATE'2026-01-01' GROUP BY 1 ORDER BY 1""").collect()
    R["caso1_linea_tiempo"]["tna_por_banda_rango_2026"] = {r.score_band: [pct(r.mn), pct(r.mx)] for r in tb}
    coh = spark.sql("""
        WITH orig AS (SELECT cosecha, policy_version, sum(principal) originado FROM gold.dim_prestamos GROUP BY 1, 2),
        per AS (SELECT cosecha, policy_version, months_on_book mob,
                       coalesce(sum(outstanding_principal) FILTER (WHERE dpd > 30), 0) saldo30
                FROM gold.portfolio_snapshot WHERE snapshot_date = last_day(snapshot_date) AND months_on_book BETWEEN 1 AND 7
                GROUP BY 1, 2, 3)
        SELECT p.policy_version, p.mob, sum(p.saldo30) / sum(o.originado) mora30, count(*) cosechas
        FROM per p JOIN orig o USING (cosecha, policy_version) GROUP BY 1, 2 ORDER BY 1, 2""").collect()
    R["caso1_linea_tiempo"]["cosechas_por_politica"] = [
        {"politica": r.policy_version, "mob": int(r.mob), "mora30_sobre_originado": pct(r.mora30, 2),
         "cosechas": int(r.cosechas)} for r in coh]
    pm = spark.sql("SELECT * FROM gold.caso_politica_misma_epoca ORDER BY grupo, antiguedad").collect()
    R["caso1_linea_tiempo"]["politica_misma_epoca"] = [
        {"grupo": r.grupo, "antiguedad": r.antiguedad, "prestamos": int(r.prestamos), "mora": pct(r.mora, 2),
         "monto_promedio": round(float(r.monto_promedio)), "score_minimo": int(r.score_minimo_aprobado),
         "monto_maximo": round(float(r.monto_maximo))} for r in pm]
    cp = spark.sql("SELECT * FROM gold.caso_cura_por_politica ORDER BY policy_version, mes_desde").collect()
    R["caso1_linea_tiempo"]["cura_por_politica"] = [
        {"mes": f"{r.mes_desde:%Y-%m}", "politica": r.policy_version, "cura_1_30": pct(r.cura_1_30),
         "cura_31_60": pct(r.cura_31_60)} for r in cp]
    from matplotlib.ticker import PercentFormatter

    fig, axes = plt.subplots(2, 3, figsize=(18, 9.5))
    ax = axes[0, 0]
    ax.bar(o.cosecha, o.prestamos, width=20, color=[RED if v > 0.5 else BLUE for v in o.pct_politica_v2])
    ax.set_title("Préstamos originados por mes (rojo = política v2)")
    ax = axes[0, 1]
    ax.plot(o.cosecha, o.score_promedio, color=VIOLET, lw=2.5)
    ax.set_title("Score promedio al originar")
    ax = axes[0, 2]
    ax.plot(o.cosecha, o.tna_promedio, color=AMBER, lw=2.5, label="TNA promedio")
    ax.plot(o.cosecha, o.pct_18_meses, color=TEAL, lw=2.5, label="% a 18 meses")
    ax.plot(o.cosecha, o.pct_partner, color=GRAY, lw=2.5, label="% canal partner")
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(frameon=False, fontsize=9)
    ax.set_title("Tasa, plazo y canal de los préstamos nuevos")
    ax = axes[1, 0]
    ax.plot(o.cosecha, o.no_pago_primera_partner, color=RED, lw=2.5, label="partner")
    ax.plot(o.cosecha, o.no_pago_primera_resto, color=BLUE, lw=2.5, label="resto de canales")
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(frameon=False)
    ax.set_title("No pagaron ni la 1ra cuota (señal de fraude)")
    ax = axes[1, 1]
    ax.plot(c.mes, c.gestiones_por_prestamo_en_atraso, color=VIOLET, lw=2.5, marker="o")
    ax.set_title("Gestiones de cobranza por préstamo en atraso")
    ax = axes[1, 2]
    v1 = [x for x in R["caso1_linea_tiempo"]["cura_por_politica"] if x["politica"] == "v1"]
    import pandas as pd

    v1 = pd.DataFrame(v1)
    v1["mes"] = pd.to_datetime(v1["mes"])
    ax.plot(v1.mes, v1.cura_1_30 / 100, color=TEAL, lw=2.5, marker="o", label="1-30 → al día")
    ax.plot(v1.mes, v1.cura_31_60 / 100, color=AMBER, lw=2.5, marker="o", label="31-60 → mejora")
    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(frameon=False)
    ax.set_title("Tasa de cura, SOLO préstamos v1 (misma política)")
    for a in axes.flat:
        a.tick_params(axis="x", rotation=30)
    fig.suptitle("Caso 1 · Detective: ¿qué cambió en la empresa mes a mes?", x=0.01, ha="left", fontsize=17,
                 fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(IMG / "caso1-linea-de-tiempo.png")
    plt.close(fig)


def caso2(spark, plt, R):
    df = spark.sql("SELECT * FROM gold.caso_definiciones_mora ORDER BY snapshot_date").toPandas()
    for c in df.columns[1:]:
        df[c] = df[c].astype(float)
    last = df.iloc[-1]
    R["caso2"] = {"fecha": str(last.snapshot_date), **{c: pct(last[c]) for c in df.columns[1:]}}
    fig, ax = plt.subplots(figsize=(12, 6))
    lab = {"oficial_saldo_30": ("Oficial: saldo +30 días / saldo", RED, 3.5),
           "cantidad_30": ("Cantidad de préstamos +30 días", GRAY, 2),
           "saldo_1_dia": ("Saldo con 1+ día de atraso", AMBER, 2),
           "saldo_90": ("Saldo +90 días", VIOLET, 2),
           "saldo_30_sin_castigados": ("+30 días sin castigados (>180)", TEAL, 2)}
    for c, (name, col, lw) in lab.items():
        ax.plot(df.snapshot_date, df[c], label=f"{name}: {last[c]:.1%}".replace(".", ","), color=col, lw=lw)
    from matplotlib.ticker import PercentFormatter

    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.legend(frameon=False, fontsize=10)
    ax.set_title("Caso 2 · ¿Cuál es la mora? La misma cartera, cinco respuestas")
    fig.tight_layout()
    fig.savefig(IMG / "caso2-definiciones.png")
    plt.close(fig)


def caso3(spark, plt, R):
    df = spark.sql("SELECT * FROM gold.caso_margen_por_score ORDER BY score_band").toPandas()
    for c in df.columns[1:]:
        df[c] = df[c].astype(float)
    R["caso3"] = [{"banda": r.score_band, "prestamos": int(r.prestamos_observados), "tna": pct(r.tna_promedio),
                   "default_temprano": pct(r.default_temprano), "pd_vida": pct(r.pd_vida_estimada),
                   "ingreso_interes": pct(r.ingreso_interes_pct), "perdida_esperada": pct(r.perdida_esperada_pct),
                   "costo_fondeo": pct(r.costo_fondeo_pct), "badlar_real": pct(r.badlar_real),
                   "margen": pct(r.margen_esperado_pct)} for r in df.itertuples()]
    fig, ax = plt.subplots(figsize=(11, 5.5))
    colors = [RED if m < 0 else TEAL for m in df.margen_esperado_pct]
    ax.bar(df.score_band, df.margen_esperado_pct * 100, color=colors)
    for x, m, n in zip(df.score_band, df.margen_esperado_pct, df.prestamos_observados, strict=True):
        ax.text(x, m * 100 + (1 if m >= 0 else -3), f"{m:+.1%}\n(n={int(n):,})".replace(",", ".").replace(".", ",", 1),
                ha="center", fontsize=10)
    ax.axhline(0, color="#333", lw=1)
    ax.set_ylabel("margen esperado (% del capital)")
    ax.set_title("Caso 3 · ¿Conviene prestarle a los scores bajos? Margen esperado por banda")
    fig.tight_layout()
    fig.savefig(IMG / "caso3-margen-score.png")
    plt.close(fig)


def caso4(spark, plt, R):
    df = spark.sql("""SELECT * FROM gold.caso_debitos_por_banco
                      WHERE mes >= DATE'2026-01-01' AND mes < (SELECT date_trunc('MONTH', max(snapshot_date)) FROM gold.portfolio_snapshot)
                      ORDER BY mes, bank""").toPandas()
    for c in df.columns[2:]:
        df[c] = df[c].astype(float)
    tot = df.groupby("bank").agg(intentos=("intentos", "sum"), err=("rechazos_error_banco", "sum"),
                                 fondos=("rechazos_sin_fondos", "sum")).reset_index()
    rec = spark.sql("""SELECT bank, sum(recupero_30d_error_banco * rechazos_error_banco) / sum(rechazos_error_banco) r_err,
                              sum(recupero_30d_sin_fondos * rechazos_sin_fondos) / sum(rechazos_sin_fondos) r_fondos
                       FROM gold.caso_debitos_por_banco GROUP BY 1""").toPandas()
    R["caso4"] = {"por_banco": [{"banco": r.bank, "intentos": int(r.intentos), "tasa_error_banco": pct(r.err / r.intentos, 2),
                                 "tasa_sin_fondos": pct(r.fondos / r.intentos, 2)} for r in tot.itertuples()],
                  "recupero_30d": [{"banco": r.bank, "error_banco": pct(r.r_err), "sin_fondos": pct(r.r_fondos)}
                                   for r in rec.itertuples()],
                  "mensual_error_banco": {f"{r.mes:%Y-%m}|{r.bank}": pct(r.tasa_error_banco, 2) for r in df.itertuples()
                                          if r.tasa_error_banco > 0}}
    fig, axes = plt.subplots(1, 2, figsize=(16, 5.8))
    from matplotlib.ticker import PercentFormatter

    for bank, g in df.groupby("bank"):
        hot = g.tasa_error_banco.max() > 0.01
        axes[0].plot(g.mes, g.tasa_error_banco, marker="o", lw=3 if hot else 1.2, color=BLUE if hot else GRAY, label=bank)
        axes[1].plot(g.mes, g.tasa_sin_fondos, marker="o", lw=1.5, label=bank)
    axes[0].set_title("Rechazos por ERROR_ARCHIVO_DEBITO / intentos")
    axes[1].set_title("Rechazos por FONDOS_INSUFICIENTES / intentos")
    for ax in axes:
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=1))
        ax.legend(frameon=False, fontsize=9)
        ax.tick_params(axis="x", rotation=30)
    fig.suptitle("Caso 4 · ¿Es el banco o son los clientes?", x=0.01, ha="left", fontsize=17, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(IMG / "caso4-debitos.png")
    plt.close(fig)


def caso5(spark, plt, R):
    naive = spark.sql("""SELECT result, count(*) n, avg(pago_15d) tasa FROM gold.caso_gestiones_resultado
                         GROUP BY 1 ORDER BY 3 DESC""").toPandas()
    strat = spark.sql("""SELECT tramo_dpd, result, count(*) n, avg(pago_15d) tasa FROM gold.caso_gestiones_resultado
                         WHERE result IN ('PROMESA', 'NO_CONTESTA', 'RECHAZA') GROUP BY 1, 2 ORDER BY 1, 2""").toPandas()
    for d in (naive, strat):
        d["tasa"] = d["tasa"].astype(float)
    R["caso5"] = {"ingenuo": [{"resultado": r.result, "n": int(r.n), "pago_15d": pct(r.tasa)} for r in naive.itertuples()],
                  "por_tramo": [{"tramo": r.tramo_dpd, "resultado": r.result, "n": int(r.n), "pago_15d": pct(r.tasa)}
                                for r in strat.itertuples()]}
    import numpy as np

    fig, ax = plt.subplots(figsize=(12, 5.8))
    tramos = sorted(strat.tramo_dpd.unique())
    x = np.arange(len(tramos))
    for i, (res, col) in enumerate([("PROMESA", TEAL), ("NO_CONTESTA", GRAY), ("RECHAZA", RED)]):
        vals = [strat[(strat.tramo_dpd == t) & (strat.result == res)].tasa.sum() for t in tramos]
        ax.bar(x + (i - 1) * 0.27, vals, width=0.27, color=col, label=res)
    ax.set_xticks(x, [f"{t} días" for t in tramos])
    from matplotlib.ticker import PercentFormatter

    ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_ylabel("pagó algo en los 15 días siguientes")
    ax.legend(frameon=False)
    ax.set_title("Caso 5 · ¿Las promesas sirven? Comparando gestiones con el mismo atraso")
    fig.tight_layout()
    fig.savefig(IMG / "caso5-promesas.png")
    plt.close(fig)


def caso6(spark, plt, R):
    import numpy as np

    order = ["AL_DIA", "1-30", "31-60", "61-90", "90+", "CANCELADO"]
    m = spark.sql("SELECT * FROM gold.caso_matriz_transicion").toPandas()
    P = np.zeros((6, 6))
    for r in m.itertuples():
        P[order.index(r.bucket_desde), order.index(r.bucket_hasta)] = float(r.prob_saldo)
    P[4] = P[4] if P[4].sum() > 0 else np.eye(6)[4]
    P[5] = np.eye(6)[5]
    P[4] = P[4] / P[4].sum()
    saldo = spark.sql("""SELECT bucket, sum(outstanding_principal) s FROM gold.portfolio_snapshot
                         WHERE snapshot_date = (SELECT max(snapshot_date) FROM gold.portfolio_snapshot) GROUP BY 1""").collect()
    v0 = np.zeros(6)
    for r in saldo:
        v0[order.index(r.bucket)] = float(r.s)
    # PD a 90+ en 6 meses por bucket (90+ absorbente)
    A = P.copy()
    A[4] = np.eye(6)[4]
    A6 = np.linalg.matrix_power(A, 6)
    pd90 = {order[i]: float(A6[i, 4]) for i in range(4)}
    LGD = 0.85
    perdida = sum(v0[i] * A6[i, 4] for i in range(4)) * LGD + v0[4] * LGD
    proj = [v0]
    v = v0.copy()
    for _ in range(6):
        v = v @ A
        proj.append(v)
    R["caso6"] = {"saldo_por_bucket": {order[i]: round(v0[i] / 1e6, 1) for i in range(5)},
                  "pd_90_6m": {k: pct(x) for k, x in pd90.items()},
                  "perdida_esperada_millones": round(perdida / 1e6, 1),
                  "saldo_total_millones": round(v0[:5].sum() / 1e6, 1),
                  "perdida_sobre_saldo": pct(perdida / v0[:5].sum()),
                  "matriz": {order[i]: {order[j]: pct(P[i, j]) for j in range(6) if P[i, j] > 0} for i in range(5)}}
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.stackplot(range(7), [[p[i] / 1e9 for p in proj] for i in range(1, 5)],
                 labels=order[1:5], colors=["#ffe066", "#ffa94d", "#ff8787", "#c92a2a"])
    ax.set_xlabel("meses hacia adelante (sin originar préstamos nuevos)")
    ax.set_ylabel("saldo en atraso (miles de millones $)")
    ax.legend(frameon=False, loc="upper left")
    ax.set_title(f"Caso 6 · ¿Cuánto vamos a perder? Pérdida esperada ≈ ${perdida / 1e9:.2f} mil millones "
                 f"({perdida / v0[:5].sum():.1%} del saldo)".replace(".", ","))
    fig.tight_layout()
    fig.savefig(IMG / "caso6-perdida.png")
    plt.close(fig)


def caso7(spark, plt, R):
    d = spark.sql("""SELECT decil, count(*) n, avg(pago_30d) tasa_pago, sum(cobrado_30d) cobrado
                     FROM gold.caso_backtest_priorizacion GROUP BY 1 ORDER BY 1""").toPandas()
    dp = spark.sql("""SELECT decil_prob AS decil, avg(pago_30d) tasa_pago
                      FROM gold.caso_backtest_priorizacion GROUP BY 1 ORDER BY 1""").toPandas()
    for df_ in (d, dp):
        for c in df_.columns[1:]:
            df_[c] = df_[c].astype(float)
    total = d.cobrado.sum()
    top2 = d[d.decil <= 2].cobrado.sum()
    R["caso7"] = {"deciles_recupero": [{"decil": int(r.decil), "n": int(r.n), "pago_30d": pct(r.tasa_pago),
                                        "cobrado_millones": round(r.cobrado / 1e6, 1)} for r in d.itertuples()],
                  "deciles_probabilidad": [{"decil": int(r.decil), "pago_30d": pct(r.tasa_pago)} for r in dp.itertuples()],
                  "top20_porcentaje_del_cobro": pct(top2 / total), "tasa_pago_promedio": pct(d.tasa_pago.mean()),
                  "pago_decil1_prob": pct(dp.tasa_pago.iloc[0]), "pago_decil10_prob": pct(dp.tasa_pago.iloc[-1])}
    fig, axes = plt.subplots(1, 2, figsize=(16, 5.8))
    from matplotlib.ticker import PercentFormatter

    share = d.cobrado / total
    axes[0].bar(d.decil, share, color=[TEAL if x <= 2 else "#adb5bd" for x in d.decil])
    axes[0].axhline(0.1, color=RED, ls="--", lw=1.5, label="si se llamara al azar (10 % por decil)")
    axes[0].set_title(f"Lista por recupero esperado: el top 20 % trae el {top2 / total:.0%} de lo cobrado")
    axes[0].set_ylabel("% de lo cobrado en 30 días")
    axes[1].bar(dp.decil, dp.tasa_pago, color=VIOLET)
    axes[1].axhline(dp.tasa_pago.mean(), color=RED, ls="--", lw=1.5, label="promedio")
    axes[1].set_title("¿La 'probabilidad de pago' ordena bien? (pagó en 30 días)")
    for ax in axes:
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
        ax.set_xlabel("decil (1 = primero en la lista)")
        ax.set_xticks(range(1, 11))
        ax.legend(frameon=False)
    fig.suptitle("Caso 7 · Backtest: ¿la lista de cobranza sirve?", x=0.01, ha="left", fontsize=17, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(IMG / "caso7-backtest.png")
    plt.close(fig)


def caso8(spark, plt, R):
    df = spark.sql("SELECT * FROM gold.caso_mora_vs_macro ORDER BY rubro, mes").toPandas()
    for c in df.columns[2:]:
        df[c] = df[c].astype(float)
    last = spark.sql("SELECT max(mes) m FROM silver.macro_mensual WHERE salario_real_yoy IS NOT NULL").first().m
    ok = df.dropna(subset=["actividad_rubro_yoy_hace_2m", "mora"])
    corr_act = ok["mora"].corr(ok["actividad_rubro_yoy_hace_2m"])
    corr_sal = ok["mora"].corr(ok["salario_real_yoy_hace_2m"])
    by = {r: {"mora_ultima": pct(g.mora.iloc[-1]), "actividad_ultima": pct(g.actividad_rubro_yoy.dropna().iloc[-1])
              if g.actividad_rubro_yoy.notna().any() else None} for r, g in df.groupby("rubro")}
    # Control: las dos series suben/bajan con el tiempo → comparar RUBROS entre sí en el mismo período
    # (cambio de mora de cada rubro en los últimos 4 meses vs. actividad promedio de su sector).
    cross = []
    for rubro, g in df.groupby("rubro"):
        g = g.sort_values("mes")
        act = g.actividad_rubro_yoy.dropna()
        if len(g) >= 5 and len(act):
            cross.append((rubro, float(g.mora.iloc[-1] - g.mora.iloc[-5]), float(act.tail(4).mean())))
    import pandas as pd

    cx = pd.DataFrame(cross, columns=["rubro", "delta_mora", "actividad"])
    corr_cross = float(cx.delta_mora.corr(cx.actividad)) if len(cx) > 2 else None
    R["caso8"] = {"ultimo_dato_macro": str(last), "corr_mora_vs_actividad_hace_2m": round(float(corr_act), 2),
                  "corr_mora_vs_salario_real_hace_2m": round(float(corr_sal), 2), "por_rubro": by,
                  "entre_rubros": [{"rubro": r.rubro, "delta_mora_pp": round(r.delta_mora * 100, 2),
                                    "actividad_promedio": pct(r.actividad)} for r in cx.itertuples()],
                  "corr_entre_rubros": None if corr_cross is None else round(corr_cross, 2)}
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    for rubro, g in df.groupby("rubro"):
        axes[0].plot(g.mes, g.mora, lw=2, label=rubro)
    from matplotlib.ticker import PercentFormatter

    axes[0].set_title("Mora por rubro (simulada)")
    axes[0].yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes[0].legend(frameon=False, fontsize=9)
    m = spark.sql("SELECT * FROM silver.macro_mensual WHERE mes >= DATE'2024-06-01' ORDER BY mes").toPandas()
    for c, col, lab in [("salario_real_yoy", RED, "salario real"), ("emae_comercio_yoy", BLUE, "EMAE comercio"),
                        ("emae_industria_yoy", VIOLET, "EMAE industria"), ("emae_gastronomia_yoy", AMBER, "EMAE hoteles y rest.")]:
        axes[1].plot(m.mes, m[c].astype(float), lw=2.2, color=col, label=lab)
    axes[1].axhline(0, color="#333", lw=0.8)
    axes[1].set_title("Economía real (INDEC) · variación interanual")
    axes[1].yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    axes[1].legend(frameon=False, fontsize=9)
    for ax in axes:
        ax.tick_params(axis="x", rotation=30)
    fig.suptitle("Caso 8 · ¿La mora es por la economía?", x=0.01, ha="left", fontsize=17, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(IMG / "caso8-macro.png")
    plt.close(fig)


if __name__ == "__main__":
    from pyspark.sql import SparkSession

    shutil.rmtree(ROOT / "data" / "spark-warehouse", ignore_errors=True)
    spark = (SparkSession.builder.master("local[4]").appName("andes-casos").config("spark.driver.memory", "5g")
             .config("spark.sql.shuffle.partitions", "8").config("spark.sql.session.timeZone", "UTC")
             .config("spark.ui.enabled", "false").config("spark.sql.warehouse.dir", str(ROOT / "data" / "spark-warehouse"))
             .getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    IMG.mkdir(parents=True, exist_ok=True)
    landing, events = ROOT / "data" / "landing", ROOT / "data" / "eventhub_local"
    build(spark, landing, events)
    last = spark.sql("SELECT to_date(from_utc_timestamp(max(approved_at), 'America/Argentina/Buenos_Aires')) AS d "
                     "FROM silver.payments").first().d
    snapshot(spark, month_ends(date(2025, 9, 30), last))
    views(spark)
    plt = plt_setup()
    R: dict = {"generado": str(last)}
    for fn in (caso1, caso1_detective, caso2, caso3, caso4, caso5, caso6, caso7, caso8):
        fn(spark, plt, R)
        print("ok", fn.__name__)
    (OUT / "resultados.json").write_text(json.dumps(R, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(R, indent=1, ensure_ascii=False, default=str)[:6000])
