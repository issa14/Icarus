# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projet

> Lire `docs/STRATEGIE.md` avant toute modification de la stratégie ou du backtest : décisions,
> critères d'acceptation, mesures. Déploiement : `docs/DEPLOIEMENT.md`.

Icarus v4 — bot de portefeuille **Futures USDS-M** (Binance), backend 24/7 piloté par une app
Android Kotlin. La stratégie live (« trois primes ») est **lente** : 20 paires long/short,
rebalancement quotidien. Le scalping 5m d'origine est rejeté ; son code ne sert plus qu'à la
recherche. Docs, docstrings et commits sont en français ; symboles et code en anglais.

## Commandes

```bash
pip install -r requirements-dev.txt        # venv local : scalper_env/
cp config.yaml.example config.yaml         # gitignoré (clés API)

ICARUS_API_TOKEN=<32+ caractères> python main.py    # moteur live + API ; papier par défaut
python main.py --no-api

python -m pytest tests/ --tb=short
python -m pytest tests/test_live_engine.py::test_name
ruff check .

# Recherche lente (stratégie live)
python scripts/download_history.py         # → icarus/cache/long/, ~20 min
python run_holdout.py                      # rejoue la stratégie gelée

# Recherche 5m (historique)
python run_walkforward.py --symbols SOL/USDT --grid default|wide|filters --workers 8

cd android && ./gradlew testDebugUnitTest assembleRelease
```

## Architecture

```
main.py ── LiveEngine (icarus/live/engine.py) ── Broker : PaperBroker | BinanceBroker
   │            │  └─ MarketData : REST public, toujours le marché réel
   │            └──── Store : SQLite (état, équité, exécutions, événements)
   ├── API FastAPI (icarus/api/app.py) ◄── app Android (android/)
   └── Telegram (icarus/monitoring/telegram.py)

icarus/strategy/core.py : signaux, dimensionnement, calendrier de rebalancement
   ├── appelé par le live (decide)
   └── appelé par la recherche (icarus/research/slow.py)
```

**Une seule implémentation de la décision** : `strategy/core.py`. Ne jamais recoder un signal
côté live. `test_le_live_decide_comme_la_recherche` verrouille l'égalité.

### Invariants du moteur live

- **L'exchange est la seule source de vérité** des positions. Une position n'est « fermée »
  que si le broker le dit. (L'ancien moteur tenait sa propre comptabilité et n'envoyait
  jamais ses ordres de clôture.)
- Le rebalancement part des positions réelles : il est idempotent et repris jusqu'à succès ;
  `last_decision` n'est écrit que si tous les ordres sont passés.
- Le drapeau `halted` est écrit **avant** de fermer, survit au redémarrage, et seul
  l'utilisateur le lève. Les limites de perte restent actives en pause.
- Argent réel : `exchange.sandbox: false` **et** `ICARUS_ALLOW_REAL_MONEY=yes`.
- Une base SQLite par mode (`*_paper`, `*_demo`, `*_real`).
- L'API ne renvoie jamais de clé d'exchange ; le jeton ne vit que dans l'environnement.

### Protocole de recherche

La réserve (à partir du 2025-09-01) a été **lue** le 2026-12-29. Elle ne valide plus rien de
nouveau : toute modification de stratégie se juge sur des mois de marché postérieurs. Ajouter
une famille à `FAMILIES` après coup augmente le risque de découverte fortuite — le noter dans
`docs/STRATEGIE.md`.

### Backtest 5m (recherche)

`backtest/futures_engine.py::FuturesBacktestEngine` est le moteur de référence : il
**réutilise `ScalpingSignalEngine`**.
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

**Contrat critique** : `ScalpingSignalEngine` raisonne sur 200 bougies et le backtest slice 200 — la sémantique est donc une *fenêtre glissante de 200*, pas une mémoire infinie.
`precompute.py` reproduit cette sémantique **exactement**, y compris pour les EMA amorcées en
début de fenêtre (EMA trend, MACD, lissage de Wilder de l'ADX) : ces EMA étant des fonctions
linéaires de la fenêtre, elles se réduisent à des filtres à taps fixes. Utiliser des indicateurs
à mémoire infinie donnerait d'autres valeurs que le live et rejouerait le bug de Phase 0.

`tests/test_precompute.py` verrouille cette équivalence champ par champ. Un échec est un blocage, pas un détail.

### Configuration

`config/models.py` (Pydantic v2) valide en fail-fast. `PortfolioConfig` et `ApiConfig` pilotent
le live ; `ScalpingConfig` ne concerne plus que la recherche 5m. Un nouveau paramètre va dans le
modèle **et** dans `config.yaml.example`.

## Points d'attention

- `icarus/cache/`, `config.yaml`, `*.db` et `*.log` sont gitignorés.
- Les noms de paires sont `BTCUSDT` côté live, `BTC/USDT` côté recherche 5m.
- L'app Android refuse le HTTP vers une adresse publique (`ServerUrl`).
