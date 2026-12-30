"""Bilan affiché par l'app : chaque chiffre doit pouvoir être refait à la main."""

from __future__ import annotations

import time

import pytest

from icarus.live import stats
from icarus.live.engine import CLOSE_GRACE
from icarus.live.store import Store
from tests.test_live_engine import make, tick  # noqa: F401 — fixture

DAY = 86_400
T0 = 20_000 * DAY


def test_pnl_quotidien_de_cloture_en_cloture():
    pts = [(T0, 100.0), (T0 + 3600, 110.0), (T0 + DAY, 99.0), (T0 + 3 * DAY, 198.0)]
    assert [round(d["pnl"], 6) for d in stats.daily_pnl(pts)] == [10.0, -11.0, 99.0]
    assert stats.daily_pnl(pts)[1]["pct"] == pytest.approx(-10.0)
    assert stats.max_drawdown_pct(pts) == pytest.approx(-10.0)


def test_sharpe_absent_sans_assez_de_jours():
    days = [{"pct": x} for x in (1.0, -0.5) * 16]
    assert stats.sharpe(days[:31]) is None
    assert stats.sharpe(days) > 0


def test_disponibilite():
    now = T0 + 10 * 3600
    steady = [(T0 + i * 300, 1.0) for i in range(121)]
    assert stats.availability(steady, now)["pct"] == 100
    holed = [p for p in steady if not T0 + 3600 < p[0] < T0 + 2 * 3600]
    a = stats.availability(holed, now)
    assert a["pct"] == pytest.approx(90.0) and len(a["gaps"]) == 1
    # Arrêté depuis avant la fenêtre, revenu une heure avant maintenant.
    late = [(now - 60 * 3600, 1.0)] + [(now - 3600 + i * 300, 1.0) for i in range(13)]
    assert stats.availability(late, now)["pct"] == pytest.approx(100 / 48)


def test_bilan_vide(tmp_path):
    s = stats.summary(Store(str(tmp_path / "v.db")), 500.0, {})
    assert s["pnl"] == s["other_pnl"] == 0 and s["since"] is None and s["availability"]["pct"] is None


def test_le_bilan_se_recoupe(make):  # noqa: F811
    engine, market, _ = make()
    tick(engine)
    market.marks["AAAUSDT"] *= 1.01
    tick(engine)
    s = engine.stats()
    assert s["pnl"] == pytest.approx(engine.status()["equity"] - 10_000)
    # Sans funding ni virement, les exécutions expliquent tout.
    assert s["other_pnl"] == pytest.approx(0, abs=1e-6)
    assert s["pnl"] == pytest.approx(sum(r["total_pnl"] for r in s["symbols"]))


def test_pas_de_bilan_avant_la_lecture_du_compte(make):  # noqa: F811
    engine, _, _ = make()
    assert engine.stats() is None


def test_stop_affiche_seulement_s_il_est_pose(make):  # noqa: F811
    engine, _, _ = make()
    tick(engine)
    for p in engine.positions():
        assert p["stop"] == pytest.approx(p["entry"] * (0.75 if p["side"] == "long" else 1.25))

    def refuse(*_):
        raise RuntimeError("refusé")

    engine._broker.set_stops = refuse
    engine._store.set("last_decision", None)
    tick(engine)
    assert all(p["stop"] is None for p in engine.positions())


def test_prochaine_decision(make):  # noqa: F811
    engine, _, _ = make()
    assert engine.status()["next_decision_at"] == pytest.approx(time.time(), abs=2)
    tick(engine)
    due = engine.status()["next_decision_at"]
    assert 0 < due - time.time() <= DAY + CLOSE_GRACE
    # Clôture de la première bougie 4 h du jour UTC.
    assert (due - CLOSE_GRACE) % DAY == 4 * 3600


def test_l_echeance_annoncee_est_celle_ou_il_decide(make, monkeypatch):  # noqa: F811
    engine, _, _ = make()
    tick(engine)
    due = engine.status()["next_decision_at"]
    monkeypatch.setattr(time, "time", lambda: due - 1)
    assert not engine._decision_pending()
    monkeypatch.setattr(time, "time", lambda: due + 1)
    assert engine._decision_pending()


def test_paires_sous_le_minimum(make):  # noqa: F811
    engine, _, _ = make(balance=3.0)
    tick(engine)
    assert [t["below_minimum"] for t in engine.targets()] == [True, True]
    engine._store.set("targets", {"AAAUSDT": 0.0})
    assert engine.targets()[0]["below_minimum"] is False
