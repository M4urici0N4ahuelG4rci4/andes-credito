"""Verdad de laboratorio: ¿cuánto aportó REALMENTE cada causa a la suba de la mora?

Re-simula la empresa con la misma semilla sacando una causa por vez (o la economía real) y mide la mora oficial
en los mismos cortes. Solo se puede hacer porque la empresa es simulada: en la vida real esto no existe, y por
eso el análisis de los casos tiene que trabajar con evidencia indirecta. Sirve para calificar ese análisis.

    python scripts/casos/contrafactual.py [--escala 0.5]
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from generators.escenario import cargar  # noqa: E402
from generators.model import AR_OFFSET, Batch, Macro, Simulator, ar_ts, monthly_originations  # noqa: E402


class SinMacro(Macro):
    def mult(self, activity, d):  # economía "neutra": multiplicador constante = nivel promedio
        return 1.0


def simular(esc, macro, escala, now):
    sim = Simulator(esc.semilla % (2**31), escenario=esc, macro=macro)
    b = Batch()
    d = date(2025, 8, 1)
    while d <= (now - AR_OFFSET).date():
        per_day = monthly_originations(d.replace(day=1), escala) / 30
        n = int(per_day) + (1 if sim.rng.random() < per_day - int(per_day) else 0)
        for _ in range(n):
            ts = ar_ts(d, 8 + sim.rng.random() * 13)
            if ts <= now:
                sim.originate(ts, b)
        d += timedelta(days=1)
    return b


def mora(b, asof: date) -> float:
    plan = {p["installment_id"]: p for p in b.plan}
    loans = {x["loan_id"]: x for x in b.loans}
    by_loan: dict = {}
    for i in b.installments:
        by_loan.setdefault(i["loan_id"], []).append(i)
    cut = ar_ts(asof, 23.99)
    tot = venc = Decimal(0)
    for lid, insts in by_loan.items():
        if loans[lid]["disbursed_at"] > asof:
            continue
        bal, oldest = Decimal(0), None
        for i in insts:
            p = plan[i["installment_id"]]
            paid = p["planned_ts"] is not None and p["planned_ts"] <= cut and not (p["reverse_ts"] and p["reverse_ts"] <= cut)
            if not paid:
                bal += i["principal_amount"]
                if i["due_date"] < asof and (oldest is None or i["due_date"] < oldest):
                    oldest = i["due_date"]
        if bal:
            tot += bal
            if oldest and (asof - oldest).days > 30:
                venc += bal
    return float(venc / tot)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--escala", type=float, default=0.5)
    ap.add_argument("--t0", default="2026-07-31")
    ap.add_argument("--t1", default="2026-11-27")
    a = ap.parse_args()
    esc = cargar("ciego")
    now = datetime.fromisoformat(a.t1 + "T23:59:00+00:00").astimezone(UTC) + timedelta(hours=4)
    t0, t1 = date.fromisoformat(a.t0), date.fromisoformat(a.t1)
    variantes = {"escenario real": (esc, Macro())}
    for e in esc.eventos:
        variantes[f"sin {e.tipo}"] = (replace(esc, eventos=[x for x in esc.eventos if x is not e]), Macro())
    variantes["sin causas internas (solo economía)"] = (replace(esc, eventos=[]), Macro())
    variantes["sin economía real (macro neutra)"] = (esc, SinMacro())
    out = {}
    for nombre, (e, m) in variantes.items():
        b = simular(e, m, a.escala, now)
        out[nombre] = {"mora_t0": round(mora(b, t0) * 100, 2), "mora_t1": round(mora(b, t1) * 100, 2)}
        out[nombre]["suba_pp"] = round(out[nombre]["mora_t1"] - out[nombre]["mora_t0"], 2)
        print(f"{nombre:40s} {out[nombre]}")
    real = out["escenario real"]
    aporte = {k.replace("sin ", ""): round(real["mora_t1"] - v["mora_t1"], 2) for k, v in out.items() if k.startswith("sin ")}
    res = {"t0": a.t0, "t1": a.t1, "escala": a.escala, "variantes": out,
           "aporte_a_la_mora_de_hoy_pp": aporte}
    (ROOT / "docs" / "casos" / "contrafactual.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    print("aporte de cada causa a la mora de hoy (puntos):", aporte)
