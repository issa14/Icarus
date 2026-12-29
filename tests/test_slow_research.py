"""Banc de recherche lent : absence de fuite du futur, coûts, découpage en trades."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from icarus.research.slow import evaluate, simulate, trades
from icarus.strategy.core import FAMILIES, Panel, build_panel, to_weights


def _panel(close: np.ndarray, funding=None) -> Panel:
    idx = pd.date_range("2024-01-01", periods=len(close), freq="4h")
    c = pd.DataFrame(close, idx, [f"S{i}" for i in range(close.shape[1])])
    f = pd.DataFrame(0.0 if funding is None else funding, idx, c.columns)
    return Panel(c, c * 1.001, c * 0.999, c * 0 + 1.0, f)


def _walk(n=1500, k=5, seed=0) -> np.ndarray:
    r = np.random.default_rng(seed).normal(0, 0.01, (n, k))
    return 100 * np.exp(r.cumsum(axis=0))


@pytest.mark.parametrize("name", sorted(FAMILIES))
def test_aucune_famille_ne_lit_le_futur(name):
    """Modifier les prix après t ne doit pas changer les poids jusqu'à t."""
    close, cut = _walk(), 1000
    altered = close.copy()
    altered[cut:] *= np.linspace(1, 3, len(close) - cut)[:, None]
    a, b = _panel(close), _panel(altered)
    wa = to_weights(FAMILIES[name](a), a).iloc[:cut]
    wb = to_weights(FAMILIES[name](b), b).iloc[:cut]
    pd.testing.assert_frame_equal(wa, wb)


def test_la_decision_ne_gagne_que_la_bougie_suivante():
    p = _panel(np.array([[100.0], [110.0], [121.0], [121.0]]))
    w = pd.DataFrame([[0.0], [1.0], [0.0], [0.0]], p.close.index, p.close.columns)
    assert simulate(w, p, cost=0.0)["S0"].tolist() == pytest.approx([0, 0, 0.1, 0])


def test_couts_et_funding():
    p = _panel(np.full((4, 1), 100.0), funding=np.array([[0], [0], [0.001], [0.0]]))
    w = pd.DataFrame([[0.0], [-1.0], [0.0], [0.0]], p.close.index, p.close.columns)
    pnl = simulate(w, p, cost=0.01)["S0"].tolist()
    # Le short encaisse 0,1 % de funding, paie 1 % à l'entrée puis 1 % à la sortie.
    assert pnl == pytest.approx([0, 0, 0.001 - 0.01, -0.01])


def test_un_trade_porte_son_cout_de_sortie():
    p = _panel(np.full((5, 1), 100.0))
    w = pd.DataFrame([[0.0], [1.0], [1.0], [0.0], [0.0]], p.close.index, p.close.columns)
    pnl = simulate(w, p, cost=0.01)
    tr = trades(w, pnl)
    assert len(tr) == 1
    assert tr.pnl[0] == pytest.approx(-0.02) == pytest.approx(pnl.sum().sum())


def test_du_bruit_pur_ne_rapporte_rien():
    """Sur des marches aléatoires, aucune famille ne doit être rentable en moyenne."""
    sharpes = []
    for seed in range(8):
        p = _panel(_walk(seed=seed))
        sharpes.append(evaluate(to_weights(FAMILIES["tsmom_ens"](p), p), p)["sharpe_ratio"])
    assert np.mean(sharpes) < 0.5


def test_une_bougie_incomplete_est_ecartee():
    idx = pd.date_range("2024-01-01", periods=10, freq="1h")  # 2 bougies 4h + 2 heures
    df = pd.DataFrame({k: 1.0 for k in ("open", "high", "low", "close", "volume")}, idx)
    p = build_panel({"A": df}, {"A": pd.Series(dtype=float, index=pd.DatetimeIndex([]))}, "4h")
    assert len(p.close) == 2
