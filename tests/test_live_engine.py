"""Moteur live : ce qui protège l'argent.

Le broker papier sert d'exchange, avec un marché scripté : aucun réseau.
"""

from __future__ import annotations

import asyncio
import time

import numpy as np
import pandas as pd
import pytest

from icarus.config.models import PortfolioConfig
from icarus.live.broker import Fill, PaperBroker, round_step
from icarus.live.engine import LiveEngine, decide
from icarus.live.market import MarketRules, Tick
from icarus.live.store import Store
from icarus.strategy.core import FAMILIES, Panel, Sizing, to_weights

SYMBOLS = ["AAAUSDT", "BBBUSDT"]


class FakeMarket:
    """A monte, B baisse : la stratégie doit être long A et short B."""

    def __init__(self):
        self.marks = dict(zip(SYMBOLS, (100.0, 10.0)))
        self.funding = 0.0
        self.next_funding = int((time.time() + 9e6) * 1000)

    def rules(self, symbols):
        return {s: MarketRules(0.001, 0.001, 5.0, 0.01) for s in symbols}

    def ticks(self):
        return {s: Tick(m, self.funding, self.next_funding) for s, m in self.marks.items()}

    def panel(self, symbols, bar, days):
        end = pd.Timestamp.now(tz="UTC").tz_localize(None).floor(bar) - pd.Timedelta(bar)
        idx = pd.date_range(end=end, periods=days * 6, freq=bar)
        noise = np.random.default_rng(0).normal(0, 0.005, (len(idx), 2))
        steps = noise + np.array([0.002, -0.002])
        c = pd.DataFrame(100 * np.exp(steps.cumsum(axis=0)), idx, symbols)
        return Panel(c, c * 1.001, c * 0.999, c * 0 + 1, c * 0)


@pytest.fixture
def make(tmp_path):
    def _make(balance=10_000.0, broker_cls=PaperBroker, **cfg):
        config = PortfolioConfig(symbols=SYMBOLS, strategy="tsmom_ens", **cfg)
        store, market = Store(str(tmp_path / "t.db")), FakeMarket()
        engine = LiveEngine(config, broker_cls(store, balance), market, store)
        asyncio.run(engine._prepare())
        return engine, market, store
    return _make


def tick(engine):
    asyncio.run(engine.tick())


def sides(engine):
    return {p["symbol"]: p["side"] for p in engine.positions()}


def test_ouvre_le_portefeuille_cible(make):
    engine, _, store = make()
    tick(engine)
    assert sides(engine) == {"AAAUSDT": "long", "BBBUSDT": "short"}
    for p in engine.positions():
        assert p["weight"] == pytest.approx(p["target_weight"], rel=0.02)
    assert len(store.fills()) == 2


def test_une_seule_decision_par_periode(make):
    engine, _, store = make()
    tick(engine)
    tick(engine)
    assert len(store.fills()) == 2


def test_le_live_decide_comme_la_recherche():
    """Même historique → mêmes poids, au bit près."""
    cfg = PortfolioConfig(symbols=SYMBOLS, band=0.0)
    p = FakeMarket().panel(SYMBOLS, "4h", 120)
    when, live = decide(p, cfg)
    sizing = Sizing(cfg.target_vol, cfg.vol_days, cfg.max_gross, cfg.rebalance_hours, 0.0)
    research = to_weights(FAMILIES[cfg.strategy](p), p, sizing).loc[when]
    pd.testing.assert_series_equal(live, research)


def test_la_perte_du_jour_ferme_tout_et_arrete(make):
    engine, market, _ = make()
    tick(engine)
    market.marks["AAAUSDT"] *= 0.5
    tick(engine)
    assert engine.positions() == []
    assert "perte du jour" in engine.halted
    assert engine.status()["state"] == "halted"
    engine._store.set("last_decision", None)
    tick(engine)
    assert engine.positions() == [], "un bot arrêté ne doit rien rouvrir"


def test_l_arret_survit_au_redemarrage(make):
    engine, market, store = make()
    tick(engine)
    market.marks["AAAUSDT"] *= 0.5
    tick(engine)
    reborn = LiveEngine(engine._cfg, PaperBroker(store, 10_000), market, store)
    asyncio.run(reborn._prepare())
    tick(reborn)
    assert reborn.halted and reborn.positions() == []


def test_reprise_apres_arret_ne_recoupe_pas_aussitot(make):
    engine, market, _ = make()
    tick(engine)
    market.marks["AAAUSDT"] *= 0.5
    tick(engine)
    asyncio.run(engine.resume())
    tick(engine)
    assert engine.halted is None and len(engine.positions()) == 2


def test_pause_garde_les_positions_mais_ne_decide_plus(make):
    engine, _, store = make()
    engine.pause()
    tick(engine)
    assert store.fills() == []


def test_les_limites_restent_actives_en_pause(make):
    engine, market, _ = make()
    tick(engine)
    engine.pause()
    market.marks["AAAUSDT"] *= 0.5
    tick(engine)
    assert engine.halted and engine.positions() == []


def test_fermeture_manuelle(make):
    engine, _, _ = make()
    tick(engine)
    asyncio.run(engine.flatten())
    assert engine.positions() == [] and engine.paused


class RefusingBroker(PaperBroker):
    refuse: set = set()

    def market_order(self, symbol, qty, reduce_only, ticks):
        if symbol in self.refuse:
            raise RuntimeError("refusé par l'exchange")
        return super().market_order(symbol, qty, reduce_only, ticks)


def test_un_ordre_refuse_est_repris_au_passage_suivant(make):
    engine, _, store = make(broker_cls=RefusingBroker)
    engine._broker.refuse = {"BBBUSDT"}
    tick(engine)
    assert sides(engine) == {"AAAUSDT": "long"}
    engine._broker.refuse = set()
    tick(engine)
    assert sides(engine) == {"AAAUSDT": "long", "BBBUSDT": "short"}
    assert len(store.fills()) == 2, "la jambe déjà ouverte ne doit pas être doublée"


def test_une_cloture_refusee_n_est_jamais_declaree_fermee(make):
    """Le défaut de l'ancien moteur : position « fermée » mais ouverte chez Binance."""
    engine, _, store = make(broker_cls=RefusingBroker)
    tick(engine)
    engine._broker.refuse = {"AAAUSDT"}
    with pytest.raises(RuntimeError):
        asyncio.run(engine.flatten())
    assert sides(engine) == {"AAAUSDT": "long"}
    assert any("ENCORE OUVERTES" in e["message"] for e in store.events())


class PartialBroker(PaperBroker):
    def market_order(self, symbol, qty, reduce_only, ticks):
        return super().market_order(symbol, round_step(qty / 2, 0.001), reduce_only, ticks)


def test_une_execution_partielle_est_completee(make):
    engine, _, _ = make(broker_cls=PartialBroker)
    tick(engine)
    assert engine._store.get("last_decision") is None
    first = engine.positions()[0]["notional"]
    tick(engine)
    assert engine.positions()[0]["notional"] > first


def test_ordres_sous_le_minimum_ignores(make):
    engine, _, store = make(balance=3.0)
    tick(engine)
    assert store.fills() == []
    assert any("sous le minimum" in e["message"] for e in store.events())


def test_stop_de_secours(make):
    engine, market, store = make(max_daily_loss=0.5, max_drawdown=0.5)
    tick(engine)
    market.marks["AAAUSDT"] = 70.0  # sous le stop à −25 %
    tick(engine)
    assert "AAAUSDT" not in sides(engine)
    assert any("hors du bot" in e["message"] for e in store.events())


def test_une_panne_reseau_ne_tue_pas_la_boucle(make):
    engine, market, store = make()
    calls = {"n": 0}
    real = market.ticks

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("réseau coupé")
        engine.stop()
        return real()

    market.ticks = flaky
    engine._cfg.poll_seconds = 0.01
    asyncio.run(asyncio.wait_for(engine.run(), 5))
    assert calls["n"] == 2
    assert any("réseau coupé" in e["message"] for e in store.events())


# ── Compte papier ──

def _paper(tmp_path):
    b = PaperBroker(Store(str(tmp_path / "p.db")), 1000.0)
    return b


def test_papier_renversement_et_pnl(tmp_path, monkeypatch):
    monkeypatch.setattr("icarus.live.broker.PAPER_SLIPPAGE", 0.0)
    monkeypatch.setattr("icarus.live.broker.FEE_TAKER", 0.0)
    b, t = _paper(tmp_path), {"X": Tick(100.0, 0.0, int(9e15))}
    b.market_order("X", 2.0, False, t)
    t["X"] = Tick(110.0, 0.0, int(9e15))
    b.market_order("X", -3.0, False, t)
    acc = b.account(t)
    assert acc.equity == pytest.approx(1020.0)
    assert acc.positions["X"].qty == -1.0 and acc.positions["X"].entry == 110.0


def test_papier_reduce_only_ne_retourne_jamais(tmp_path):
    b, t = _paper(tmp_path), {"X": Tick(100.0, 0.0, int(9e15))}
    assert b.market_order("X", -1.0, True, t) == Fill(0.0, 100.0, 0.0)
    b.market_order("X", 1.0, False, t)
    assert b.market_order("X", -5.0, True, t).qty == -1.0
    assert b.account(t).positions == {}


def test_papier_funding_paye_par_le_long(tmp_path, monkeypatch):
    b = _paper(tmp_path)
    now = time.time()
    t = {"X": Tick(100.0, 0.001, int((now + 10) * 1000))}
    b.market_order("X", 1.0, False, t)
    before = b.account(t).equity
    monkeypatch.setattr(time, "time", lambda: now + 20)
    after = b.account({"X": Tick(100.0, 0.001, int((now + 28_800) * 1000))}).equity
    assert after - before == pytest.approx(-0.1)


@pytest.mark.parametrize("qty,step,expected", [
    (0.3, 0.1, 0.3), (-1.2345, 0.001, -1.234), (7.9, 1.0, 7.0), (0.0004, 0.001, 0.0),
    (1234.5, 10.0, 1230.0),
])
def test_round_step(qty, step, expected):
    assert round_step(qty, step) == expected


def test_tout_fermer_interrompt_un_rebalancement(make):
    engine, _, store = make()
    original = engine._order

    async def order_then_pause(*args, **kw):
        await original(*args, **kw)
        engine._store.set("paused", True)  # l'utilisateur appuie après le 1er ordre

    engine._order = order_then_pause
    tick(engine)
    assert len(store.fills()) == 1
    assert store.get("last_decision") is None


def test_un_rebalancement_long_n_est_pas_une_erreur(make):
    engine, _, _ = make()
    engine._started -= 10_000
    tick(engine)
    assert engine.status()["state"] == "running"


def test_arret_pendant_une_panne_au_demarrage(make):
    engine, market, _ = make()

    def down(_symbols):
        raise OSError("pas de réseau")

    market.rules = down

    async def scenario():
        task = asyncio.create_task(engine.run())
        await asyncio.sleep(0.1)
        engine.stop()
        await asyncio.wait_for(task, 2)

    asyncio.run(scenario())
