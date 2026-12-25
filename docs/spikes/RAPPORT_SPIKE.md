# Spike Données BRVM — Rapport de faisabilité

**Date :** 21 juillet 2026
**Question posée :** peut-on alimenter BRVM·AI en données de marché fiables, et à quel prix ?
**Verdict :** **OUI — mais deux exigences MUST du cahier des charges sont infaisables en l'état.**

---

## 1. Verdict par question

| Question du spike | Réponse | Détail |
|---|---|---|
| Les données sont-elles accessibles ? | **Oui** | HTTP 200 sans blocage, pas de protection anti-bot rencontrée |
| Le scraping est-il autorisé ? | **Oui, sous condition** | `robots.txt` impose `Crawl-delay: 10` ; aucun chemin utile interdit |
| Les 47 titres sont-ils récupérables ? | **Oui** | 47/47 extraits, avec OHLC + volume + valeur transigée |
| L'historique remonte-t-il à 1998 ? | **Non** | Archive accessible ≈ **2018 → 2026** (~8 ans) |
| Les données sont-elles cohérentes ? | **Selon la source** | PDF : 47/47 cohérents. Page HTML : **17/47** |
| Les obligations sont-elles exploitables ? | **Partiellement** | Ni duration ni notation AMF disponibles |

---

## 2. Deux sources, très inégales

### Source A — Page HTML `/fr/cours-actions/0`

- Temps quasi-réel, horodatage serveur explicite (`Mardi, 21 juillet, 2026 - 19:53`), `Cache-Control: no-cache`
- 47 actions + 269 obligations
- **Problème bloquant :** les champs dérivés sont incohérents avec les champs bruts de la même page.

Exemple constaté (séance du 21/07/2026) :

| Titre | Cours veille | Clôture | Variation publiée | Variation recalculée |
|---|---|---|---|---|
| CBIBF | 26 500 | 26 250 | **−4,55 %** | −0,94 % |
| BOAN | 5 295 | 5 195 | **−3,53 %** | −1,89 % |

Seules **17 lignes sur 47** sont arithmétiquement cohérentes. La cause probable est un cache partiel côté BRVM (colonne « cours veille » rafraîchie, colonne « variation » non).

> **Règle d'ingénierie qui en découle :** ne jamais stocker un champ dérivé publié. On stocke les cours bruts et on recalcule tout. La détection d'anomalies (F01-04) doit inclure une règle « écart entre variation publiée et variation recalculée > 0,02 pt ».

### Source B — Bulletin Officiel de la Cote (PDF quotidien) ✅ **source de référence**

URL prédictible : `https://www.brvm.org/sites/default/files/boc_YYYYMMDD_2.pdf`

- **Cohérence : 47/47.** Variation publiée = clôture / cours précédent, sans exception.
- **Plus riche que la page web** : cours précédent, ouverture, clôture, volume, valeur transigée, variation annuelle, dernier dividende (montant + date), **rendement net**, **PER**, code secteur, et les 3 indices (Composite, 30, Prestige) avec variation jour et annuelle.
- PDF **texte**, jamais scanné, sur toute la profondeur testée (2018 → 2026).

**Piège technique résolu :** le BOC utilise l'espace à la fois comme séparateur de milliers (`15 930`) et comme séparateur de colonnes — le parsing textuel est donc ambigu et produit des valeurs fausses silencieusement (`15 930 15 930` → `1593015930`). La solution retenue segmente les colonnes sur les **coordonnées x** des mots (écart intra-nombre ≈ 2 pt, écart inter-colonnes ≈ 10 pt). Implémenté et validé dans `extract_boc.py`.

---

## 3. Ce qui invalide le cahier des charges

### 3.1 F01-02 « historique OHLCV depuis 1998 » (MUST) — **infaisable**

Sondage de l'archive BOC par année (jours ouvrés de juin) :

| 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|
| ✅ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | ✅ | ✅ |

Rien avant 2018. 2005, 2000, 1998 : aucun fichier. *(2021 : absent sur les dates sondées — à confirmer, possible variante de nommage plutôt qu'un trou réel.)*

**Impact ML :** ~2 000 séances par titre au lieu des ~7 000 supposées. Prophet et XGBoost s'en accommodent. Le **LSTM bidirectionnel est le point de tension** — 2 000 points pour un modèle à forte capacité, sur des titres dont beaucoup sont peu liquides, c'est mince. L'objectif Phase 2 « RMSE < 5 % » (§9.3) est à re-valider sur données réelles avant de s'y engager.

**Options :** (a) réviser F01-02 à « depuis 2018 » ; (b) acheter l'historique auprès de la BRVM ou d'une SGI ; (c) descoper le LSTM en v1 et livrer Prophet + XGBoost.

### 3.2 F01-05 « obligations : taux, duration, rating AMF » (MUST) — **partiellement infaisable**

Les 269 lignes obligations exposent : code, nom, date d'émission, date de maturité, cours, coupon couru, dernier paiement.

- **Duration : absente.** Calculable, mais nécessite l'échéancier complet des flux — non publié.
- **Notation AMF : absente.** Aucun champ de rating dans la source.
- **Qualité douteuse :** dates de maturité vides sur une partie des lignes, et des obligations **arrivées à échéance depuis des années restent listées** (ex. `BHB 6.25% 2012-2017`). Le référentiel obligataire demandera un nettoyage manuel.

Le taux de coupon n'existe que **noyé dans le libellé** (`GSS BAOBAB 6,80% 2024-2029`) — extractible par regex, mais c'est une convention d'affichage, pas un champ, donc fragile.

### 3.3 §3.1 « Kafka > 10 000 events/s » — **surdimensionné d'un facteur ~9 500**

316 instruments rafraîchis toutes les 5 minutes = **1,05 event/s**. Même à 60 s de période, on est à 5,3 events/s.

La source de référence (BOC) est par ailleurs **un fichier quotidien**, pas un flux. L'architecture réelle est un batch journalier + un poll HTML léger — pas de l'event-streaming. Kafka, son cluster, son exploitation et la compétence associée coûtent cher pour un débit que gère une simple table Postgres avec un `cron`.

> **Recommandation :** sortir Kafka de la v1. Le réintroduire si et seulement si un besoin réel de replay ou de multi-consommateurs émerge. Cela allège aussi la Phase 1 (6 semaines) et le poste DevOps (3 mois-homme).

---

## 4. Qualité mesurée sur l'extraction réelle

Extraction du 22/06 au 21/07/2026 : **22 séances, 1 033 lignes, 47 titres, 0 séance manquante, 0 valeur nulle.**

| Contrôle | Résultat |
|---|---|
| Cohérence variation publiée vs recalculée | **1 033 / 1 033** |
| Continuité `cours_precedent(J)` = `clôture(J−1)` | **982 / 986** |
| Cours ≤ 0 ou volume négatif | 0 |

Les **4 discontinuités sont toutes des détachements de dividende**, vérifiés arithmétiquement :

- TTLS : 4 110 − 176,65 (dividende, ex-date 16/07) = 3 935 ✅
- ETIT : 37 − 0,92 (ex-date 30/06) = 36 ✅
- BICC et PALC : même motif

**Conséquence favorable :** F01-07 (détection des ajustements de capital) est implémentable **sans source externe** — le BOC publie le montant et la date du dividende sur la même ligne que la cotation. La règle est : une rupture de continuité doit être expliquée par un dividende connu, sinon elle est signalée comme anomalie.

Deux réserves de parsing relevées :
- Le montant du dividende ETIT est extrait `,92` au lieu de `0,92` — le zéro de tête saute. La colonne dividende n'est pas encore dans l'extracteur ; à traiter quand elle y entrera.
- Une séance (25/06) ne compte que 46 titres — titre non coté ce jour-là. Comportement normal, mais le pipeline ne doit pas supposer 47 lignes par séance.

Le BOC contient par ailleurs un **carnet d'ordres** (meilleures limites achat/vente) non exploité ici — gisement de données supplémentaire pour le scoring de liquidité.

---

## 5. Coût d'accès aux données

| Opération | Volume | Coût |
|---|---|---|
| Backfill historique complet | ~2 000 PDF | **~5,6 h** (one-shot, à 10 s/requête) |
| Mise à jour quotidienne | 1 PDF | ~10 s/jour |
| Poll temps réel (séance) | 1 page HTML / 5 min | négligeable |

L'accès aux données n'est **pas** un poste de coût. Le `Crawl-delay: 10` est parfaitement compatible avec le besoin — c'est même confortable.

---

## 6. Livrables

> Scripts et données retirés du dépôt le 25/12/2026, l'extracteur est repris
> dans `apps/scraper/brvm_scraper/boc.py` ; dernière version : commit `2acad60`.

| Fichier | Contenu |
|---|---|
| `extract_boc.py` | Extracteur BOC → CSV, segmentation par coordonnées, cache disque, respect du crawl-delay |
| `probe_boc.py` | Sonde de stabilité du format sur l'archive |
| `out/brvm_actions_30j.csv` | 1 033 lignes — 22 séances × 47 titres |
| `out/actions_snapshot.csv` | Snapshot page HTML (pour comparaison de cohérence) |
| `out/pdf_cache/` | 20 BOC bruts (cache, évite de re-solliciter le site) |

---

## 7. Recommandations

1. **Adopter le BOC PDF comme source de référence**, la page HTML uniquement pour le temps réel intra-séance (avec recalcul systématique des dérivés).
2. **Réviser F01-02** : « historique depuis 2018 » — ou budgéter l'achat de l'historique 1998-2018 si le LSTM est jugé non négociable.
3. **Réviser F01-05** : retirer duration et rating AMF du périmètre v1, ou les sourcer ailleurs (AMF-UMOA en direct, SGI partenaire).
4. **Retirer Kafka de la v1.** Postgres + cron + Redis suffisent au débit constaté.
5. **Confirmer le trou 2021** avant de figer la profondeur d'historique.
6. **Question ouverte au juriste :** l'usage et la rediffusion commerciale des données BOC. `robots.txt` autorise la collecte technique — cela ne dit rien du droit de rediffuser. À traiter dans la même consultation que la question du conseil en investissement (F04-02).

---

*Spike réalisé sur données réelles brvm.org, 21 juillet 2026.*

---

# Addendum — Sources multiples, flottant et obligations (21 juillet 2026)

Recherche déclenchée par la question « existe-t-il d'autres sources ? ». **Supersede le §3.1**
sur la profondeur d'historique.

## A. Sources de prix alternatives (vérifiées)

| Source | Accès | Profondeur | Concordance vs BOC | Verdict |
|---|---|---|---|---|
| **GitHub `Fredysessie/brvm-data-public`** | CSV raw | **1998→présent** (SNTS : 6 468 séances) | **147/147 exact** (7 titres × 21 j) | ✅ backfill 1998 |
| **Sika Finance** (API `POST /api/general/GetHistos`) | JSON, 47/47 tickers | 2007→présent | cohérent | ✅ complément OHLC + secours |
| african-markets.com | HTML | — | — | ❌ opt-out IA |
| Twelve Data / Yahoo / EODHD | API | — | — | ❌ ne couvrent pas la BRVM |
| investir.ci / abidjan.net/bourse | — | — | — | ❌ morts |

**Profondeur utile réelle (rupture nette en 2014, mesurée sur Sonatel)** :
- **Clôtures : fiables depuis 1998** (~6 400 points sur les titres liquides).
- **Vrais haut/bas : seulement depuis ~2014.** Avant, O=H=L=C (synthétiques).

**Conséquence ML :** le LSTM est **réhabilité** sur les clôtures des titres liquides
(la réserve du §3.1 tombe). Mais la densité varie fortement : Sonatel ~63 séances/trimestre
depuis 2010, des petites capitalisations 37 voire 0. → **modèles à étager par liquidité**,
ce que le CDC ne prévoit pas.

## B. Flottant par société — RÉSOLU

Fiche société officielle BRVM (`/fr/emetteurs/societes-cotees/{slug}`). Vérifié sur AGL :
nombre d'actions **54 435 300**, **flottant 25,01 %**, capital social, actionnariat, CA,
résultat net, dividende. Source officielle donc licite. Donnée annuelle (AGL datée du
31/12/2022). Débloque la métrique liquidité du Safety Score.

## C. Obligations — exploitables à ~80 % sans source externe

Pages 4–8 du BOC (non ouvertes au spike n°1) : chaque ligne porte taux de coupon,
échéance, **fréquence (A/S/T)**, montant du coupon, prochaine date, valeur nominale,
type d'amortissement, cours, coupon couru.

| Donnée | Piste | Statut |
|---|---|---|
| Coupon / échéance / nominal | BOC | ✅ déjà là |
| Duration | Calcul interne (décoder amort. `AC`/`ACD`) | ✅ dérivable |
| Notation corporate | Fiches PDF Bloomfield/WARA (BRVM) | ⚠️ 28/45, PDF épars |
| Notation souveraine | Rating pays (Moody's/S&P/Fitch) | ⚠️ source distincte |
| Référentiel sale (titres échus listés) | Filtrage par date d'échéance | ⚠️ à coder |

**Piège structurel :** l'obligation de notation exclut les États — or la majorité des
207 lignes obligataires sont **souveraines** (État du Mali, TPCI, TPBF…). Le Safety Score
obligataire aura donc **deux régimes de notation** (corporate + souverain), non prévu au CDC.

## D. Bonus indices

La page 0 du BOC publie en quotidien les **8 indices sectoriels** + Composite + BRVM-30 +
Prestige (niveau, évol. jour/annuelle, PER moyen). Complète l'historique GitHub (Composite
depuis 1998 ; BRVM-30 seulement depuis 2023 ; sectoriels partiels). À noter : le CDC parle
de **BRVM-10, indice supprimé en 2020** (remplacé par BRVM-30) — beta à recalculer contre
BRVM-30 ou Composite.

*Addendum du 21 juillet 2026. Sources vérifiées en direct.*
