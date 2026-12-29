# Icarus

Bot de trading **Futures USDS-M** (Binance) qui tourne en continu sur un serveur, piloté
depuis une application Android.

Il tient un portefeuille long/short de 20 cryptos, rebalancé une fois par jour, qui combine
trois effets connus : la persistance des tendances, la surperformance relative, et le funding
payé par les positions trop populaires.

| Net de frais, glissement et funding | Recherche 2021 → août 2025 | Réserve sept. 2025 → déc. 2026 |
|---|---|---|
| Rendement annuel | +12,5 % | +15,9 % |
| Sharpe | 1,47 | 1,67 |
| Drawdown maximal | 6,5 % | 5,1 % |
| Marché (20 paires équipondérées) | +1240 % | −64 % |

La réserve a été lue une seule fois, après avoir gelé la stratégie. **Ce sont des simulations,
pas des gains** ; leurs limites sont écrites dans [docs/STRATEGIE.md](docs/STRATEGIE.md) §8.5,
à lire avant d'engager le moindre euro. Il faut environ 500 $ pour que le compte suive
réellement la stratégie.

## Démarrer

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml
export ICARUS_API_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
python main.py
```

Par défaut, c'est un compte **papier** aux prix réels : aucune clé, aucun risque. Pour la démo
Binance, le serveur et le téléphone : [docs/DEPLOIEMENT.md](docs/DEPLOIEMENT.md).

## Sécurités

- Perte de 5 % sur la journée ou recul de 15 % depuis le pic : tout est fermé, et le bot
  attend une reprise manuelle.
- Un stop par position posé chez Binance, actif même si le serveur meurt.
- L'argent réel exige deux réglages indépendants.
- Les clés Binance restent sur le serveur ; l'app n'a qu'un jeton, chiffré sur le téléphone.

## Le dépôt

| Dossier | Rôle |
|---|---|
| `icarus/strategy` | Décision, partagée par la recherche et le live |
| `icarus/live`, `icarus/api` | Moteur, exécution, persistance, API |
| `icarus/research`, `icarus/backtest`, `icarus/signal` | Recherche, dont l'ancien scalping 5m (rejeté) |
| `android` | Application Kotlin / Compose |

## Avertissement

Le trading de contrats à terme peut faire perdre tout le capital engagé. Ce projet n'est pas un
conseil en investissement. Licence [MIT](LICENSE).
