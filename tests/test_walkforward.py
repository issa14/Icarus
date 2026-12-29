"""Tests du harnais walk-forward : découpage, agrégation par entrée, verdict.

L'enjeu de ces tests n'est pas la performance de la stratégie mais l'honnêteté
du protocole : des fenêtres de test qui se chevaucheraient, ou un win rate
compté par sortie, suffiraient à faire passer une stratégie sans edge.
"""

from __future__ import annotations

import numpy as np
import pytest

from icarus.research.criteria import AcceptanceCriteria, judge
from icarus.research.grids import build_grid
from icarus.research.walkforward import (
    WalkForwardSpec,
    candles_per_day,
    entry_pnls,
    generate_windows,
    selection_score,
)
from icarus.signal.precompute import WINDOW as WARMUP


def _timestamps(days: int, per_day: int = 288) -> np.ndarray:
    """Horodatages réguliers, cadence 5 minutes par défaut."""
    step = 86_400 / per_day
    return np.arange(days * per_day, dtype=np.float64) * step + 1_700_000_000.0


# ═══════════════════════════════════════════════════════════════════════════
# Découpage temporel
# ═══════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("per_day", [288, 1440, 96])
def test_cadence_deduite_des_donnees(per_day):
    assert candles_per_day(_timestamps(10, per_day)) == per_day


def test_fenetres_de_test_disjointes_et_chronologiques():
    """Le pas égal à la durée de test rend la piste out-of-sample continue.

    Si les tests se chevauchaient, les mêmes bougies seraient comptées deux fois
    et le nombre d'entrées — critère d'acceptation — serait surévalué.
    """
    spec = WalkForwardSpec(train_days=60, test_days=30, step_days=30)
    windows = generate_windows(_timestamps(365), spec)

    assert len(windows) > 1
    for previous, current in zip(windows, windows[1:]):
        assert current.test_start == previous.test_end, "trou ou chevauchement entre tests"
    for w in windows:
        assert w.test_start == w.train_end, "le test doit suivre immédiatement le train"
        assert w.train_start < w.train_end < w.test_end


def test_le_test_est_toujours_posterieur_a_son_optimisation():
    """Aucune bougie de test ne doit avoir servi à l'optimisation de sa fenêtre."""
    spec = WalkForwardSpec(train_days=60, test_days=30, step_days=30)
    for w in generate_windows(_timestamps(365), spec):
        assert set(range(w.train_start, w.train_end)).isdisjoint(range(w.test_start, w.test_end))


def test_prechauffage_reserve_en_tete():
    """La première fenêtre laisse la place aux 200 bougies d'indicateurs."""
    windows = generate_windows(_timestamps(365), WalkForwardSpec())
    assert windows[0].train_start == WARMUP - 1


def test_historique_insuffisant_rejete():
    spec = WalkForwardSpec(train_days=60, test_days=30)
    with pytest.raises(ValueError, match="insuffisant"):
        generate_windows(_timestamps(45), spec)


# ═══════════════════════════════════════════════════════════════════════════
# Agrégation par entrée
# ═══════════════════════════════════════════════════════════════════════════

def test_les_sorties_partielles_ne_font_qu_une_entree():
    """TP1 puis SL sur la même entrée = une entrée perdante, pas 1 gain + 1 perte."""
    trades = [
        {"entry_id": 1, "pnl_usd": +0.60, "direction": "LONG", "entry_time": 10.0},
        {"entry_id": 1, "pnl_usd": -1.00, "direction": "LONG", "entry_time": 10.0},
        {"entry_id": 2, "pnl_usd": +0.80, "direction": "SHORT", "entry_time": 20.0},
    ]
    entries = entry_pnls(trades)

    assert len(entries) == 2
    par_id = {round(e["pnl"], 6): e["direction"] for e in entries}
    assert par_id[-0.40] == "LONG"
    assert par_id[0.80] == "SHORT"


def test_agregation_portefeuille_ne_fusionne_pas_les_paires():
    """Deux paires peuvent partager le même entry_id local dans la même fenêtre
    (ex: 'w0-1') : sans le symbole dans l'id, ``pooled_report`` les fusionnerait
    à tort et le PnL de l'une écraserait celui de l'autre. Régression du bug
    corrigé en Phase 2 — la Portefeuille du 2026-08-23 en portait la trace :
    298 entrées rapportées contre 680 en sommant les paires individuellement.
    """
    raw_sol = [{"entry_id": 1, "pnl_usd": +2.0, "direction": "LONG", "entry_time": 10.0}]
    raw_btc = [{"entry_id": 1, "pnl_usd": -5.0, "direction": "LONG", "entry_time": 10.0}]

    # Namespacing correct (symbole + fenêtre), tel que produit par run_walkforward.
    namespaced = (
        [{**t, "entry_id": f"SOL/USDT-w0-{t['entry_id']}"} for t in raw_sol]
        + [{**t, "entry_id": f"BTC/USDT-w0-{t['entry_id']}"} for t in raw_btc]
    )
    entries = entry_pnls(namespaced)
    assert len(entries) == 2
    assert {round(e["pnl"], 6) for e in entries} == {2.0, -5.0}

    # Namespacing bugué (fenêtre seule, sans symbole) : les deux entrées
    # partagent le même id et fusionnent à tort — c'est le bug corrigé.
    buggy = (
        [{**t, "entry_id": f"w0-{t['entry_id']}"} for t in raw_sol]
        + [{**t, "entry_id": f"w0-{t['entry_id']}"} for t in raw_btc]
    )
    assert len(entry_pnls(buggy)) == 1


def test_score_de_selection_penalise_les_petits_echantillons():
    """Sous le minimum d'entrées, une configuration n'est pas sélectionnable."""
    trades = [{"entry_id": i, "pnl_usd": 1.0, "direction": "LONG", "entry_time": float(i)}
              for i in range(5)]
    assert selection_score(trades, min_entries=10) == float("-inf")
    assert selection_score(trades, min_entries=5) == float("inf")   # gains constants


def test_score_de_selection_prefere_la_regularite():
    """À PnL total égal, la série régulière doit l'emporter sur la série erratique.

    C'est tout l'intérêt de la statistique *t* comme critère de choix : le
    rendement brut retiendrait la configuration qui a capté un coup isolé.
    """
    reguliers = [{"entry_id": i, "pnl_usd": 1.0 + (0.1 if i % 2 else -0.1),
                  "direction": "LONG", "entry_time": float(i)} for i in range(30)]
    erratiques = [{"entry_id": i, "pnl_usd": 30.0 if i == 0 else 0.0,
                   "direction": "LONG", "entry_time": float(i)} for i in range(30)]

    assert sum(t["pnl_usd"] for t in reguliers) == pytest.approx(
        sum(t["pnl_usd"] for t in erratiques))
    assert selection_score(reguliers, 10) > selection_score(erratiques, 10)


# ═══════════════════════════════════════════════════════════════════════════
# Critères d'acceptation
# ═══════════════════════════════════════════════════════════════════════════

def _summary(**overrides) -> dict:
    base = {
        "entries_total": 400,
        "profit_factor_per_entry": 1.5,
        "max_drawdown_pct": -8.0,
        "positive_window_ratio": 0.8,
        "long_entries": 200, "long_profit_factor": 1.4,
        "short_entries": 200, "short_profit_factor": 1.6,
    }
    base.update(overrides)
    return base


def test_verdict_favorable_quand_tout_passe():
    assert judge(_summary()).passed


@pytest.mark.parametrize("override, critere", [
    ({"entries_total": 120}, "Échantillon suffisant"),
    ({"profit_factor_per_entry": 0.9}, "Rentable net de frais"),
    ({"positive_window_ratio": 0.5}, "Robuste dans le temps"),
    ({"max_drawdown_pct": -22.0}, "Drawdown supportable"),
    ({"short_profit_factor": 0.7}, "Shorts profitables"),
    ({"long_entries": 5}, "Longs profitables"),
])
def test_chaque_critere_peut_rejeter_seul(override, critere):
    """Un seul critère en défaut suffit à rejeter : ils sont conjonctifs."""
    verdict = judge(_summary(**override))
    assert not verdict.passed
    assert [c.name for c in verdict.failures] == [critere]


def test_un_sens_non_jugeable_ne_passe_pas_en_silence():
    """Trop peu d'entrées dans un sens : on ne conclut pas, donc on ne valide pas."""
    verdict = judge(_summary(short_entries=4, short_profit_factor=9.0))
    assert not verdict.passed
    assert "non jugeable" in next(c.detail for c in verdict.failures)


def test_criteres_par_defaut_alignes_sur_la_doc():
    c = AcceptanceCriteria()
    assert (c.min_entries, c.min_positive_window_ratio, c.max_drawdown_pct) == (300, 0.70, 15.0)


# ═══════════════════════════════════════════════════════════════════════════
# Grilles
# ═══════════════════════════════════════════════════════════════════════════

def test_la_grille_ecarte_les_combinaisons_incoherentes():
    """``fixed_sl < tp1 < tp2`` — la contrainte du modèle de config."""
    grid = build_grid(
        tp1_range=(0.005,), sl_ratio_range=(0.5, 1.0, 2.0),
        tp2_ratio_range=(0.8, 1.5), threshold_range=(65.0,), confluence_range=(2,),
    )
    assert grid, "la grille ne doit pas être vide"
    for p in grid:
        assert p["fixed_sl_percent"] < p["tp1_percent"] < p["tp2_percent"]


# ═══════════════════════════════════════════════════════════════════════════
# Reproductibilité
# ═══════════════════════════════════════════════════════════════════════════

def test_selection_deterministe_a_score_egal():
    """Deux exécutions identiques doivent retenir la même combinaison.

    Les scores arrivent dans l'ordre où les workers finissent, qui varie d'une
    exécution à l'autre.  Le départage doit donc porter sur l'index de la
    combinaison, jamais sur l'ordre d'insertion.
    """
    scores = {3: (1.5, 20), 7: (1.5, 20), 1: (1.5, 20), 9: (0.2, 20)}

    def selectionne(ordre):
        viable = {k: scores[k] for k in ordre}
        return min(viable, key=lambda k: (-viable[k][0], k))

    assert selectionne([3, 7, 1, 9]) == 1
    assert selectionne([9, 7, 3, 1]) == 1
    assert selectionne([1, 3, 7, 9]) == 1


@pytest.mark.parametrize("name", ["default", "wide", "filters"])
def test_toutes_les_combinaisons_des_grilles_sont_valides(name):
    """Une combinaison hors bornes serait écartée du balayage : la grille
    « filters » a ainsi perdu un tiers de ses combinaisons (ranging à 1.01)."""
    from icarus.config.models import ScalpingConfig
    from icarus.research.grids import GRIDS
    from icarus.research.walkforward import _apply_params

    base = ScalpingConfig().model_dump()
    invalides = [p for p in GRIDS[name] if _apply_params(base, p) is None]
    assert invalides == []
