"""Descarga las series públicas reales (INDEC + BCRA) y guarda un snapshot versionado para el simulador.

    python scripts/fetch_public_data.py            # → generators/data/macro_real.json

El snapshot se commitea: el simulador es reproducible y los tests no dependen de la red.
En Databricks, el job extract_public_data trae las mismas series en vivo a landing/public/.
"""

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from andes_credito.extract.public_data import SERIES, fetch_all, monthly, risk_drivers  # noqa: E402

if __name__ == "__main__":
    rows = fetch_all(date(2023, 1, 1))
    m = monthly(rows)
    out = {
        "fuentes": {s.clave: {"fuente": s.fuente, "id": s.id, "descripcion": s.descripcion, "unidad": s.unidad,
                              "rubro": s.rubro} for s in SERIES},
        "descargado": rows[0]["_fetched_at"] if rows else None,
        "mensual": m,
        "drivers": risk_drivers(m),
    }
    p = ROOT / "generators" / "data" / "macro_real.json"
    p.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"ok {p} · {len(rows)} observaciones")
    d = out["drivers"]
    for rubro, s in d["emae_yoy"].items():
        last = sorted(s)[-6:]
        print(f"{rubro:12s}", " ".join(f"{k}:{s[k]:+.1%}" for k in last))
    s = d["salario_real_yoy"]
    print("salario real", " ".join(f"{k}:{s[k]:+.1%}" for k in sorted(s)[-8:]))
