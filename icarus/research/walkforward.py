"""icarus.research.walkforward — Validation walk-forward glissante.

Pourquoi remplacer le split In-Sample / Out-of-Sample
────────────────────────────────────────────────────
``run_optimizer_oos.py`` coupe l'historique en deux : on optimise sur les 70 %
anciens, on valide sur les 30 % récents.  Le défaut est qu'on ne mesure alors
qu'**un seul** passage à l'aveugle, sur **une seule** période de marché.  Un jeu
de paramètres peut très bien passer parce que ce trimestre-là lui convenait.

Le walk-forward glissant répète l'exercice : on optimise sur ``train_days``, on
teste sur les ``test_days`` suivants, on décale de ``step_days``, et on
recommence.  On obtient une dizaine de verdicts indépendants au lieu d'un, et
surtout une **piste out-of-sample continue** : chaque fenêtre de test est
postérieure à son optimisation et disjointe des autres, si bien que leur
concaténation se lit comme un vrai historique de trading.

C'est ce qui permet de répondre à « robuste sur ≥ 70 % des fenêtres » plutôt
qu'au seul « positif en moyenne », qu'une unique fenêtre faste suffit à valider.

Ce que le harnais ne fait pas
─────────────────────────────
Chaque fenêtre repart du capital initial : le capital ne compose pas d'une
fenêtre à l'autre.  C'est délibéré — sinon une fenêtre chanceuse gonflerait la
taille des positions de toutes les suivantes, et le résultat final mesurerait
surtout l'ordre des fenêtres.
"""

from __future__ import annotations

import logging
import math
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

import numpy as np

from icarus.backtest.futures_engine import FuturesBacktestEngine
from icarus.backtest.metrics import compute_metrics
from icarus.config.models import ScalpingConfig
from icarus.core.types import Candle
from icarus.research.criteria import AcceptanceCriteria, Verdict, judge
from icarus.signal.precompute import WINDOW as WARMUP_CANDLES

logger = logging.getLogger(__name__)

INITIAL_BALANCE = 100.0


# ═══════════════════════════════════════════════════════════════════════════
# Découpage temporel
# ═══════════════════════════════════════════════════════════════════════════

@dataclass(frozen=True)
class WalkForwardSpec:
    """Géométrie du découpage glissant."""

    train_days: int = 60
    test_days: int = 30
    step_days: int = 30
    min_train_entries: int = 10
    """En dessous, une configuration n'est pas sélectionnable sur la fenêtre
    d'optimisation : son score serait du bruit."""


@dataclass(frozen=True)
class Window:
    """Une fenêtre : indices globaux, bornes de fin exclues."""

    index: int
    train_start: int
    train_end: int
    test_start: int
    test_end: int

    def describe(self, timestamps: np.ndarray) -> str:
        import datetime as _dt

        def d(i: int) -> str:
            return _dt.datetime.utcfromtimestamp(float(timestamps[i])).strftime("%Y-%m-%d")

        return (f"#{self.index:<2} train {d(self.train_start)}→{d(self.train_end - 1)}  "
                f"test {d(self.test_start)}→{d(self.test_end - 1)}")


def candles_per_day(timestamps: np.ndarray) -> int:
    """Déduit la cadence des bougies de l'historique lui-même.

    Plus fiable que de faire confiance au nom du timeframe : c'est la donnée
    réelle qui décide, et un CSV mal nommé se verrait immédiatement.
    """
    if len(timestamps) < 2:
        raise ValueError("Historique trop court pour déduire la cadence")
    step = float(np.median(np.diff(timestamps)))
    if step <= 0:
        raise ValueError("Horodatages non croissants")
    return max(1, int(round(86_400.0 / step)))


def generate_windows(timestamps: np.ndarray, spec: WalkForwardSpec) -> list[Window]:
    """Découpe l'historique en fenêtres train/test glissantes et disjointes.

    Les fenêtres de test se suivent sans se recouvrir dès que
    ``step_days == test_days`` — condition pour que leur concaténation soit une
    piste out-of-sample continue.
    """
    per_day = candles_per_day(timestamps)
    train_len = spec.train_days * per_day
    test_len = spec.test_days * per_day
    step = spec.step_days * per_day
    n = len(timestamps)

    windows: list[Window] = []
    # La toute première bougie évaluable est décalée du préchauffage : les
    # indicateurs exigent une fenêtre de 200 bougies pleine.
    train_start = WARMUP_CANDLES - 1
    while True:
        train_end = train_start + train_len
        test_start = train_end
        test_end = test_start + test_len
        if test_end > n:
            break
        windows.append(Window(len(windows), train_start, train_end, test_start, test_end))
        train_start += step

    if not windows:
        raise ValueError(
            f"Historique insuffisant : {n} bougies pour {spec.train_days}+{spec.test_days} "
            f"jours à {per_day} bougies/jour (plus {WARMUP_CANDLES} de préchauffage)"
        )
    return windows


# ═══════════════════════════════════════════════════════════════════════════
# Agrégation par entrée
# ═══════════════════════════════════════════════════════════════════════════

def entry_pnls(trades: Sequence[dict]) -> list[dict]:
    """Regroupe les sorties par entrée.

    Une entrée produit plusieurs lignes de trade (clôture partielle au TP1 puis
    solde au TP2 ou au SL).  Les juger séparément gonfle le win rate ; on somme
    donc le PnL par ``entry_id``.
    """
    grouped: dict = {}
    for t in trades:
        eid = t.get("entry_id")
        if eid is None:
            continue
        e = grouped.setdefault(eid, {"pnl": 0.0, "direction": t.get("direction"),
                                     "entry_time": t.get("entry_time", 0.0)})
        e["pnl"] += t["pnl_usd"]
    return list(grouped.values())


def selection_score(trades: Sequence[dict], min_entries: int) -> float:
    """Score de sélection sur la fenêtre d'optimisation.

    C'est la statistique *t* du PnL par entrée : ``moyenne / écart-type × √n``.

    Le rendement brut ne convient pas comme critère de choix — il récompense la
    configuration qui a capté un mouvement isolé.  La statistique *t* récompense
    la régularité et pénalise mécaniquement les petits échantillons, ce qui est
    exactement ce qu'on veut d'un critère de sélection destiné à généraliser.
    """
    pnls = [e["pnl"] for e in entry_pnls(trades)]
    n = len(pnls)
    if n < min_entries:
        return float("-inf")
    arr = np.asarray(pnls, dtype=np.float64)
    std = float(arr.std(ddof=1)) if n > 1 else 0.0
    if std <= 1e-12:
        return float("-inf") if arr.mean() <= 0 else float("inf")
    return float(arr.mean() / std * math.sqrt(n))


# ═══════════════════════════════════════════════════════════════════════════
# Exécution
# ═══════════════════════════════════════════════════════════════════════════

def run_slice(
    config: ScalpingConfig,
    candles: Sequence[Candle],
    symbol: str,
    start: int,
    end: int,
) -> list[dict]:
    """Rejoue la stratégie sur ``candles[start:end]``, préchauffage compris.

    Le moteur reçoit les 200 bougies qui précèdent ``start`` pour que le premier
    signal évalué dispose d'une fenêtre d'indicateurs pleine — identique à celle
    dont disposerait le bot en live.
    """
    lo = start - (WARMUP_CANDLES - 1)
    if lo < 0:
        raise ValueError(f"Préchauffage indisponible : start={start} < {WARMUP_CANDLES - 1}")
    engine = FuturesBacktestEngine(config)
    result = engine.run(
        None, symbol,
        initial_balance=INITIAL_BALANCE,
        candles=list(candles[lo:end]),
        start_index=WARMUP_CANDLES - 1,
    )
    return result.trades


@dataclass
class WindowResult:
    """Ce qu'une fenêtre a produit : le choix fait, et ce qu'il a donné à l'aveugle."""

    window: Window
    best_params: dict
    train_score: float
    train_entries: int
    test_trades: list[dict] = field(default_factory=list)
    test_entries: int = 0
    test_pnl: float = 0.0

    @property
    def traded(self) -> bool:
        """Une fenêtre sans entrée ne dit rien : elle ne doit pas compter comme un échec."""
        return self.test_entries > 0

    @property
    def positive(self) -> bool:
        return self.traded and self.test_pnl > 0


@dataclass
class WalkForwardReport:
    """Résultat complet : fenêtre par fenêtre, puis la piste out-of-sample recollée."""

    symbol: str
    spec: WalkForwardSpec
    windows: list[WindowResult]
    oos_metrics: dict
    summary: dict
    verdict: Verdict

    @property
    def positive_window_ratio(self) -> float:
        traded = [w for w in self.windows if w.traded]
        if not traded:
            return 0.0
        return sum(1 for w in traded if w.positive) / len(traded)


# ── Workers (au niveau module : ProcessPoolExecutor doit pouvoir les pickler) ──

_CANDLE_CACHE: dict[str, list[Candle]] = {}


def _load_candles_cached(csv_path: str) -> list[Candle]:
    """Charge le CSV une seule fois par processus.

    Le walk-forward rejoue des milliers de fois la même série ; la relire à
    chaque combinaison coûterait plus cher que les backtests eux-mêmes.
    """
    cached = _CANDLE_CACHE.get(csv_path)
    if cached is None:
        cached = load_candles(Path(csv_path))
        _CANDLE_CACHE[csv_path] = cached
    return cached


def _train_worker(args: tuple) -> tuple[int, int, float, int]:
    """Évalue une combinaison sur une fenêtre d'optimisation."""
    csv_path, symbol, win_index, start, end, base_dict, params, min_entries = args
    for name in ("icarus.signal.engine", "icarus.signal.scoring", "icarus.backtest.futures_engine"):
        logging.getLogger(name).setLevel(logging.ERROR)

    candles = _load_candles_cached(csv_path)
    config = _apply_params(base_dict, params)
    if config is None:
        return win_index, -1, float("-inf"), 0

    trades = run_slice(config, candles, symbol, start, end)
    return win_index, _param_key(params), selection_score(trades, min_entries), len(entry_pnls(trades))


def _apply_params(base_dict: dict, params: dict) -> Optional[ScalpingConfig]:
    """Construit une config à partir des paramètres, ou ``None`` si incohérente.

    Les contraintes croisées (``fixed_sl < tp1 < tp2``) éliminent une partie de
    la grille ; on les laisse Pydantic les faire respecter plutôt que de les
    dupliquer ici.
    """
    merged = {**base_dict, **params}
    merged.pop("__index__", None)
    try:
        return ScalpingConfig(**merged)
    except Exception:
        return None


def _param_key(params: dict) -> int:
    """Index stable d'une combinaison, pour l'échanger entre processus."""
    return params["__index__"]


def load_candles(csv_path: Path) -> list[Candle]:
    """Charge un CSV OHLCV en bougies, triées par horodatage croissant."""
    import csv as _csv

    candles: list[Candle] = []
    with open(csv_path, "r") as f:
        for row in _csv.DictReader(f):
            candles.append(Candle(
                timestamp_ms=int(row["timestamp_ms"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                volume=float(row["volume"]),
                is_closed=True,
            ))
    candles.sort(key=lambda c: c.timestamp_ms)
    return candles


def run_walkforward(
    csv_path: Path,
    symbol: str,
    base_config: ScalpingConfig,
    grid: Sequence[dict],
    spec: Optional[WalkForwardSpec] = None,
    criteria: Optional[AcceptanceCriteria] = None,
    workers: int = 1,
    progress: bool = True,
) -> WalkForwardReport:
    """Déroule le walk-forward complet sur un symbole.

    Pour chaque fenêtre : on score toute la grille sur la partie optimisation,
    on retient la meilleure combinaison, et on la rejoue **une seule fois** sur
    la partie test, jamais vue.  Les trades de test sont ensuite concaténés en
    une piste out-of-sample continue, qui est ce que le juge examine.
    """
    spec = spec or WalkForwardSpec()
    candles = load_candles(csv_path)
    timestamps = np.array([c.timestamp for c in candles], dtype=np.float64)
    windows = generate_windows(timestamps, spec)

    indexed_grid = [{**p, "__index__": i} for i, p in enumerate(grid)]
    base_dict = base_config.model_dump()

    # Une combinaison invalide est écartée, mais jamais en silence : une borne
    # Pydantic mal réglée a déjà amputé une grille d'un tiers sans que rien ne
    # le signale.
    rejected = sum(1 for p in indexed_grid if _apply_params(base_dict, p) is None)
    if rejected:
        logger.warning("   %s — %d/%d combinaisons rejetées par la validation",
                       symbol, rejected, len(indexed_grid))

    logger.info(
        "Walk-forward %s — %d fenêtres × %d combinaisons (%d/%d/%d jours)",
        symbol, len(windows), len(indexed_grid),
        spec.train_days, spec.test_days, spec.step_days,
    )

    tasks = [
        (str(csv_path), symbol, w.index, w.train_start, w.train_end,
         base_dict, params, spec.min_train_entries)
        for w in windows
        for params in indexed_grid
    ]

    # score[fenêtre][combinaison] → (score, entrées)
    scores: dict[int, dict[int, tuple[float, int]]] = {w.index: {} for w in windows}

    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_train_worker, t) for t in tasks]
            for done, fut in enumerate(as_completed(futures), 1):
                win_index, key, score, n = fut.result()
                if key >= 0:
                    scores[win_index][key] = (score, n)
                if progress and done % max(1, len(tasks) // 20) == 0:
                    logger.info("   optimisation %d/%d", done, len(tasks))
    else:
        for done, t in enumerate(tasks, 1):
            win_index, key, score, n = _train_worker(t)
            if key >= 0:
                scores[win_index][key] = (score, n)
            if progress and done % max(1, len(tasks) // 20) == 0:
                logger.info("   optimisation %d/%d", done, len(tasks))

    # ── Sélection puis test à l'aveugle, fenêtre par fenêtre ──
    results: list[WindowResult] = []
    for w in windows:
        window_scores = scores[w.index]
        viable = {k: v for k, v in window_scores.items() if v[0] > float("-inf")}
        if not viable:
            logger.warning("   %s — aucune combinaison viable, fenêtre ignorée", w.describe(timestamps))
            continue

        # Départage déterministe : à score égal, la plus petite combinaison de la
        # grille l'emporte.  Sans cela l'arbitrage dépendrait de l'ordre d'arrivée
        # des workers, et deux exécutions identiques ne donneraient pas le même
        # résultat — inacceptable pour un harnais de recherche.
        best_key = min(viable, key=lambda k: (-viable[k][0], k))
        best_score, best_n = viable[best_key]
        best_params = {k: v for k, v in indexed_grid[best_key].items() if k != "__index__"}

        config = _apply_params(base_dict, best_params)
        test_trades = run_slice(config, candles, symbol, w.test_start, w.test_end)
        # Les identifiants d'entrée sont relatifs à chaque run : on les préfixe
        # par le symbole et la fenêtre pour que la concaténation ne fusionne pas
        # deux entrées.  Le symbole est indispensable ici : plusieurs paires
        # partagent les mêmes indices de fenêtre (0 à N-1), donc sans lui deux
        # entrées sans rapport de paires différentes peuvent porter le même id
        # et se faire fusionner par erreur au moment de l'agrégation portefeuille.
        for t in test_trades:
            t["entry_id"] = f"{symbol}-w{w.index}-{t['entry_id']}"
            t["window"] = w.index
            t["symbol"] = symbol

        entries = entry_pnls(test_trades)
        results.append(WindowResult(
            window=w,
            best_params=best_params,
            train_score=best_score,
            train_entries=best_n,
            test_trades=test_trades,
            test_entries=len(entries),
            test_pnl=sum(e["pnl"] for e in entries),
        ))
        if progress:
            logger.info(
                "   %s → %d entrées, PnL %+.2f $ (t=%.2f sur %d entrées d'optimisation)",
                w.describe(timestamps), len(entries),
                sum(e["pnl"] for e in entries), best_score, best_n,
            )

    return build_report(symbol, spec, results, criteria)


def build_report(
    symbol: str,
    spec: WalkForwardSpec,
    results: Sequence[WindowResult],
    criteria: Optional[AcceptanceCriteria] = None,
    initial_balance: float = INITIAL_BALANCE,
) -> WalkForwardReport:
    """Recolle les fenêtres de test en une piste continue et rend le verdict.

    ``initial_balance`` doit refléter le capital réellement engagé.  En agrégeant
    plusieurs symboles, chacun a dimensionné ses positions sur *son propre*
    compte : rapporter la somme de leurs PnL à un seul compte reviendrait à
    présenter un portefeuille à effet de levier multiple, et gonflerait rendement
    comme drawdown d'autant.
    """
    pooled = [t for r in results for t in r.test_trades]
    pooled.sort(key=lambda t: t.get("entry_time", 0.0))

    metrics = compute_metrics(pooled, initial_balance=initial_balance)

    # Le ratio de robustesse se mesure sur les fenêtres qui ont effectivement
    # tradé : une fenêtre sans entrée n'est ni une réussite ni un échec, et la
    # compter comme perdante mélangerait manque de fréquence et manque d'edge —
    # deux problèmes distincts.  Le manque de fréquence est déjà sanctionné par
    # le critère d'échantillon.
    traded = [r for r in results if r.traded]
    ratio = (sum(1 for r in traded if r.positive) / len(traded)) if traded else 0.0

    summary = {
        **metrics,
        "positive_window_ratio": ratio,
        "windows_total": len(results),
        "windows_traded": len(traded),
        "windows_positive": sum(1 for r in traded if r.positive),
    }
    verdict = judge(summary, criteria)

    return WalkForwardReport(
        symbol=symbol,
        spec=spec,
        windows=list(results),
        oos_metrics=metrics,
        summary=summary,
        verdict=verdict,
    )


def pooled_report(
    reports: Iterable[WalkForwardReport],
    spec: WalkForwardSpec,
    criteria: Optional[AcceptanceCriteria] = None,
) -> WalkForwardReport:
    """Agrège plusieurs symboles en un seul verdict.

    Un edge doit tenir sur le portefeuille, pas seulement sur la paire qui lui
    convenait le mieux : c'est cette agrégation qui est le juge de référence.
    """
    reports = list(reports)
    all_windows = [w for r in reports for w in r.windows]
    # Chaque symbole a tradé son propre compte : le capital du portefeuille est
    # leur somme, pas celui d'un seul.
    return build_report(
        "PORTEFEUILLE", spec, all_windows, criteria,
        initial_balance=INITIAL_BALANCE * max(len(reports), 1),
    )
