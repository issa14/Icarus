# Icarus — Stratégie, méthode et état des lieux

Document de travail de la refonte v4. Il porte les décisions prises, les critères qui
servent de juge, et le journal des mesures. Il est mis à jour à chaque phase.

**Dernière mise à jour : 2026-12-29 (Phase 2 conclue : §8)**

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
- [x] **Phase 1 — Harnais de recherche**
  Walk-forward glissant (optimiser 2 mois → tester le mois suivant → décaler), avec les
  critères du §3 comme juge automatique. Remplace `run_optimizer_oos.py`. Voir §6.
- [x] **Phase 2 — Chercher l'edge**
  Le scalping 5m est rejeté. Une stratégie lente multi-paires tient hors échantillon. Voir §8.
- [x] **Phase 3 — Backend** (code)
  `icarus/live` + `icarus/api`, validés sur la démo Binance. Reste à louer le serveur :
  `docs/DEPLOIEMENT.md`.
- [x] **Phase 4 — App Android Kotlin**
  `android/` : suivi temps réel, pause, fermeture, alertes.
- [ ] **Phase 5 — Période d'épreuve en démo**, ≥ 3 mois, avant toute question d'argent réel (§8.6).

Les phases 0-2 portent toute l'incertitude du projet. Les phases 3-4 sont de l'ingénierie
sans risque de conception.

---

## 6. Le harnais de recherche (Phase 1)

`run_walkforward.py`, adossé à `icarus/research/`. Il remplace `run_optimizer_oos.py`, dont le
défaut n'était pas d'être faux mais d'être **unique** : un seul passage à l'aveugle, sur une
seule période de marché, ne distingue pas un edge d'un trimestre favorable.

```
historique  ├─ train 60j ─┤─ test 30j ─┤
                   ├─ train 60j ─┤─ test 30j ─┤
                          ├─ train 60j ─┤─ test 30j ─┤
```

Sur chaque fenêtre : on score toute la grille sur le train, on retient la meilleure
combinaison, on la rejoue **une seule fois** sur le test. Les fenêtres de test étant disjointes
et chronologiques, leur concaténation est une **piste out-of-sample continue** — c'est elle, et
non une moyenne de fenêtres, que le juge du §3 examine.

### Trois choix qui décident de l'honnêteté du protocole

**La sélection se fait à la statistique *t***, pas au rendement brut. `mean/std × √n` sur le PnL
par entrée. Le rendement brut retiendrait la configuration qui a capté un mouvement isolé ; la
statistique *t* récompense la régularité et pénalise mécaniquement les petits échantillons.

**Une fenêtre sans aucune entrée ne compte pas comme perdante.** Elle n'est ni une réussite ni
un échec ; la compter comme un échec mélangerait manque de fréquence et manque d'edge, qui sont
deux problèmes distincts. Le manque de fréquence est déjà sanctionné par le critère
d'échantillon.

**Le capital ne compose pas d'une fenêtre à l'autre**, et le portefeuille agrégé rapporte le
PnL de N symboles à un capital de N × 100 $. Sinon une fenêtre chanceuse gonflerait la taille
des positions de toutes les suivantes, et l'agrégat présenterait un levier fictif.

### Ce qui a rendu le harnais praticable

Un backtest d'un an en 5m prenait **140 à 185 s** : les indicateurs étaient recalculés de zéro
sur 200 bougies à chaque bougie. Un walk-forward, c'est des milliers de backtests — c'était
hors de portée.

`icarus/signal/precompute.py` calcule toute la série en une passe : **185 s → 2,3 s (×81)**.

L'exactitude n'est pas négociable ici, parce que le live garde 200 bougies
(`CandleBuffer(maxlen=200)`) : la sémantique partagée est une *fenêtre glissante de 200*, pas
une mémoire infinie. Des indicateurs à mémoire infinie auraient été plus simples et **faux** —
ils auraient rejoué le bug de Phase 0, un backtest qui ne mesure pas le live.

La reproduction est exacte parce que les EMA amorcées en début de fenêtre (EMA trend, MACD,
lissage de Wilder de l'ADX) sont des fonctions **linéaires** de la fenêtre : leur réponse
impulsionnelle ne dépend que de la position, jamais du contenu. Elles se réduisent donc à des
filtres à taps fixes, calculés une fois. Vérifié sur l'année complète de SOL 5m : **49 trades
identiques champ par champ**, et `tests/test_precompute.py` verrouille l'équivalence des 20
champs d'`IndicatorSuite`.

---

## 7. Journal des mesures

| Date | Contexte | Entrées | WR/entrée | PF | Net |
|---|---|---|---|---|---|
| 2026-08-23 | SOL 5m 90j, données spot, mesure biaisée | — | 60,7 %¹ | 1,52 | +1,68 % |
| 2026-08-23 | idem, filtre horaire corrigé | — | 55,6 %¹ | 1,22 | +0,52 % |
| 2026-08-23 | idem, + slippage et fills réalistes | 8 | 25,0 % | 0,61 | −0,71 % |

¹ mesuré par sortie et non par entrée — non comparable aux lignes suivantes.

### Walk-forward, 2026-08-23 — le premier verdict du harnais

Grille par défaut (72 combinaisons), 60j train / 30j test / pas 30j, 10 fenêtres par paire,
levier 5. Chiffres **out-of-sample uniquement**.

| Paire | Entrées | Entrées/j | WR/entrée | PF | Net | Fenêtres positives |
|---|---|---|---|---|---|---|
| SOL/USDT | 155 | 0,54 | 23,9 % | 0,48 | −16,66 % | 1/10 |
| SUI/USDT | 95 | 0,32 | 32,6 % | 0,39 | −7,65 % | 0/10 |
| BTC/USDT | 128 | 0,47 | 18,8 % | 0,42 | −17,31 % | 0/10 |
| ETH/USDT | 128 | 0,44 | 21,9 % | 0,42 | −15,30 % | 1/10 |
| HYPE/USDT | 174 | 0,59 | 23,0 % | 0,50 | −18,52 % | 0/10 |
| DOGE/USDT | **0** | 0,00 | — | — | 0,00 % | 0/0 |
| **Portefeuille** | **298** | **1,00** | **25,8 %** | **0,28** | **−12,57 %** | **2/50** |

**Aucune paire ne passe un seul critère de rentabilité.** Le portefeuille échoue sur 5 des 6
critères ; seul le drawdown passe, et uniquement parce que la stratégie trade trop peu pour
perdre vite.

Trois constats qui orientent la Phase 2 :

**Ce n'est pas de l'overfitting, c'est une absence d'edge.** Le score de sélection — la
statistique *t* du PnL par entrée sur la fenêtre d'*optimisation* — est **négatif sur 7 fenêtres
sur 10** pour SOL. Autrement dit, aucune combinaison de la grille n'est rentable même sur les
données qui servent à la choisir. Le harnais ne fait que retenir la moins mauvaise. Chercher un
meilleur protocole de validation serait donc hors sujet : c'est la logique de signal qu'il faut
remettre en cause.

**DOGE ne déclenche jamais.** Zéro entrée sur un an en 5m, et 9 fenêtres sur 10 sans même
10 entrées à l'optimisation. Les filtres (ATR, volume surge, ranging) sont calibrés sur une
volatilité que cette paire n'a pas au timeframe testé.

**La fréquence reste le premier obstacle.** 1,00 entrée/jour sur *six paires cumulées*, contre
une cible de 5-15 par jour. Tant que la fréquence ne monte pas, le critère des 300 entrées reste
hors d'atteinte et aucun résultat n'est interprétable.

Détail complet : `icarus/research/walkforward_baseline.json`.

### Correctif du 2026-08-30 : l'agrégation portefeuille fusionnait des paires

`run_walkforward.py` préfixait l'`entry_id` de chaque trade par le numéro de fenêtre
(`w{index}-{id}`) mais pas par le symbole. Plusieurs paires partageant les mêmes indices de
fenêtre (0 à 9), une entrée de SOL et une entrée de BTC pouvaient porter le même id dans la
même fenêtre — `entry_pnls()` les fusionnait alors en une seule entrée, sommant leurs PnL et
mélangeant leurs win/loss.

**Le tableau du 2026-08-23 en porte la trace** : la ligne « Portefeuille » rapporte 298
entrées, mais la somme des six paires individuelles est 680. Les lignes **par paire** ne sont
pas affectées (chaque paire a des indices de fenêtre uniques en interne) — seul le PF/WR/Net
**agrégé** de cette ligne est à considérer comme faux, et non recalculable a posteriori (le
détail des trades n'a pas été conservé). Le verdict qualitatif (aucune paire rentable) reste
valide, lui, puisqu'il repose sur les PF par paire.

Corrigé en préfixant aussi par le symbole (`{symbol}-w{index}-{id}`), avec un test de
régression dans `tests/test_walkforward.py`
(`test_agregation_portefeuille_ne_fusionne_pas_les_paires`). Toute mesure de portefeuille
antérieure à ce correctif doit être relue paire par paire, jamais sur la ligne agrégée.

---

## 8. Phase 2, conclusion (2026-12-29)

### 8.1 Trois autres biais dans le moteur 5m

| Défaut | Sens | Effet |
|---|---|---|
| Niveaux arrondis à 2 décimales | — | DOGE (~0,1 $) avait entrée = SL : **c'est la vraie cause de ses zéro trade**, pas la calibration des filtres comme l'affirmait le §7. SUI était faussé. |
| SL touché dans la bougie d'entrée ignoré | optimiste | pertes manquantes |
| SL après TP1 soldant 100 % de la position | pessimiste | pertes gonflées |

S'y ajoutait la grille `filters`, amputée en silence d'un tiers de ses combinaisons.

**Mesure refaite, grille par défaut** (`docs/mesures/wf_v2_default.json`) : 865 entrées,
2,9/jour, WR 35,8 %, **PF 0,61**, 11 fenêtres positives sur 59. Les tableaux du §7 sont donc
faux dans le détail, mais leur verdict tient : **le scalping 5m est rejeté**.

**Filtres** (grille `filters`, 1296 combinaisons, **SOL seul** — arrêtée avant les autres paires,
la stratégie étant remplacée) : 149   (0.52/jour) entrées, PF 0.57, net -12.20 %.

### 8.2 L'ancien moteur live ne fermait pas ses positions

Au SL ou au TP, `update_with_price` notait le trade comme clôturé **sans envoyer d'ordre à
Binance**. Tous les ordres partaient de plus sur la première paire configurée, et son prix
servait à surveiller toutes les positions. Le module a été supprimé et remplacé par
`icarus/live`, où l'exchange est la seule source de vérité.

### 8.3 Protocole

20 paires USDS-M, bougies 1h depuis 2021, funding réel, 0,07 % de coût par dollar échangé.
Recherche sur 2021-01 → 2025-08 ; réserve 2025-09 → 2026-12, lue **une seule fois**, après gel
de la stratégie dans le commit `e856354`.

Familles comparées, Sharpe net sur la période de recherche :

| Famille | Sharpe selon le paramètre |
|---|---|
| Momentum temporel (3 à 56 j) | 0,23 à 0,91 |
| Cassure de canal (5 à 40 j) | 0,33 à 0,55 |
| Momentum transversal (7 à 28 j) | −0,03 à 1,00 |
| Portage du funding (3 à 14 j) | 0,95 à 1,25 |
| **Retour à la moyenne court (0,5 à 3 j)** | **−3,12 à −1,64** |

### 8.4 La stratégie retenue : « trois primes »

Momentum temporel + momentum transversal + portage, à risque égal, en moyennant **tous** les
paramètres de chaque famille plutôt que les meilleurs. Rebalancement quotidien.

| | Recherche (4,7 ans) | **Réserve (16 mois)** |
|---|---|---|
| Rendement annuel net | +12,5 % | **+15,9 %** |
| Sharpe | 1,47 | **1,67** |
| Drawdown max | 6,5 % | **5,1 %** |
| Trimestres positifs | 84 % | **83 %** |
| PF par entrée / WR | 1,30 / 37 % | **1,39 / 39 %** |
| Bêta au marché | −0,02 | −0,08 |
| Alpha annuel (*t*) | 14,3 % (3,7) | 10,9 % (**1,6**) |
| Marché équipondéré | +1240 % | −64 % |

Robustesse (recherche) : coûts doublés → Sharpe 1,17 ; rebalancement de 8 h à 7 j → 1,21 à
1,52 ; 10 paires tirées au hasard, 20 tirages → 0,42 à 1,56, tous positifs.

### 8.5 Ce qui reste contre elle

- **Le juge du §3 la rejette**, sur chaque période : shorts à PF 0,84 dans la hausse de
  2021-2025, longs à PF 0,75 dans la baisse de 2025-2026. Le critère n° 5 visait à écarter un
  pari déguisé sur le marché ; le bêta quasi nul répond à cette crainte plus directement, car
  dans une stratégie long/short chaque jambe couvre l'autre. **Le seuil n'a pas été modifié** :
  l'assouplir est une décision à prendre explicitement, pas un réglage.
- Sur la seule réserve, l'alpha n'est **pas** significatif (*t* = 1,6) : 16 mois, c'est court.
- **Biais de survie** : les 20 paires existent encore aujourd'hui. Aucune n'est un LUNA.
- La réserve est consommée. Toute modification exige de nouveaux mois de marché.
- Les anciennes cibles (WR 65-70 %, 5-15 trades/jour) sont abandonnées : la fréquence est
  précisément ce que les frais rendaient perdant.

### 8.6 Capital

Les minimums d'ordre de Binance (5 à 50 $) empêchent un petit compte de tenir 20 positions :

| Capital | Positions moyennes | Sharpe recherche / réserve |
|---|---|---|
| **100 $** | **1,0** | **0,47 / −0,05** |
| 300 $ | 5,7 | 0,95 / 1,61 |
| 500 $ | 8,4 | 1,37 / 1,79 |
| 1 000 $ | 12,1 | 1,43 / 1,80 |

**Avec 100 $, ce n'est pas cette stratégie qui tourne.** Le minimum utile est ~500 $.
À 12-16 %/an, 1 000 $ rapporteraient de l'ordre de 10 $ par mois avant le coût du serveur.

Avant d'envisager l'argent réel : au moins 3 mois de démo, des exécutions conformes au
modèle de coût (0,07 %), et une décision explicite sur le critère n° 5.
