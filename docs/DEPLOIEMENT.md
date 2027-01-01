# Déployer Icarus

## 1. Essayer sur son PC (papier, sans clé)

```bash
pip install -r requirements.txt
cp config.yaml.example config.yaml
export ICARUS_API_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
echo $ICARUS_API_TOKEN        # à saisir dans l'app
python main.py
```

## 2. Passer en démo Binance

1. Créer une clé sur <https://demo.binance.com> (API Management).
2. Dans `config.yaml` : `portfolio.broker: binance`, `exchange.sandbox: true`, et la clé.
3. Compte en mode **One-way**, de préférence sans autre bot : sans `portfolio.capital`, le PnL de
   positions étrangères compte dans l'équité et peut déclencher les limites de perte.

### Allouer un capital (`portfolio.capital`)

`capital: 500` fait raisonner le bot sur 500 $, quel que soit le solde : taille des positions,
limites de perte, courbe et bilan. Son équité vaut 500 $ + le réalisé de **ses** paires, frais
déduits (lu dans leurs exécutions) + leur funding + leur PnL latent. Positions étrangères, dépôts
et retraits en sont exclus.

- Au premier démarrage, le bot refuse de partir si une de ses paires a déjà une position : il la
  prendrait pour la sienne. Il ne touche jamais aux autres paires.
- Chaque montant a sa base (`icarus_demo_500.db`). Pour en changer : *Tout fermer*, puis modifier.
- À chaque relevé, la somme des exécutions doit égaler la position ouverte. Sinon l'itération
  échoue, est signalée et reprise : aucune décision n'est prise sur une équité douteuse.
- Le funding peut manquer quelques minutes : Binance publie son registre en retard.
- La marge reste commune : une forte perte étrangère peut liquider aussi les positions du bot. En
  argent réel, un compte dédié reste préférable.

## 3. Serveur

N'importe quel VPS Linux avec Docker, 1 Go de RAM. Le rebalancement est quotidien : la latence
ne compte pas, **Tokyo n'est plus nécessaire**. Éviter en revanche les États-Unis, dont Binance
refuse les adresses.

```bash
git clone https://github.com/issa14/Icarus.git && cd Icarus
cp config.yaml.example config.yaml && nano config.yaml
echo "ICARUS_API_TOKEN=$(openssl rand -base64 32 | tr '+/' '-_')" > .env
chmod 600 .env && sudo chown 10001 config.yaml && sudo chmod 400 config.yaml
docker compose up -d --build
docker compose logs -f icarus
```

L'API n'écoute que sur `127.0.0.1`. Pour y accéder depuis le téléphone, au choix :

- **Tailscale (conseillé, aucun port ouvert)** — l'installer sur le serveur et le téléphone,
  puis ajouter `ICARUS_BIND=<IP 100.x du serveur>` à `.env`. Adresse dans l'app :
  `http://100.x.y.z:8080`.
- **HTTPS public** — un domaine pointant sur le serveur, ports 80 et 443 ouverts,
  `ICARUS_DOMAIN=bot.exemple.com` dans `.env`, puis `docker compose --profile tls up -d`.

L'app refuse le HTTP vers une adresse publique : le jeton y circulerait en clair.

## 4. Application Android

```bash
cd android && ./gradlew assembleRelease
adb install app/build/outputs/apk/release/app-release.apk
```

L'APK est aussi attaché à chaque exécution de la CI. Les alertes de l'app passent toutes les
15 minutes (minimum imposé par Android) ; pour l'immédiat, activer Telegram.
Dans *Réglages*, lever l'optimisation de batterie, sinon Android retarde ces relevés.

| Dans l'app | Contenu |
|---|---|
| Bot | Équité, prochain rebalancement, limites de perte, positions (toucher pour le stop et les ordres), paires sous le minimum d'ordre |
| Performance | Rendement, résultat par jour et par paire, frais, pire recul, disponibilité sur 48 h |
| Journal | Événements et ordres, filtre des alertes, export CSV |
| Réglages | Choix des notifications, verrouillage par code ou empreinte, réglages de la stratégie (lecture seule), aide |
| Widget | État et équité sur l'écran d'accueil, au rythme des relevés |

L'app 4.1 fonctionne avec un serveur 4.0, sans l'onglet Performance ni le prochain rebalancement.
Pour essayer une version sans toucher à l'app en service : `./gradlew assembleDebug`, qui
s'installe à côté (`com.icarus.app.debug`).

### Capital et minimums d'ordre

Mesuré le 2026-12-30, sur les cibles du jour (ce nombre varie avec la volatilité) :

| Capital | Paires ouvertes sur 20 | Part de l'exposition visée |
|---|---|---|
| 500 $ | 5 | 58 % |
| 1 000 $ | 9 | 76 % |
| 2 000 $ | 11 | 88 % |
| 5 000 $ | 15 | 96 % |

À 500 $, le bot suit donc une version concentrée de la stratégie, pas celle que la recherche a
mesurée : ses résultats ne la valident ni ne l'invalident.

## 5. Exploitation

| Situation | Que faire |
|---|---|
| « Arrêt de sécurité » | Tout est fermé. Comprendre la cause, puis *Reprendre* dans l'app. |
| Redémarrage du serveur | Rien : l'état est dans le volume `data`, les positions relues chez Binance. |
| Serveur mort | Chaque position garde un stop chez Binance, à 25 % de son entrée. |
| Retrait de fonds | Sans `portfolio.capital` : au-delà de 5 %, il ressemble à une perte et déclenche l'arrêt de sécurité, même en pause. *Tout fermer*, retirer, puis *Reprendre*. |
| Mise à jour | `git pull && docker compose up -d --build` |

## 6. Argent réel

Deux verrous : `exchange.sandbox: false` **et** `ICARUS_ALLOW_REAL_MONEY=yes`. Lire
`docs/STRATEGIE.md` §8.5 et §8.6 avant. Clé API : Futures seulement, retraits désactivés, IP du
serveur en liste blanche.
