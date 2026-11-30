"""Datos públicos REALES de Argentina (INDEC vía datos.gob.ar y BCRA).

Es la única fuente del proyecto que no está simulada: inflación, salarios, actividad económica por sector
y tasas. Sirve para dos cosas:

1. En el lakehouse: ``silver.macro_mensual`` para cruzar la mora con la macro real (caso 8) y para que
   Genie pueda responder "¿la mora sigue a la inflación?".
2. En el simulador: la actividad real de cada rubro (EMAE sectorial) y el salario real mueven el riesgo de
   los clientes de ese rubro. Así una parte de la historia de mora la escribe la economía real, no yo.

APIs públicas, sin credenciales:
- https://apis.datos.gob.ar/series/api/series/?ids=...
- https://api.bcra.gob.ar/estadisticas/v4.0/monetarias/{id}?desde=...&hasta=...
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime

import httpx

from andes_credito.http import RetryPolicy, request_with_retry

log = logging.getLogger(__name__)

DATOS_GOB = "https://apis.datos.gob.ar/series/api/series/"
BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/monetarias"


@dataclass(frozen=True)
class Serie:
    clave: str
    fuente: str          # INDEC | BCRA
    id: str
    descripcion: str
    unidad: str
    rubro: str | None = None  # rubro de AndesCrédito al que representa (EMAE sectorial)


SERIES = [
    Serie("ipc", "INDEC", "148.3_INIVELNAL_DICI_M_26", "IPC nacional, nivel general (base dic-2016)", "índice"),
    Serie("salarios_privados", "INDEC", "149.1_SOR_PRIADO_OCTU_0_25", "Índice de salarios, privado registrado",
          "índice"),
    Serie("emae_general", "INDEC", "143.3_NO_PR_2004_A_31", "EMAE desestacionalizado", "índice", "SERVICIOS"),
    Serie("emae_hoteles_restaurantes", "INDEC", "11.3_P_2004_M_20", "EMAE hoteles y restaurantes", "índice",
          "GASTRONOMIA"),
    Serie("emae_comercio", "INDEC", "11.3_AGCS_2004_M_41", "EMAE comercio", "índice", "COMERCIO"),
    Serie("emae_transporte", "INDEC", "11.3_EMC_2004_M_25", "EMAE transporte y comunicaciones", "índice",
          "TRANSPORTE"),
    Serie("emae_construccion", "INDEC", "11.3_VMATC_2004_M_12", "EMAE construcción", "índice", "OFICIOS"),
    Serie("emae_industria", "INDEC", "11.3_VMASD_2004_M_23", "EMAE industria manufacturera", "índice", "TEXTIL"),
    Serie("inflacion_mensual", "BCRA", "27", "Inflación mensual", "%"),
    Serie("badlar", "BCRA", "7", "Tasa BADLAR bancos privados", "% TNA"),
    Serie("tasa_prestamos_personales", "BCRA", "14", "Tasa de préstamos personales", "% TNA"),
    Serie("tipo_cambio_mayorista", "BCRA", "5", "Tipo de cambio mayorista de referencia", "ARS/USD"),
]


def fetch_indec(client: httpx.Client, series: list[Serie], start: date) -> list[dict]:
    ids = ",".join(s.id for s in series)
    r = request_with_retry(client, "GET", DATOS_GOB, RetryPolicy(max_attempts=4),
                           params={"ids": ids, "start_date": start.isoformat(), "format": "json", "limit": 1000})
    body = r.json()
    rows = []
    for rec in body["data"]:
        fecha = rec[0]
        for s, valor in zip(series, rec[1:], strict=True):
            if valor is not None:
                rows.append({"serie": s.clave, "fuente": s.fuente, "fecha": fecha, "valor": valor})
    return rows


def fetch_bcra(client: httpx.Client, s: Serie, start: date, end: date) -> list[dict]:
    rows, offset = [], 0
    while True:
        r = request_with_retry(client, "GET", f"{BCRA}/{s.id}", RetryPolicy(max_attempts=4),
                               params={"desde": start.isoformat(), "hasta": end.isoformat(), "limit": 1000,
                                       "offset": offset})
        res = r.json()["results"]
        detalle = res[0]["detalle"] if res else []
        rows += [{"serie": s.clave, "fuente": "BCRA", "fecha": d["fecha"], "valor": d["valor"]} for d in detalle]
        if len(detalle) < 1000:
            return rows
        offset += 1000


def fetch_all(start: date, end: date | None = None) -> list[dict]:
    end = end or datetime.now(UTC).date()
    # La API del BCRA tiene certificados que a veces no validan detrás de proxies corporativos: se respeta la
    # configuración del sistema (SSL_CERT_FILE / REQUESTS_CA_BUNDLE).
    with httpx.Client(timeout=30, headers={"User-Agent": "andes-credito-portfolio/1.0"}) as c:
        rows = fetch_indec(c, [s for s in SERIES if s.fuente == "INDEC"], start)
        for s in SERIES:
            if s.fuente == "BCRA":
                rows += fetch_bcra(c, s, start, end)
    fetched = datetime.now(UTC).isoformat()
    for r in rows:
        r["_fetched_at"] = fetched
    log.info("datos públicos: %s observaciones de %s series", len(rows), len({r['serie'] for r in rows}))
    return rows


def monthly(rows: list[dict]) -> dict[str, dict[str, float]]:
    """Promedio mensual por serie: {serie: {'YYYY-MM': valor}} (las diarias del BCRA se promedian)."""
    acc: dict[str, dict[str, list[float]]] = {}
    for r in rows:
        acc.setdefault(r["serie"], {}).setdefault(r["fecha"][:7], []).append(float(r["valor"]))
    return {s: {m: sum(v) / len(v) for m, v in sorted(ms.items())} for s, ms in acc.items()}


def yoy(series: dict[str, float]) -> dict[str, float]:
    """Variación interanual: (valor del mes / valor del mismo mes del año anterior) - 1."""
    out = {}
    for m, v in series.items():
        prev = f"{int(m[:4]) - 1}{m[4:]}"
        if prev in series and series[prev]:
            out[m] = v / series[prev] - 1
    return out


def risk_drivers(rows_or_monthly) -> dict:
    """Indicadores que usa el simulador, por mes:
    - emae_yoy por rubro (actividad real del sector, interanual)
    - salario_real_yoy (salarios privados / IPC, interanual)
    Los meses posteriores al último dato publicado repiten el último valor disponible."""
    m = rows_or_monthly if isinstance(rows_or_monthly, dict) else monthly(rows_or_monthly)
    by_rubro = {s.rubro: yoy(m.get(s.clave, {})) for s in SERIES if s.rubro}
    ipc, sal = m.get("ipc", {}), m.get("salarios_privados", {})
    real = {k: sal[k] / ipc[k] for k in sal if k in ipc}
    return {"emae_yoy": by_rubro, "salario_real_yoy": yoy(real)}
