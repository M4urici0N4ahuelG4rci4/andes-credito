"""Escenarios del simulador: qué le pasó "por dentro" a AndesCrédito.

Hay dos modos:

- ``historia``: escenario fijo y documentado (política más laxa en jun-2026, falla del débito automático de
  "Banco del Plata" en sep-2026). Sirve para los incidentes, los tests y para aprender.
- ``ciego``: el simulador SORTEA en secreto entre 2 y 4 causas internas (cuáles, cuándo y con qué fuerza) a partir
  de un catálogo, con una semilla aleatoria. El escenario queda **sellado**: se publica solo su hash SHA-256
  (``docs/casos/escenario_sellado.json``) y el detalle se guarda en ``data/escenario_secreto.json`` (fuera del
  repo). El análisis se hace sin mirarlo; al final se revela y se compara:

      python -m generators.escenario revelar

En ambos modos el riesgo de cada cliente además se mueve con la **economía real** (EMAE de su rubro y salario
real, de INDEC), que nadie controla.

Los eventos dejan rastro en los datos como en una empresa real (la política aparece como ``policy_version``, el
banco como ``rejection_reason``, el fraude como un canal de originación…): lo ambiguo es **cuánto** explica cada
uno de la suba de la mora, y si hay otros factores mezclados.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import secrets
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_PATH = ROOT / "data" / "escenario_secreto.json"
SEAL_PATH = ROOT / "docs" / "casos" / "escenario_sellado.json"
BANKS = ["Banco Austral", "Banco del Plata", "Banco Pampa", "Banco Cuyo", "Billetera Ñandú"]

CATALOGO = {
    "politica_laxa": "Se baja el score mínimo de aprobación y se sube el monto máximo (policy_version = 'v2')",
    "falla_debito_banco": "El débito automático de un banco empieza a rechazar por ERROR_ARCHIVO_DEBITO",
    "suba_de_tasa": "Comercial sube la tasa (TNA) de los préstamos nuevos: cuota más alta, más riesgo",
    "recorte_cobranzas": "Se achica el call center: menos gestiones y menos clientes que se 'curan'",
    "fraude_partner": "Un partner trae solicitudes fraudulentas que no pagan ni la primera cuota",
    "mezcla_plazos": "Se empujan préstamos a 18 meses: más exposición y más tiempo para caer en mora",
}


@dataclass
class Evento:
    tipo: str
    desde: str            # YYYY-MM-DD
    params: dict = field(default_factory=dict)
    hasta: str | None = None

    def activo(self, d: date) -> bool:
        return d >= date.fromisoformat(self.desde) and (self.hasta is None or d < date.fromisoformat(self.hasta))


@dataclass
class Escenario:
    modo: str
    semilla: int
    eventos: list[Evento]
    sal: str = ""
    creado: str = ""

    def get(self, tipo: str) -> Evento | None:
        return next((e for e in self.eventos if e.tipo == tipo), None)

    def activo(self, tipo: str, d: date) -> Evento | None:
        e = self.get(tipo)
        return e if e and e.activo(d) else None

    def canonical(self) -> str:
        return json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)

    def sello(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()


def historia() -> Escenario:
    return Escenario("historia", 42, [
        Evento("politica_laxa", "2026-06-01", {"score_minimo": 480, "monto_maximo": 1_500_000, "mult_riesgo": 1.1}),
        Evento("falla_debito_banco", "2026-09-01", {"banco": "Banco del Plata", "tasa_rechazo": 0.15,
                                                    "tasa_pago_alternativo": 0.5}),
    ])


def _fecha(rng: random.Random, desde=(2026, 2), hasta=(2026, 10)) -> str:
    meses = [(y, m) for y in range(desde[0], hasta[0] + 1) for m in range(1, 13)
             if desde <= (y, m) <= hasta]
    y, m = rng.choice(meses)
    return date(y, m, 1).isoformat()


def sortear(semilla: int | None = None) -> Escenario:
    semilla = semilla if semilla is not None else secrets.randbits(48)
    rng = random.Random(semilla)
    n = rng.randint(2, 4)
    tipos = rng.sample(sorted(CATALOGO), n)
    eventos = []
    for t in tipos:
        desde = _fecha(rng)
        if t == "politica_laxa":
            p = {"score_minimo": rng.choice([480, 500, 520, 540]), "monto_maximo": rng.choice([1_200_000, 1_500_000]),
                 "mult_riesgo": round(rng.uniform(1.0, 1.35), 2)}
        elif t == "falla_debito_banco":
            p = {"banco": rng.choice(BANKS), "tasa_rechazo": round(rng.uniform(0.08, 0.3), 2),
                 "tasa_pago_alternativo": round(rng.uniform(0.3, 0.7), 2)}
        elif t == "suba_de_tasa":
            p = {"puntos_tna": round(rng.uniform(0.10, 0.25), 2), "mult_riesgo": round(rng.uniform(1.1, 1.35), 2)}
        elif t == "recorte_cobranzas":
            p = {"mult_cura": round(rng.uniform(0.25, 0.6), 2), "dias_entre_gestiones": rng.choice([9, 12, 15])}
        elif t == "fraude_partner":
            p = {"share_partner": round(rng.uniform(0.18, 0.3), 2), "tasa_fraude": round(rng.uniform(0.15, 0.4), 2)}
        else:  # mezcla_plazos
            p = {"share_18_meses": round(rng.uniform(0.4, 0.6), 2)}
        hasta = None
        if t in ("fraude_partner", "falla_debito_banco") and rng.random() < 0.5:
            y, m = map(int, desde[:7].split("-"))
            m += rng.randint(2, 4)
            hasta = date(y + (m - 1) // 12, (m - 1) % 12 + 1, 1).isoformat()
        eventos.append(Evento(t, desde, p, hasta))
    eventos.sort(key=lambda e: e.desde)
    return Escenario("ciego", semilla, eventos, sal=secrets.token_hex(16), creado=datetime.now(UTC).isoformat())


def sellar(esc: Escenario) -> str:
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRET_PATH.write_text(json.dumps(asdict(esc), indent=2, ensure_ascii=False), encoding="utf-8")
    SEAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    seal = {"sha256": esc.sello(), "creado": esc.creado,
            "como_verificar": "python -m generators.escenario revelar  (recalcula el hash del archivo secreto)",
            "catalogo_de_causas_posibles": CATALOGO}
    SEAL_PATH.write_text(json.dumps(seal, indent=2, ensure_ascii=False), encoding="utf-8")
    return esc.sello()


REVEALED_PATH = ROOT / "docs" / "casos" / "escenario_revelado.json"


def usar_revelado() -> Escenario:
    """El escenario ciego ya revelado: verifica el sello y lo deja como escenario activo (para recrear todo)."""
    raw = json.loads(REVEALED_PATH.read_text(encoding="utf-8"))
    esc = Escenario(raw["modo"], raw["semilla"], [Evento(**e) for e in raw["eventos"]], raw["sal"], raw["creado"])
    seal = json.loads(SEAL_PATH.read_text(encoding="utf-8"))
    if esc.sello() != seal["sha256"]:
        raise SystemExit("El escenario revelado no coincide con el sello publicado")
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRET_PATH.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
    return esc


def cargar(modo: str | None = None) -> Escenario:
    modo = modo or os.getenv("SIM_ESCENARIO", "historia")
    if modo == "historia":
        return historia()
    if not SECRET_PATH.exists():
        raise SystemExit("No hay escenario ciego: corré el seed con SIM_ESCENARIO=ciego")
    raw = json.loads(SECRET_PATH.read_text(encoding="utf-8"))
    return Escenario(raw["modo"], raw["semilla"], [Evento(**e) for e in raw["eventos"]], raw["sal"], raw["creado"])


def revelar() -> None:
    esc = cargar("ciego")
    seal = json.loads(SEAL_PATH.read_text(encoding="utf-8"))
    ok = esc.sello() == seal["sha256"]
    print(f"sello publicado : {seal['sha256']}")
    print(f"sello recalculado: {esc.sello()}  → {'COINCIDE ✓' if ok else 'NO COINCIDE ✗'}")
    print(f"\nEscenario sorteado ({len(esc.eventos)} causas internas):")
    for e in esc.eventos:
        rango = f"{e.desde} → {e.hasta}" if e.hasta else f"desde {e.desde}"
        print(f"  • {e.tipo:20s} {rango:26s} {e.params}")
        print(f"    {CATALOGO[e.tipo]}")
    print("\n+ siempre: economía real (EMAE por rubro y salario real, INDEC)")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "revelar":
        revelar()
    else:
        print(__doc__)
