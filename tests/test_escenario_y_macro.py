import json
from datetime import date

import pytest

from andes_credito.extract.public_data import monthly, risk_drivers, yoy
from generators import escenario
from generators.model import Macro


def test_sorteo_reproducible_y_dentro_del_catalogo():
    a, b = escenario.sortear(123), escenario.sortear(123)
    assert [e.tipo for e in a.eventos] == [e.tipo for e in b.eventos]
    assert 2 <= len(a.eventos) <= 4
    assert all(e.tipo in escenario.CATALOGO for e in a.eventos)
    # sin semilla: no se repite (cada escenario ciego es distinto)
    assert escenario.sortear().semilla != escenario.sortear().semilla


def test_sello_detecta_cualquier_cambio(tmp_path, monkeypatch):
    monkeypatch.setattr(escenario, "SECRET_PATH", tmp_path / "secreto.json")
    monkeypatch.setattr(escenario, "SEAL_PATH", tmp_path / "sello.json")
    esc = escenario.sortear(7)
    h = escenario.sellar(esc)
    assert json.loads((tmp_path / "sello.json").read_text())["sha256"] == h
    assert escenario.cargar("ciego").sello() == h
    raw = json.loads((tmp_path / "secreto.json").read_text())
    raw["eventos"][0]["desde"] = "2026-01-01"  # alguien "retoca" el escenario
    (tmp_path / "secreto.json").write_text(json.dumps(raw))
    with pytest.raises(SystemExit):
        escenario.revelar()


def test_eventos_activos_por_fecha():
    h = escenario.historia()
    assert h.activo("politica_laxa", date(2026, 5, 31)) is None
    assert h.activo("politica_laxa", date(2026, 6, 1)) is not None
    e = escenario.Evento("fraude_partner", "2026-03-01", {}, hasta="2026-05-01")
    assert e.activo(date(2026, 4, 15)) and not e.activo(date(2026, 5, 1))


def test_yoy_y_salario_real():
    rows = [{"serie": "ipc", "fecha": f"{y}-{m:02d}-01", "valor": 100 * (1.02 ** ((y - 2024) * 12 + m))}
            for y in (2024, 2025) for m in range(1, 13)]
    rows += [{"serie": "salarios_privados", "fecha": f"{y}-{m:02d}-01", "valor": 100 * (1.03 ** ((y - 2024) * 12 + m))}
             for y in (2024, 2025) for m in range(1, 13)]
    m = monthly(rows)
    assert yoy(m["ipc"])["2025-06"] == pytest.approx(1.02 ** 12 - 1)
    d = risk_drivers(m)
    assert d["salario_real_yoy"]["2025-06"] == pytest.approx((1.03 / 1.02) ** 12 - 1)


def test_diarias_del_bcra_se_promedian_por_mes():
    rows = [{"serie": "badlar", "fecha": "2026-10-01", "valor": 20}, {"serie": "badlar", "fecha": "2026-10-02", "valor": 30}]
    assert monthly(rows)["badlar"]["2026-10"] == 25


def test_macro_real_versionado_mueve_el_riesgo():
    mac = Macro()  # generators/data/macro_real.json (datos reales de INDEC)
    assert set(mac.emae) >= {"GASTRONOMIA", "COMERCIO", "SERVICIOS"}
    m25, m26 = mac.mult("COMERCIO", date(2025, 8, 15)), mac.mult("COMERCIO", date(2026, 10, 15))
    assert 0.5 <= m25 <= 2.5 and 0.5 <= m26 <= 2.5
    assert m26 > m25  # el salario real pasó de +2 % a −3 %: más riesgo en 2026
