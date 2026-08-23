# Icarus — Stratégie, méthode et état des lieux

Document de travail de la refonte v4. Il porte les décisions prises, les critères qui
servent de juge, et le journal des mesures. Il est mis à jour à chaque phase.

**Dernière mise à jour : 2026-08-23**

---

## 1. Objectif

Faire d'Icarus un outil de day trading **rentable en pratique**, piloté depuis un téléphone
Android. Rentable en pratique, et pas « rentable en backtest » : c'est la distinction qui
structure tout ce document.

---

## 2. Décisions d'architecture

| Sujet | Décision | Pourquoi |
|---|---|---|
| Où tourne le bot | **Backend 24/7 sur VPS**, l'app est un client | Android tue les process en arrière-plan (Doze mode), coupe les WebSocket au changement de réseau. Un bot sur téléphone ne surveille pas ses positions. |
| Hébergement | GCP, région **`asia-northeast1`** (Tokyo) | Les serveurs Binance y sont hébergés : ~5 ms contre 200+ ms depuis l'Europe. Le free tier e2-micro n'existe qu'en régions US, dont Binance bloque les IP — il est inutilisable ici. |
| App mobile | **Kotlin + Jetpack Compose** | Natif : graphiques temps réel, push, widgets. |
| Code existant | On garde le cœur `icarus/`, exposé via une API | Le moteur de signal et le backtest sont réutilisables tels quels. |
| Clés API | **Serveur uniquement**, IP whitelistée, retraits désactivés | L'app ne voit jamais une clé : elle parle à l'API, qui seule parle à Binance. |
| Capital | 100 $ en **demo trading** | Passage au réel seulement après validation. |
| Direction | **Longs et shorts** | Doubler les opportunités est nécessaire vu le manque de fréquence. |

---

## 3. Critères d'acceptation

Une stratégie n'est retenue que si elle satisfait **tous** ces points. Ils remplacent
l'objectif initial « PF > 1,8 / WR 65-70 % », qui était mal posé (voir §4).

1. **Rentable net de frais réels** — taker 0,04 %/côté, funding, slippage et réalisme des
   fills modélisés.
2. **Robuste** — positive sur ≥ 70 % des fenêtres walk-forward, pas seulement en moyenne.
3. **≥ 300 entrées** sur la période testée, sinon le résultat n'est pas interprétable.
4. **Drawdown max < 15 %** — c'est ce qui décide si on coupe le bot ou non.
5. **Longs et shorts profitables séparément** — sinon c'est du bêta de marché, pas un edge.

### Le win rate se mesure **par entrée**

Une entrée peut produire plusieurs sorties (clôture partielle au TP1, puis solde au TP2 ou
au SL). Les compter séparément gonfle le win rate : une entrée qui touche TP1 puis repart au
stop est comptée « 1 gain + 1 perte ». Toutes les cibles de WR de ce document sont **par
entrée**.

### PF et WR ne sont pas indépendants

```
PF = payoff × WR / (1 − WR)        où payoff = gain moyen / perte moyenne
```

| Cible WR | Payoff nécessaire pour PF 1,8 |
|---|---|
| 65 % | 0,97 (gain moyen ≈ perte moyenne) |
| 70 % | 0,77 (gain moyen < perte moyenne) |

La config actuelle (TP1 0,80 % contre SL 0,40 %) vise un payoff proche de 2, ce qui plafonne
structurellement le WR autour de 40-50 %. **Viser 65-70 % de WR avec cette structure est
arithmétiquement impossible.** On laisse les données trancher entre les deux familles
(payoff élevé / WR modéré, ou payoff faible / WR élevé) en balayant TP et SL.

---

## 4. État des lieux — baseline honnête

SOL/USDT, 5m, 90 jours, levier 5, capital 100 $.

| Mesure | Ce qu'affichait le rapport | **Réalité** |
|---|---|---|
| Profit Factor | 1,52 | **0,61** |
| Win Rate | 60,7 % | **25,0 %** (par entrée) |
| Rendement net | 0,00 % (bug d'affichage) | **−0,71 %** |
| Trades | 28 | **8 entrées** (0,11/jour) |

**Il n'y a pas d'edge aujourd'hui.** L'écart vient de trois biais cumulés, tous corrigés :

### 4.1 Les données étaient du Spot

`scripts/download_data.py` téléchargeait le marché **spot** alors que le bot trade des
perpétuels **USDS-M**. Les prix sont voisins (94,92 vs 94,94), mais le **volume est ~10×
supérieur en Futures** — or le volume surge est un critère de scoring. Tous les seuils
étaient calibrés sur le mauvais marché.

> Les CSV `*_30d.csv` et `*_90d.csv` antérieurs au 2026-08-23 sont des données spot.
> Ne pas les réutiliser. Les fichiers `*_365d.csv` sont du Futures.

### 4.2 Le filtre horaire lisait l'horloge système

`safety_filters_ok` appelait `datetime.now()` au lieu de l'horodatage de la bougie :
inopérant en backtest, actif en live. Les deux ne testaient pas la même stratégie.

Effet une fois corrigé : PF 1,52 → 1,22. **Ce filtre supprime des trades gagnants** — c'est
une hypothèse jamais testée, à traiter comme un paramètre à optimiser.

### 4.3 Les fills limit étaient supposés acquis au toucher

Le backtest considérait un ordre limit rempli dès que la bougie touchait le prix, en ignorant
la position dans la file d'attente. Sensibilité mesurée :

| Pénétration exigée | Entrées | WR/entrée | PF | Net |
|---|---|---|---|---|
| aucune (au toucher) | 13 | 38,5 % | 1,15 | +0,36 % |
| 0,002 % (un tick) | 12 | 33,3 % | 0,92 | −0,20 % |
| 0,010 % | 12 | 33,3 % | 0,92 | −0,20 % |
| **0,020 % (retenu)** | 8 | 25,0 % | 0,61 | −0,71 % |
| 0,050 % | 7 | 28,6 % | 0,73 | −0,41 % |

**Dès qu'on exige le moindre tick au-delà de la limite, la stratégie devient perdante.** Sa
rentabilité reposait entièrement sur des fills au toucher exact — précisément ceux qu'on
n'obtient pas en réel, puisque les trades qui effleurent la limite puis repartent dans le bon
sens sont ceux où l'on reste en queue.

Le slippage, lui, pèse peu (PF 1,22 → 1,15). Le problème est le fill, pas le glissement.

---

## 5. Feuille de route

- [x] **Phase 0 — Assainir la mesure**
  Données Futures (1 an, 6 paires), filtre horaire sur l'horodatage de bougie, WR par entrée,
  slippage et réalisme des fills, split longs/shorts.
- [ ] **Phase 1 — Harnais de recherche**
  Walk-forward glissant (optimiser 2 mois → tester le mois suivant → décaler), sur 6 paires ×
  2 timeframes, avec les critères du §3 comme juge automatique. Remplace `run_optimizer_oos.py`.
- [ ] **Phase 2 — Chercher l'edge**
  Balayage large TP/SL (payoff 0,5 à 2,5). Tester chaque filtre au lieu de le supposer utile.
  Cible de fréquence : 5-15 entrées/jour.
- [ ] **Phase 3 — Backend**
  FastAPI + WebSocket autour du cœur `icarus/`, déployé sur GCP Tokyo, en demo trading.
- [ ] **Phase 4 — App Android Kotlin**
  Dashboard temps réel, contrôle du bot, notifications push.

Les phases 0-2 portent toute l'incertitude du projet. Les phases 3-4 sont de l'ingénierie
sans risque de conception.

---

## 6. Journal des mesures

| Date | Contexte | Entrées | WR/entrée | PF | Net |
|---|---|---|---|---|---|
| 2026-08-23 | SOL 5m 90j, données spot, mesure biaisée | — | 60,7 %¹ | 1,52 | +1,68 % |
| 2026-08-23 | idem, filtre horaire corrigé | — | 55,6 %¹ | 1,22 | +0,52 % |
| 2026-08-23 | idem, + slippage et fills réalistes | 8 | 25,0 % | 0,61 | −0,71 % |

¹ mesuré par sortie et non par entrée — non comparable aux lignes suivantes.
