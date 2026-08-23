# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projet

> **Refonte v4 en cours.** Lire `docs/STRATEGIE.md` avant toute modification de la stratégie
> ou du backtest : il porte les décisions d'architecture, les critères d'acceptation et la
> baseline mesurée. Le projet devient un backend 24/7 piloté par une app Android Kotlin.

Icarus v3.1 — bot de scalping intraday **100% Futures USDS-M** (Binance, via CCXT + WebSocket).
Le mode Spot a été retiré en v3.1 : il n'y a plus de flag `exchange.futures`, le bot est
implicitement Futures. Docs, docstrings et commits sont en français ; le code et les noms de
symboles sont en anglais.

## Commandes

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml     # config.yaml est gitignoré (contient les clés API)

# Bot live / sandbox (exchange.sandbox: true → demo-fapi.binance.com)
python main.py [--config config.yaml] [--log-level DEBUG]
python main.py --generate-config       # écrit un config.yaml d'exemple et quitte

# Tests (CI : Python 3.11 et 3.12)
python -m pytest tests/ -v --tb=short
python -m pytest tests/test_scoring.py::test_name -v    # un seul test

# Lint (mêmes options que la CI)
ruff check icarus/ --ignore E501,E402

# Données historiques → icarus/cache/<SAFE_SYMBOL>_<tf>_<days>d.csv
python scripts/download_data.py --symbols SOL/USDT,DOGE/USDT --days 30 --timeframe 5m

# Backtest Futures (télécharge le CSV manquant tout seul)
python run_backtest_futures.py --symbol SOL/USDT --days 30 --leverage 5 --timeframe 5m

# Grid search simple
python -m icarus.backtest.optimizer --futures [--leverage 3,5,10] [--csv ...]

# Walk-forward glissant — LE pipeline de référence de la refonte v4
python run_walkforward.py --symbols SOL/USDT,DOGE/USDT --workers 8
python run_walkforward.py --grid wide --train-days 60 --test-days 30 --workers 8

# Grid search In-Sample / Out-of-Sample (legacy — un seul passage à l'aveugle)
python run_optimizer_oos.py --symbol SOL/USDT --days 60 --is-ratio 0.7 --top-n 5 --workers 8
```

Docker : `docker compose up` (bot), `docker compose --profile backtest up` (backtest).
`config.yaml` est monté en lecture seule depuis l'hôte.

## Architecture

Tout passe par des **interfaces ABC** dans `icarus/core/interfaces.py` (`DataProvider`,
`SignalEngine`, `RiskEngine`, `ExecutionEngine`). `Orchestrator._init_components()` fait
l'injection de dépendances ; changer d'implémentation ne doit toucher que ce point.

`icarus/core/types.py` contient les dataclasses échangées entre modules (`MarketSnapshot`,
`IndicatorSuite`, `TradingSignal`, `ValidatedSignal`, `OrderRequest`, `ClosedTrade`,
`BotStats`, `HealthStatus`). Ces types sont la frontière entre couches — les modifier impacte
à la fois le live et le backtest.

### Boucle live (`icarus/orchestrator.py`, `_main_loop`, toutes les `execution_loop_seconds`)

1. snapshots de **toutes** les paires (`_get_all_snapshots`)
2. `_monitor_pending_orders()` + `update_with_price(mid_price)` sur l'exécution
3. traitement des trades clôturés → `RiskEngine.record_trade` + alerte Telegram
4. `_scan_and_trade` : score chaque paire, trade **la meilleure uniquement** si
   `score >= threshold` (1 seule position à la fois, puis cooldown)
5. rendu du dashboard ANSI
6. health check périodique — un statut non-healthy **arrête le bot**
7. rapport quotidien Telegram à `daily_report_hour`

### Chaîne de signal

`data/stream.py` (WebSocket kline + depth → ring buffer `data/buffer.py`) →
`signal/engine.py::ScalpingSignalEngine.generate()` → `signal/indicators.py` (RSI, ATR,
volume surge) + `signal/market_state.py::compute_ranging_score` (filtre anti-range) →
`signal/scoring.py` (`score_long`/`score_short`, `adaptive_threshold`, `count_confluences`,
`safety_filters_ok`, `calculate_levels`, `build_signal`).

`generate()` ne doit **jamais** lever : en cas d'erreur, retourner
`TradingSignal(action=WAIT, reason=...)`.

### Risque et exécution

`risk/futures.py::FuturesRiskController` — Kelly fractionnel adapté à la marge, circuit
breaker sur perte quotidienne, estimation du prix de liquidation (un SL trop proche de la
liquidation fait rejeter le signal), persistance SQLite dans `icarus_risk.db`.

`execution/futures.py::FuturesExecutionController` — leverage, margin mode, `reduce_only`
sur toutes les clôtures, demo trading via `enable_demo_trading(True)` de CCXT (pas de
substitution d'URL manuelle).

**Piège de nommage** : les classes de base s'appellent encore `SpotExecutionController` et
`SpotRiskController` (`execution/engine.py`, `risk/engine.py`) et les variantes Futures en
héritent. Ce sont des noms hérités, pas un mode Spot fonctionnel.

### Backtest

`backtest/futures_engine.py::FuturesBacktestEngine` est le moteur de référence : il
**réutilise `ScalpingSignalEngine`** pour que backtest et live partagent exactement la même
logique de signal. Toute évolution du signal doit rester compatible avec ce chemin.
`backtest/engine.py` est le moteur legacy (sans liquidation) ; `backtest/metrics.py` calcule
Sharpe / drawdown / profit factor ; `backtest/optimizer.py` fait le grid search.

`run_optimizer_oos.py` découpe le CSV en In-Sample / Out-of-Sample, optimise sur l'IS, rejoue
le top-N sur l'OOS et flagge l'overfitting. Il est **remplacé par `run_walkforward.py`** : un
split unique ne mesure qu'un seul passage à l'aveugle, sur une seule période de marché.

### Recherche (`icarus/research/`)

`research/walkforward.py` est le pipeline de référence : optimiser sur `train_days`, tester sur
les `test_days` suivants, décaler de `step_days`, recommencer. Les fenêtres de test sont
disjointes et chronologiques, donc leur concaténation est une **piste out-of-sample continue**.
La sélection sur le train se fait à la **statistique *t* du PnL par entrée** (`selection_score`),
pas au rendement brut — le rendement brut retient la config qui a capté un coup isolé.

`research/criteria.py` transcrit les critères d'acceptation de `docs/STRATEGIE.md` §3 en juge
automatique. Ils sont **conjonctifs** : un seul en défaut rejette. Ne pas déplacer ces seuils
sans que cela se voie dans un diff.

`research/grids.py` porte les espaces de recherche (`DEFAULT_GRID`, `WIDE_GRID`). Le SL et le
TP2 y sont exprimés en ratio de TP1, ce qui fait balayer le *payoff* directement.

### Performance du backtest

`signal/precompute.py::IndicatorSeries` calcule tous les indicateurs d'une série en une passe
vectorisée : **~80x plus rapide** (une année de 5m passe de 185 s à 2,3 s), ce qui rend le
walk-forward praticable.

**Contrat critique** : le live garde 200 bougies (`CandleBuffer(maxlen=200)`) et le backtest
slice 200 — la sémantique est donc une *fenêtre glissante de 200*, pas une mémoire infinie.
`precompute.py` reproduit cette sémantique **exactement**, y compris pour les EMA amorcées en
début de fenêtre (EMA trend, MACD, lissage de Wilder de l'ADX) : ces EMA étant des fonctions
linéaires de la fenêtre, elles se réduisent à des filtres à taps fixes. Utiliser des indicateurs
à mémoire infinie donnerait d'autres valeurs que le live et rejouerait le bug de Phase 0.

`tests/test_precompute.py` verrouille cette équivalence champ par champ. **Si ce test casse, le
backtest ne mesure plus la stratégie qui tourne en live** — c'est un blocage, pas un détail.

### Configuration

`config/models.py` (Pydantic v2) valide en fail-fast avec des contraintes croisées
(`tp2 > tp1`, `check_consistency`). Ajouter un paramètre de stratégie = l'ajouter à
`ScalpingConfig` **et** à `config.yaml.example`, et vérifier qu'il est propagé aux grilles de
`optimizer.py` / `run_optimizer_oos.py` s'il est optimisable.
`config/loader.py` gère la rétrocompatibilité des anciens formats YAML (`scalping_config`,
clés à plat).

## Points d'attention

- Le bot est LONG-only côté exécution, même si `score_short` existe.
- `icarus/cache/*.csv`, `config.yaml`, `*.db` et `*.log` sont gitignorés.
