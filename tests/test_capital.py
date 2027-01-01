"""Capital alloué : sur un compte partagé, le bot ne compte que ce qui est à lui."""

from __future__ import annotations

import asyncio
import time

import pytest

from icarus.config.models import BaseConfig, ExchangeConfig, PortfolioConfig
from icarus.live import broker as broker_module
from icarus.live.broker import BinanceBroker
from icarus.live.capital import PAGE, CapitalLedger
from icarus.live.engine import LiveEngine
from icarus.live.market import Tick
from icarus.live.store import Store
from main import build_broker, database_path
from tests.test_live_engine import SYMBOLS, FakeMarket

T0 = 1_800_000_000_000
MINE, OTHER = "AAAUSDT", "ZZZUSDT"
TICKS = {MINE: Tick(100.0, 0.0, 0)}


class FakeExchange:
    """Compte Binance réduit à son solde, ses positions, ses exécutions et son registre."""

    def __init__(self, wallet=4000.0):
        self.wallet, self.positions, self.trades, self.funding, self.now = wallet, {}, [], [], T0
        self.touched = []
        self.delay = 0  # relectures avant publication des exécutions en attente

    def trade(self, symbol, qty, pnl=0.0, fee=0.0, asset="USDT", unrealized=0.0):
        self.now += 1000
        self.wallet += pnl - (fee if asset == "USDT" else 0)
        have = self.positions.pop(symbol, (0.0, 0.0))[0] + qty
        if abs(have) > 1e-9:
            self.positions[symbol] = (have, unrealized)
        self.trades.append({
            "id": str(len(self.trades) + 1), "symbol": symbol, "side": "BUY" if qty > 0 else "SELL",
            "qty": str(abs(qty)), "realizedPnl": str(pnl), "commission": str(fee),
            "commissionAsset": asset, "time": str(self.now)})

    def fund(self, symbol, amount):
        self.now += 1000
        self.wallet += amount
        self.funding.append({"symbol": symbol, "incomeType": "FUNDING_FEE", "income": str(amount),
                             "asset": "USDT", "time": str(self.now), "tranId": str(len(self.funding))})

    def load_markets(self): ...
    def fetch_position_mode(self, *_): return {"hedged": False}
    def fetch_time(self): return self.now
    def set_margin_mode(self, _mode, u): self.touched.append(u)
    def set_leverage(self, _n, u): self.touched.append(u)

    def fetch_positions(self, symbols=None):
        return [{"contracts": abs(q), "contractSize": 1, "side": "long" if q > 0 else "short",
                 "entryPrice": 100.0, "info": {"symbol": s}} for s, (q, _) in self.positions.items()
                if symbols is None or f"{s.removesuffix('USDT')}/USDT:USDT" in symbols]

    def fetch_balance(self):
        return {"info": {
            "totalMarginBalance": str(self.wallet + sum(u for _, u in self.positions.values())),
            "assets": [{"asset": "USDT", "walletBalance": str(self.wallet)},
                       {"asset": "BTC", "walletBalance": "0.01"}],
            "positions": [{"symbol": s, "positionAmt": str(q), "unrealizedProfit": str(u)}
                          for s, (q, u) in self.positions.items()]}}

    def fapiPrivateGetUserTrades(self, p):
        assert not {"fromId", "startTime"} <= set(p), "Binance refuse les deux ensemble"
        if self.delay:
            self.delay -= 1
            return []
        rows = [t for t in self.trades if t["symbol"] == p["symbol"]
                and int(t["id"]) >= p.get("fromId", 0) and int(t["time"]) >= p.get("startTime", 0)]
        return rows[:p["limit"]]

    def fapiPrivateGetIncome(self, p):
        assert p["incomeType"] == "FUNDING_FEE"
        return [r for r in self.funding if int(r["time"]) >= p["startTime"]][:p["limit"]]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(broker_module, "TRADE_WAITS", (0, 0))
    monkeypatch.setattr(broker_module, "FUNDING_EVERY", 0)
    monkeypatch.setattr(time, "time", lambda: T0 / 1000 + 3600)
    store = Store(str(tmp_path / "c.db"))

    def _make(x=None, capital=500.0):
        b = BinanceBroker(ExchangeConfig(), 5, CapitalLedger(store, capital, [MINE]))
        b._x = x or FakeExchange()
        return b, b._x
    return _make


def equity(b):
    return b.account(TICKS).equity


def test_seul_le_resultat_du_bot_compte(setup):
    b, x = setup()
    x.positions[OTHER] = (10.0, 250.0)
    b.prepare([MINE], {})
    assert equity(b) == 500.0
    x.trade(OTHER, -4.0, pnl=-800.0)
    x.fund(OTHER, -0.87)
    x.wallet += 1000  # dépôt
    assert equity(b) == pytest.approx(500.0)
    x.trade(MINE, 2.0, fee=0.5)
    x.trade(MINE, -1.0, pnl=12.0, fee=0.25, unrealized=-3.0)
    x.fund(MINE, 0.1)
    assert equity(b) == pytest.approx(500 - 0.5 + 12 - 0.25 + 0.1 - 3)


def test_rien_n_est_compte_deux_fois_ni_perdu_au_redemarrage(setup):
    b, x = setup()
    b.prepare([MINE], {})
    x.trade(MINE, 1.0, fee=1.0)
    x.fund(MINE, 0.5)
    assert equity(b) == equity(b) == pytest.approx(499.5)
    x.trade(MINE, 1.0, fee=1.0, unrealized=2.0)
    reborn, _ = setup(x)
    reborn.prepare([MINE], {})  # sa propre position : il la reprend, sans refuser
    assert equity(reborn) == pytest.approx(500.5)


def test_attend_la_publication_d_une_execution(setup):
    b, x = setup()
    b.prepare([MINE], {})
    equity(b)
    x.trade(MINE, 1.0)
    equity(b)
    x.trade(MINE, -1.0, pnl=-30.0)
    x.delay = 2
    assert equity(b) == pytest.approx(470.0)


def test_une_execution_introuvable_bloque_au_lieu_de_mentir(setup):
    b, x = setup()
    b.prepare([MINE], {})
    x.trade(MINE, 1.0)
    x.delay = 99
    with pytest.raises(RuntimeError, match="non publiées par Binance : AAAUSDT"):
        equity(b)
    x.delay = 0
    assert equity(b) == 500.0


def test_un_aller_retour_invisible_est_repris_par_le_balayage(setup):
    b, x = setup()
    b.prepare([MINE], {})
    equity(b)
    x.trade(MINE, 1.0)
    x.trade(MINE, -1.0, pnl=-7.0)
    b._sweep_at = 0.0
    assert equity(b) == pytest.approx(493.0)


def test_plusieurs_pages(setup):
    b, x = setup()
    b.prepare([MINE], {})
    for _ in range(PAGE + 5):
        x.trade(MINE, 0.1)
        x.fund(MINE, 0.01)
    assert equity(b) == pytest.approx(500 + 0.01 * (PAGE + 5))


def test_le_funding_inscrit_en_retard_est_repris(setup):
    b, x = setup()
    b.prepare([MINE], {})
    x.fund(MINE, -0.3)
    late = x.funding.pop()
    x.fund(OTHER, 5.0)
    assert equity(b) == 500.0
    x.funding.insert(0, late)
    assert equity(b) == equity(b) == pytest.approx(499.7)


def test_les_frais_en_bnb_ne_faussent_pas_les_dollars(setup):
    b, x = setup()
    b.prepare([MINE], {})
    x.trade(MINE, 1.0, fee=0.001, asset="BNB")
    assert equity(b) == 500.0


def test_refuse_une_position_deja_ouverte_sans_rien_toucher(setup):
    b, x = setup()
    x.positions[MINE] = (1.0, 0.0)
    with pytest.raises(ValueError, match="déjà ouverte sur AAAUSDT"):
        b.prepare([MINE], {})
    assert x.touched == [] and not b._ledger.opened


def test_refuse_un_solde_insuffisant(setup):
    b, _ = setup(FakeExchange(wallet=300.0))
    with pytest.raises(ValueError, match="inférieur au capital"):
        b.prepare([MINE], {})


def test_la_limite_de_perte_porte_sur_le_capital_alloue(setup, tmp_path):
    """25 $ de perte : 5 % des 500 $ alloués, mais 0,6 % du compte."""
    b, x = setup()
    engine = LiveEngine(PortfolioConfig(symbols=SYMBOLS), b, FakeMarket(), Store(str(tmp_path / "e.db")))
    engine.pause()
    asyncio.run(engine._prepare())
    asyncio.run(engine.tick())
    x.trade(OTHER, 1.0, pnl=-200.0)
    asyncio.run(engine.tick())
    assert engine.halted is None, "la perte d'un autre n'arrête pas le bot"
    x.trade(MINE, 1.0)
    x.trade(MINE, -1.0, pnl=-26.0)
    b._sweep_at = 0.0
    asyncio.run(engine.tick())
    assert "perte du jour" in engine.halted
    assert engine.settings()["capital"] == 500


def test_sans_capital_rien_ne_change():
    b = BinanceBroker(ExchangeConfig(), 5)
    b._x, b._symbols = FakeExchange(), [MINE]
    b._x.positions[OTHER] = (1.0, 50.0)
    assert equity(b) == 4050.0 and b.capital is None


def test_configuration(tmp_path):
    with pytest.raises(ValueError, match="paper_balance"):
        PortfolioConfig(capital=500)
    cfg = BaseConfig(portfolio=PortfolioConfig(broker="binance", capital=500, db_path="x.db"))
    assert database_path(cfg) == "x_demo_500.db"
    assert build_broker(cfg, Store(str(tmp_path / "m.db"))).capital == 500
    cfg.portfolio.capital = None
    assert database_path(cfg) == "x_demo.db"
