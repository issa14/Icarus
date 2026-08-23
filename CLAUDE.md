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

# Grid search In-Sample / Out-of-Sample avec flag anti-overfitting (le pipeline de référence)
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
le top-N sur l'OOS et flagge l'overfitting (dégradation Sharpe > 20 %, Sharpe OOS ≤ 0,
minimum 5 trades OOS).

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
