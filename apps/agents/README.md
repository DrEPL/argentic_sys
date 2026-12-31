# apps/agents — Agents d'analyse et batch du soir

Le **batch du soir** (taskiq, sans LLM) enchaîne la collecte du BOC, les indicateurs techniques, le
score de fiabilité des données, la **prévision de volatilité** et ses **fourchettes de prix**, la
**note de risque des obligations**, le **Safety Score** et la **note des comptes**. (À venir, CDC v1.2
§4.3 : Sentiment dans le batch, puis le Conseiller sous LangGraph.)

## Batch du soir (CDC §4.3.1)

| Étape | Module | Collections écrites |
|---|---|---|
| Collecte | `brvm_scraper.collecte` | `market_data`, `bonds`, `ohlcv_daily`, `indices_daily`, `data_quality`, `instruments` (statut de cotation, secteur), `dividends` |
| Indicateurs | `indicateurs.py` | `indicators` |
| Fiabilité | `fiabilite.py` | `data_quality` |
| Prévision de volatilité et fourchettes de prix | `volatilite.py`, `fourchettes.py` | `predictions`, `calibrations` |
| Note de risque des obligations | `obligations.py` | `bond_scores` |
| Safety Score et note des comptes | `safety.py`, `comptes.py` | `risk_scores` |
| Avis et dividendes | `brvm_scraper.avis` | `corporate_events`, `dividends` |
| Notations | `brvm_scraper.notations` | `notations` |
| Fondamentaux | `brvm_scraper.fondamentaux` | `fundamentals`, `instruments` (nombre de titres, flottant) |
| Cours du dollar | `brvm_scraper.taux_change` | `exchange_rates` |
| État des données | `etat.py` | `data_status` |

Il passe cinq fois par jour (7 h, 13 h, 17 h, 19 h et 21 h, heure d'Abidjan), week-end compris, car
la BRVM publie souvent le BOC en retard. Chaque passage traite tous les bulletins manquants des 10
derniers jours ouvrés. Le statut de chaque séance est dans `batch_runs`. Les avis, les notations, les
fondamentaux et le cours du dollar sont mis à jour en dernier, même sans nouveau bulletin : s'ils
échouent, les scores sont déjà publiés.

**Avant le premier lancement**, l'historique doit avoir moins de 10 jours ouvrés de retard, sinon
le batch refuse de tourner. Le backfill remplace les séries de l'ancien dépôt (voir DECISIONS.md) :

```bash
python -m brvm_scraper.avis
python -m brvm_scraper.backfill
python -m brvm_scraper.indices
python -m brvm_scraper.fondamentaux
```

```bash
# Avec Docker : worker + planificateur
docker compose --profile batch up -d --build

# Un passage tout de suite, sans worker, jusqu'à la séance indiquée
python -m brvm_agents.batch --date 2026-12-24

# Sans Docker, dans deux terminaux
taskiq worker brvm_agents.batch:broker --workers 1
taskiq scheduler brvm_agents.batch:scheduler

# Recalculer les indicateurs sur tout l'historique (après un backfill), sans ceux des barres écartées
python -m brvm_agents.indicateurs
```

### Alertes par email (CDC F04-07)

Le batch écrit à l'équipe quand le site de la BRVM est en panne, quand un bulletin est refusé ou
introuvable depuis 5 jours (hors jours fériés connus), quand une étape échoue, quand un titre est suspendu, repris, radié ou
admis, quand ses données deviennent peu fiables, que sa série est rompue ou que son cours saute sans
avis connu, quand un dividende annoncé dans le bulletin n'a pas pu être rangé, quand un avis de
notation doit être lu à la main, quand la capitalisation du bulletin ne correspond plus aux nombres
de titres en base, et quand un jeu de données prend du retard ou devient incomplet. Un seul email par
passage regroupe les alertes. Elles sont gardées dans `alertes_internes` : un email qui ne part pas
est renvoyé au passage suivant. L'alerte d'une panne du site ou d'un bulletin introuvable est retirée
si le problème se règle avant l'envoi.

Renseigner `SMTP_USER` et `SMTP_PASSWORD` dans `.env` (voir `.env.example`), puis :

```bash
docker compose --profile batch up -d                                   # relit le .env
docker compose --profile batch exec batch-worker python -m brvm_agents.alertes   # email de test
```

## État des données (CDC F01-12)

À la fin de chaque passage, le batch relève pour 14 jeux de données la date la plus récente, la
dernière mise à jour et la couverture, avec la liste de ce qui manque. L'équipe reçoit une alerte
quand un jeu prend du retard ou devient incomplet. L'API les donne sur `/data-status`. Pour les
contrôler et les afficher tout de suite :

```bash
python -m brvm_agents.etat
```

Les limites de chaque jeu sont dans `JEUX`, en tête du module.

## Safety Score (CDC §2.2.3)

Note sur 100 par titre coté (100 = plus sûr), sur un an de bourse (252 séances), depuis l'historique
(`ohlcv_daily`) et les indices (`indices_daily`). Six métriques :

| Métrique | Poids | Plus sûr = | Sous-score sur 100 |
|---|---|---|---|
| Volatilité annualisée | 20 | plus basse | rang parmi les titres cotés |
| Ratio de Sharpe | 20 | plus haut | rang |
| VaR 95 % historique | 15 | plus basse | rang |
| Max drawdown | 15 | plus bas | rang |
| Liquidité | 15 | plus haute | échelle fixe, ci-dessous |
| Bêta contre le BRVM-30 | 10 | plus bas | rang |

**Liquidité** : trois mesures sur des échelles fixes.

| Mesure | Part | 0 point | Maximum |
|---|---|---|---|
| Valeur échangée par séance, en moyenne (échelle logarithmique) | 50 | 10 000 FCFA | 50 M FCFA |
| Part des séances où le titre s'échange | 30 | aucune | toutes |
| Écart moyen entre le plus haut et le plus bas, rapporté au cours | 20 | 7,5 % | 0 % |

La rotation du flottant sur un an est rangée à côté (`rotation_flottant`), sans compter dans la note.

**Règles** :
- Une métrique absente n'est pas comptée : les poids des autres sont recalculés et la fiabilité du
  score (`fiabilite`) baisse. Cette fiabilité est celle des données (`data_quality`), multipliée par la
  part des poids disponibles.
- Sous 45 de fiabilité, le score est marqué `lecture_incomplete` et passe après les autres.
- Un titre suspendu n'est pas noté. Un titre coté qui ne s'est pas échangé à la séance l'est.
- Il faut 60 rendements pour les mesures de risque. En dessous, seule la liquidité est connue.
- Le bêta passe au BRVM Composite pour les séances où le BRVM-30, publié depuis 2023, couvre moins de
  90 % de l'année. L'indice utilisé est dans `indice_beta`.

Le sentiment (5 % au CDC) attend d'avoir prouvé son utilité (CDC §2.2.4). Les résultats sont dans la
collection `risk_scores`.

## Note des comptes (CDC §2.2.3)

Note sur 100 qui juge l'entreprise, quand le Safety Score juge le comportement du cours. Les deux sont
rangées ensemble dans `risk_scores`, mais aucune n'entre dans l'autre.

| Critère | Poids | Mesure |
|---|---|---|
| Rentabilité | 20 | résultat net / capitaux propres |
| Croissance sur quatre ans | 8 + 12 | chiffre d'affaires (40 %) et bénéfice (60 %), rapportés à ceux d'il y a quatre ans |
| Solidité | 20 | capitaux propres / total du bilan ; ratio de solvabilité pour les services financiers |
| Prix payé | 20 | bénéfice par action / cours, l'inverse du PER |
| Dividende | 20 | dernier dividende net / cours |

**Points** : la médiane du secteur vaut 50 points, le double de la médiane 100, et une perte ou un
dividende nul 0. Entre les deux, les points sont proportionnels.

**Règles** :
- Le secteur est celui du BOC (`instruments.secteur`). S'il compte moins de cinq sociétés avec la
  mesure, ou si sa médiane n'est pas positive, la comparaison se fait avec toutes les sociétés hors
  services financiers. Une société financière ne se compare qu'aux autres sociétés financières.
- Un critère absent n'est pas compté. Sous 60 % des poids, il n'y a pas de note (`note_comptes` vide).
- Les comptes de plus de deux ans sont écartés.
- Une société cotée depuis moins d'un an et sans dividende connu n'est pas pénalisée sur ce critère.

`comptes` garde le détail : exercice, part des poids disponibles (`couverture`) et, pour chaque critère,
la valeur, la médiane, le groupe comparé et les points.

## Prévision de volatilité (CDC §2.2.2)

Volatilité attendue de chaque titre coté sur les 5, 20 et 60 prochaines séances, annualisée. Elle dit
de combien le cours peut bouger, jamais dans quel sens.

La prévision est la moyenne, en variance, de deux estimations :
- la **volatilité historique** sur un an ;
- un modèle **GARCH(1,1)** propre au titre, estimé sur quatre ans (1 000 séances) : après des séances
  agitées, il prévoit encore de l'agitation, puis un retour vers la moyenne du titre.

**Règles** :
- Avec moins de 250 cotations sur quatre ans, le titre garde sa seule volatilité historique (`methode`
  vaut alors `historique`). Sous 60 rendements, il n'a pas de prévision.
- Une séance sans cotation compte comme une séance sans mouvement.
- Le modèle est ajusté à chaque séance, en une seconde pour toute la cote.
- Les titres suspendus sont exclus.

`predictions` garde une ligne par titre, séance et horizon : `volatilite`, `volatilite_historique` et
`methode`, et les trois prix de la fourchette. `--evaluer` rejoue les prévisions depuis 2012 et mesure
leur erreur face à la volatilité historique seule, ainsi que la justesse des fourchettes.

## Fourchettes de prix (CDC §2.2.2)

Trois scénarios par titre à 5, 20 et 60 séances, en FCFA, tirés de la volatilité prévue. Ce sont des
scénarios de risque, pas des objectifs de cours.

| Champ | Scénario | Lecture |
|---|---|---|
| `prix_5` | bas | le cours finit plus bas 5 fois sur 100 |
| `prix_50` | médian | le cours du jour, car le sens du cours ne se prévoit pas |
| `prix_95` | haut | le cours finit plus haut 5 fois sur 100 |

**Calcul** : la volatilité prévue donne le mouvement attendu d'ici l'horizon (30 % par an font 8,5 %
sur 20 séances). La borne basse est à environ 1,3 fois ce mouvement et la borne haute à 1,8 fois.

**Réglage des bornes** : une fois par semaine, le batch refait les prévisions des cinq dernières
années, une par semaine et avec les seuls cours connus à leur date. Les bornes sont celles que 5 % des
cours ont dépassées de chaque côté, tous titres confondus. Toutes les séances d'une semaine utilisent
les bornes réglées à la dernière séance de la semaine d'avant.

**Suivi** : `calibrations` garde une ligne par réglage et par horizon : `bas`, `haut`, et la justesse
sur la dernière année (`previsions`, `dedans`, `sous`, `sur`). Une fourchette juste contient le cours
dans 90 % des cas (`dedans`).

## Note de risque des obligations (CDC §4.3.2)

Note sur 100 (100 = plus sûr) qui répond à une seule question : quel est le risque que l'émetteur ne
rembourse pas ? Elle ne se compare pas au Safety Score des actions.

1. **Niveau** : la note des agences, sur l'échelle de S&P. La note de l'obligation passe avant celle de
   son garant, puis celle de son émetteur.
2. **Vie moyenne** : temps moyen avant que le capital soit rendu, d'après l'échéancier.
3. **Risque de défaut** : part des États en défaut, pour ce niveau et cette durée, dans l'étude de S&P
   (dette en monnaie locale, 1993 à 2024). 0,1 % ou moins donne 100 points, 1 % 62, 2 % 50, 5 % 35,
   10 % 23, et 40 % ou plus 0.

**Choix du niveau** :
- S&P, Moody's et Fitch passent avant Bloomfield et GCR, et la note en monnaie locale avant celle en
  devises. Avec plusieurs agences, c'est la note du milieu ; avec deux, la moins bonne.
- Une note régionale est ramenée à l'échelle internationale (`REGIONALES`) : AAA vaut BB, AA vaut BB-,
  A vaut B+, BBB vaut B, BB vaut B-. Elle ne dépasse pas de plus de deux crans celle de l'État.
- Une note de plus de deux ans ne sert que s'il n'y en a pas d'autre (`note_ancienne`). L'obligation
  est alors classée après les autres. Une fiche dont la validité est finie sert encore, et `etat` la
  signale.

**Pas de note** : `motif` vaut `sans_note_agence`, `etat_inconnu` (l'émetteur est à ajouter à `ETATS`),
`echeance_inconnue` ou `proche_echeance` (moins de 30 jours).

`bond_scores` garde une ligne par obligation et par séance : `note`, `risque_defaut_pct`, `vie_moyenne`,
`niveau`, `origine` et les `agences` retenues. Deux informations sont rangées à côté, sans compter dans
la note : les échanges sur un an (`seances_echangees` sur `seances_suivies`) et `sensibilite_taux`, la
baisse du prix en % si les taux montent d'un point.

## Installation & usage

```bash
pip install -e "apps/scraper[dev]" -e "apps/agents[dev]"     # depuis la racine, dans le venv
python -m brvm_agents.safety          # fiabilité, Safety Score et note des comptes de la dernière séance
python -m brvm_agents.safety --tout   # toutes les séances déjà notées, après une correction de l'historique
python -m brvm_agents.volatilite            # volatilité et fourchettes de la dernière séance
python -m brvm_agents.volatilite --tout     # toutes les séances déjà notées, bornes comprises
python -m brvm_agents.volatilite --evaluer  # justesse sur le passé, sans rien ranger (deux minutes)
python -m brvm_agents.obligations           # note de risque des obligations, dernière séance
python -m brvm_agents.obligations --tout    # toutes les séances, après une nouvelle note d'agence
```

## Tests

```bash
pytest apps/agents
uvx ruff check apps/agents
uvx ruff format --check apps/agents
uvx ty check apps/agents   # venv activé, pour trouver les dépendances
```

## Structure

```
brvm_agents/
  config.py     connexion MongoDB, taux sans risque
  batch.py      tâches taskiq, planification et publication
  alertes.py    alertes internes par email
  indicateurs.py  RSI, MACD, Bollinger, stochastique, EMA, Z-score, ADX, ATR, OBV
  fiabilite.py  score de fiabilité des données (F01-09)
  etat.py       date et couverture de chaque jeu de données (F01-12)
  safety.py     métriques de risque + Safety Score + stockage + CLI
  comptes.py    note des comptes, comparée au secteur
  volatilite.py  prévision de volatilité à 5, 20 et 60 séances (GARCH et historique)
  fourchettes.py  scénarios de prix bas, médian et haut, bornes et justesse
  obligations.py  note de risque des obligations
tests/          pytest (données synthétiques et base temporaire)
```
