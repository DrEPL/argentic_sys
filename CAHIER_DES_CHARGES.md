**BRVM·AI**

**Plateforme Multi-Agents d'Analyse et de Conseil Financier**

Bourse Régionale des Valeurs Mobilières (BRVM) — UEMOA

**CAHIER DES CHARGES TECHNIQUE ET FONCTIONNEL**

|                        |                                                              |
|------------------------|--------------------------------------------------------------|
| **Champ**              | **Détail**                                                   |
| **Nature du document** | Cahier des Charges — Spécification Complète                  |
| **Version**            | 1.2.0 — Décembre 2026                                        |
| **Statut**             | Draft — révisé post-analyse BRVMetrics et flux d'agents (v1.2) |
| **Classification**     | Confidentiel — Usage Interne                                 |
| **Technologie cible**  | Python · FastAPI · taskiq · LangGraph · Claude Haiku 5.5 · OpenFGA · LangMem · Qdrant · Next.js |
| **Architecture**       | SaaS Multi-tenant · Microservices · Batch + temps réel léger |
| **Marché cible**       | BRVM — 8 pays UEMOA · 48 sociétés cotées (décembre 2026)     |

**Note de révision — v1.2 (Décembre 2026)**

Cette version intègre l'analyse de BRVMetrics (brvmetrics.com, méthodologie v1.22), la vérification de son dépôt de données public le 18/12/2026, et la nouvelle architecture des agents (voir DECISIONS.md). Principaux changements :

• Sources : le backfill passe sur le dépôt public harzat/brvm-data-public, l'ancien ne répondant plus ; nouvelles données : fondamentaux, dividendes, avis officiels, suspensions — §2.1.

• Qualité des données : score de fiabilité par titre, règles de rejet journalisées, ajustement obligatoire des fractionnements, correction des colonnes inversées du dépôt public — F01-02, F01-04, F01-07, F01-09.

• Agents : architecture en deux couches, un batch du soir sans LLM puis un seul Conseiller LLM avec outils orchestré par LangGraph, à la place du Hierarchical Process CrewAI — §2.2, §4.3, §5.1.

• Prédicteur réorienté vers la volatilité et des fourchettes ; prédiction de cours retirée de la v1 ; métrique « RMSE < 5 % » abandonnée — §2.2.2, §5.6, §9.3.

• Stack : taskiq remplace Celery pour les tâches et la planification ; LangGraph orchestre le Conseiller ; LLM Claude Haiku 5.5 en v1, avec migration prévue vers un modèle open source auto-hébergé — §4, §5.1, §5.7, §5.9.

• Autorisations : OpenFGA gère l'AuthZ fine, la hiérarchie multi-tenant et les droits liés aux abonnements — §2.5, §3.3, §5.8, §6.1.3.

• Safety Score : liquidité en valeur absolue avec flottant, renormalisation des poids, exclusion des titres suspendus ; nouvelle note des comptes sectorielle — §2.2.3.

• Sentiment et RAG : avis officiels BRVM comme corpus principal ; sentiment évalué sur les rendements après publication — §2.2.4, §2.2.5.

• Dashboard et alertes : dividendes, réaction aux publications, méthodologie publique et état des données, simulation historique, garde-fous de signal — §2.3, §2.4.

• Juridique : accords de licence BRVM et SikaFinance obligatoires avant toute offre payante — §2.1, §6.2.

**Note de révision — v1.1 (Juillet 2026)**

Cette version intègre les conclusions du spike de faisabilité des
données (voir DECISIONS.md à la racine du dépôt). Principaux changements
:

• Retrait d'Apache Kafka du périmètre v1 (débit réel \~1 évén./s) —
§3.1, §4.2, §5.4.

• Architecture de données à trois sources : Bulletin Officiel de la Cote
(référence), dépôt public (backfill 1998), Sika Finance (complément
OHLC) — §2.1.

• Historique révisé : clôtures depuis 1998, OHLC complet depuis \~2014 —
F01-02.

• BRVM-10 remplacé par BRVM-30 (indice supprimé en 2020) — §1.3.1,
§2.2.3.

• Obligations : duration calculée en interne, notation partielle
(Bloomfield/WARA + rating pays) — F01-05.

• À arbitrer (juriste) : tension alertes achat/vente (F04-02) vs refus
de conseil direct (§2.2.5).

# **1. PRÉSENTATION DU PROJET**

## **1.1 Contexte et enjeux du marché financier UEMOA**

La Bourse Régionale des Valeurs Mobilières (BRVM) est la place boursière
commune des huit États membres de l'Union Économique et Monétaire
Ouest-Africaine (UEMOA) : Bénin, Burkina Faso, Côte d'Ivoire,
Guinée-Bissau, Mali, Niger, Sénégal et Togo. Opérationnelle depuis 1998
et basée à Abidjan, elle est l'une des rares bourses régionales unifiées
au monde et constitue un levier stratégique de financement du
développement en Afrique de l'Ouest.

En janvier 2026, la capitalisation boursière du marché des actions a
atteint 14 069 milliards FCFA, soit une progression de 25,26 % sur
l'année 2025. Ce dynamisme s'accompagne d'une diversification croissante
des instruments disponibles : actions, obligations d'État, obligations
corporate, OPCVM (Organismes de Placement Collectif en Valeurs
Mobilières), sukuk islamiques, et bientôt ETF et produits dérivés dans
le cadre de la vision BRVM Horizon 2030.

Malgré cette croissance remarquable, le marché souffre de plusieurs
déficits structurels qui freinent l'inclusion des investisseurs
particuliers et limitent la profondeur du marché :

-   Déficit d'information : les données de marché sont fragmentées, peu
    structurées, difficilement accessibles en temps réel et nécessitent
    une expertise technique pour être exploitées.

-   Absence d'outils d'aide à la décision accessibles : les
    investisseurs institutionnels disposent d'outils analytiques
    propriétaires, mais les particuliers et les PME n'ont accès qu'à des
    informations brutes sans analyse ni recommandation.

-   Barrière linguistique et pédagogique : une majorité de la population
    en zone UEMOA n'a pas accès à une éducation financière suffisante
    pour interpréter les indicateurs boursiers.

-   Manque de personnalisation : il n'existe pas de plateforme capable
    d'adapter ses recommandations au profil de risque individuel de
    l'investisseur, à son horizon temporel et à ses objectifs
    patrimoniaux.

-   Latence de l'information : les signaux de marché parviennent aux
    investisseurs avec un délai qui les pénalise face aux acteurs
    institutionnels.

C'est dans ce contexte que s'inscrit le projet BRVM·AI : une plateforme
SaaS multi-agents basée sur l'intelligence artificielle, conçue pour
démocratiser l'accès à l'analyse financière de qualité institutionnelle,
fournir des analyses de risque fiables sur les instruments cotés à la
BRVM, et
offrir un conseiller financier IA personnalisé, disponible 24h/24, en
français et en langues locales.

## **1.2 Objectifs du projet**

### **1.2.1 Objectif principal**

Concevoir, développer et commercialiser une plateforme SaaS
intelligente, nommée BRVM·AI, qui exploite un système d'agents en deux
couches (calculs batch sans LLM, puis un conseiller LLM doté d'outils)
pour analyser les données de la BRVM, prévoir la volatilité des
instruments financiers cotés, évaluer automatiquement le risque de
chaque titre, et fournir des recommandations
d'investissement personnalisées via un conseiller financier
conversationnel propulsé par un Large Language Model (LLM).

### **1.2.2 Objectifs spécifiques**

-   Collecter, normaliser et stocker en temps réel toutes les données du
    marché BRVM (cours OHLCV, volumes, capitalisations, dividendes,
    informations corporate).

-   Entraîner des modèles de prévision de la volatilité et du risque
    (volatilité réalisée, GARCH, fourchettes par quantiles) sur
    l'historique complet des titres BRVM. La prédiction de cours
    directionnelle n'est pas un objectif v1 (spike ML du 03/08/2026).

-   Implémenter un agent de scoring de risque multicritères (volatilité,
    liquidité, ratio de Sharpe, Value-at-Risk, beta sectoriel).

-   Développer un agent d'analyse de sentiment financier sur les
    actualités économiques UEMOA (NLP, FinBERT).

-   Déployer un conseiller financier IA conversationnel avec RAG
    (Retrieval-Augmented Generation) sur une base de connaissances
    BRVM/AMF-UMOA et mémoire long-terme utilisateur via LangMem.

-   Offrir un tableau de bord temps réel avec cotations live, graphiques
    interactifs et classement des titres par score de sûreté.

-   Construire une architecture SaaS multi-tenant scalable, sécurisée et
    maintenable, déployable sur cloud africain (OVH West Africa, AWS
    af-south-1).

## **1.3 Périmètre du projet**

### **1.3.1 Périmètre inclus (In-Scope)**

-   Ingestion de données BRVM : cours boursiers (actions et
    obligations), indices BRVM-30, BRVM-Composite, Prestige, Principal
    et sectoriels (nomenclature 2025), volumes d'échange, avis et
    annonces corporate, fondamentaux et dividendes.

-   Prévision de volatilité et de risque, avec scénarios en
    fourchettes, sur tous les titres de la cote BRVM (actions et
    obligations).

-   Scoring de risque automatisé par titre et par portefeuille simulé.

-   Analyse de sentiment sur les dépêches économiques (Agence Ecofin,
    Reuters Afrique, journaux officiels UEMOA).

-   Conseiller IA conversationnel en français (extension wolof/anglais
    en v2).

-   Dashboard web (Next.js) responsive, accessible sur desktop et
    mobile.

-   Système d'alertes multi-canal (email, SMS, push notifications).

-   API REST + WebSocket pour intégration tierce.

-   Authentification multi-tenant, autorisations fines (OpenFGA) et
    plans d'abonnement (Starter, Pro, Enterprise).

### **1.3.2 Périmètre exclu (Out-of-Scope) — Version 1.0**

-   Exécution directe d'ordres de bourse (pas de connexion aux
    SGI/courtiers en v1).

-   Support des marchés hors BRVM (LSE, NYSE, Euronext…).

-   Application mobile native iOS/Android (prévue en v2, responsive web
    suffisant en v1).

-   Trading algorithmique automatisé (les décisions d'investissement
    restent à la charge de l'utilisateur).

-   Prédiction de cours directionnelle (J+1, J+7, J+30) : elle ne bat
    pas la marche aléatoire au pas journalier (spike ML du 03/08/2026).

-   Gestion comptable ou fiscale des portefeuilles.

# **2. BESOINS FONCTIONNELS**

## **2.1 Module Données & Ingestion (F01)**

Le système doit être capable de collecter automatiquement l'intégralité
des données de marché disponibles sur la BRVM, sans intervention
humaine, avec une fréquence paramétrable selon le type de données.

|            |                                                                                                                                                            |              |                |
|------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------|----------------|
| **ID**     | **Fonctionnalité**                                                                                                                                         | **Priorité** | **Complexité** |
| **F01-01** | Cotations de séance : poll de la page BRVM (intra-séance) + Bulletin Officiel de la Cote quotidien (source de référence)                                   | MUST         | Haute          |
| **F01-02** | Historique OHLCV : clôtures fiables depuis 1998, OHLC complet depuis \~2014 (backfill dépôt public harzat/brvm-data-public + Sika Finance). À l'ingestion du dépôt public, inverser « Plus bas » et « Ouverture » sur les lignes dont la variation est écrite avec un point décimal (depuis 2019) | MUST | Moyenne |
| **F01-03** | Ingestion des avis et annonces corporate : dividendes (brut, net, détachement, paiement), AG, états financiers, notations, fractionnements, suspensions (≈ 7 500 avis BRVM depuis 1996, PDF archivés) | MUST | Moyenne |
| **F01-04** | Normalisation et validation des données : règles de rejet documentées (jour férié, copie exacte de la veille, pointe isolée > 25 % qui revient aussitôt), contrôle OHLC (ouverture et clôture dans la fourchette haut-bas), journal des lignes écartées | MUST | Haute |
| **F01-05** | Données obligations : coupon, échéance, fréquence (BOC) ; duration calculée en interne ; notation Bloomfield/WARA (28 corporate) + rating pays (souverain) | MUST         | Haute          |
| **F01-06** | Flux RSS d'actualités économiques UEMOA (Ecofin, AFP, Reuters)                                                                                             | SHOULD       | Faible         |
| **F01-07** | Détection et ajustement des fractionnements, attributions gratuites et dividendes exceptionnels à partir des avis BRVM (ex. SONATEL 10 pour 1 au 26/10/2026), signalés sur les graphiques | MUST | Haute |
| **F01-08** | Export des données brutes en CSV/JSON via API                                                                                                              | COULD        | Faible         |
| **F01-09** | Score de fiabilité des données par titre (0 à 100) : pénalités pour cours absent, dernier cours ancien, historique court, séances sans volume, cours figés, dividende non confirmé ; « fragile » sous 60 | MUST | Moyenne |
| **F01-10** | Fondamentaux par titre : BNPA, PER, chiffre d'affaires, résultat net, dividende, nombre de titres, flottant, exercice de référence | MUST | Moyenne |
| **F01-11** | Statut de cotation : suspensions, reprises, radiations, nouvelles admissions | MUST | Faible |
| **F01-12** | État des données : date de dernière mise à jour et couverture de chaque jeu, contrôlées chaque jour. Retard signalé au-delà de 7 jours pour les cotations et le cours du dollar, de 21 jours pour les avis, et après 3 jours sans mise à jour réussie pour les autres données de référence. Couverture (part des éléments attendus présents en base) signalée sous 90 %, ou dès qu'il manque un des 11 indices ; pas de seuil pour les notations, que les agences révisent souvent en retard | SHOULD | Faible |

**Sources de données (révision v1.2) — vérifiées le 18/12/2026 :**

• Bulletin Officiel de la Cote (PDF quotidien BRVM) : source de
référence, cohérence vérifiée 1033/1033. La page HTML n'est utilisée
qu'en intra-séance, avec recalcul systématique des champs dérivés.

• Dépôt public harzat/brvm-data-public (alimente BRVMetrics, mis à jour
chaque soir) : remplace l'ancien dépôt de backfill, qui ne répondait
plus le 18/12/2026. Contenu : 48 CSV d'actions (depuis 2006), 18 CSV
d'indices, fondamentaux, dividendes, 7 494 avis BRVM, suspensions,
journal des lignes de cours écartées. Défauts connus : colonnes « Plus
bas » et « Ouverture » inversées depuis 2019 (80 523 lignes),
fractionnement SONATEL de 2026 non ajusté, indices en clôture seule.
Source secondaire : le BOC fait foi en cas d'écart.

• Sika Finance : complément OHLC (haut/bas), fondamentaux et secours,
uniquement par des accès publics et documentés.

• Pages officielles BRVM : communiqués des émetteurs, paiement de
dividendes, cours des actions (délai 15 min), fiches émetteurs
(flottant).

**Licence (bloquant avant commercialisation)** : le dépôt public est
publié pour l'analyse personnelle, la formation et la vérification. Les
données de marché restent la propriété de la BRVM, de SikaFinance et de
RicheBourse : toute offre payante exige un accord de rediffusion avec
ces sources. Le code et les textes de BRVMetrics sont protégés : le
projet reprend des principes publiés, pas leur code ni leurs textes.

## **2.2 Module Multi-Agents IA (F02)**

Le cœur du système est organisé en deux couches (révision v1.2, voir
§4.3). La couche 1 est un batch du soir sans LLM : les agents
Collecteur, Prédicteur, Risk Manager et Sentiment sont des modules
Python déterministes et testables, enchaînés par le planificateur
taskiq après la publication du BOC. La couche 2 est un seul agent
conversationnel, le Conseiller : un graphe LangGraph autour d'un LLM
(Claude Haiku 5.5) qui appelle des outils pour lire les résultats déjà
calculés et vérifiés. Le LLM ne calcule aucun
chiffre lui-même.

### **2.2.1 Agent Collecteur (F02-A1)**

Rôle : Centraliser, nettoyer et structurer les flux de données brutes
issus de la couche ingestion. Il transforme les données en
représentations normalisées (DataFrames, séries temporelles)
consommables par les autres agents.

-   Normalise les cours en FCFA et en USD (taux de change BCEAO).

-   Calcule les indicateurs techniques avec des réglages publiés : RSI
    14, MACD 12/26/9, Bollinger 20 ± 2 écarts-types, stochastique 14/3,
    moyennes mobiles EMA 20/50/200, Z-score sur 252 séances, ADX 14,
    ATR 14, OBV. Les indicateurs fondés sur la fourchette haut-bas (ATR,
    stochastique) ne sont calculés que sur les séances à OHLC fiable.
    Résultats rangés dans la collection indicators.

-   Détecte les valeurs aberrantes et les écarte sans imputation
    silencieuse : chaque ligne écartée ou corrigée est journalisée avec
    son motif.

-   Calcule chaque soir le score de fiabilité des données par titre
    (F01-09), transmis aux autres agents.

-   Publie les données normalisées vers Redis et la base, consommées par
    les autres agents.

### **2.2.2 Agent Prédicteur (F02-A2) — réorienté volatilité (v1.2)**

Rôle : Prévoir la volatilité et le risque de chaque titre à 5, 20 et 60
séances, et produire des scénarios en fourchettes. La prédiction de
cours directionnelle est retirée de la v1 : le spike ML du 03/08/2026
montre qu'elle ne bat pas la marche aléatoire au pas journalier (skill
−0,022 ; précision directionnelle 52,5 % contre 52,8 % pour la classe
majoritaire). BRVMetrics a fait le même constat et retiré sa projection
ARIMA.

-   Volatilité réalisée et modèle GARCH(1,1) par titre, avec repli sur
    la volatilité historique pour les titres peu liquides.

-   Fourchettes de prix par quantiles (5 %, 50 %, 95 %) dérivées de la
    volatilité prévue, présentées comme scénarios, jamais comme cible
    de cours.

-   Métriques de succès : calibration des fourchettes (taux de
    couverture observé proche du niveau annoncé) et gain de la
    prévision de volatilité face à la volatilité historique simple. Le
    critère « RMSE < 5 % sur J+1 » est abandonné : la marche aléatoire
    l'atteint déjà sur 44 titres sur 47.

-   La volatilité prévue alimente le Safety Score et l'alerte de
    dégradation de risque (F04-03).

-   Réentraînement hebdomadaire automatique et suivi de la calibration.

-   Re-test possible d'une prédiction directionnelle sur d'autres
    horizons (hebdomadaire, mensuel) ou avec des données exogènes
    (sentiment, fondamentaux, dividendes), sur les titres liquides
    uniquement.

### **2.2.3 Agent Risk Manager (F02-A3)**

Rôle : Évaluer le profil de risque de chaque titre et de chaque
portefeuille utilisateur selon une méthodologie quantitative rigoureuse.
Attribuer un score de sûreté global (Safety Score) de 0 à 100.

|                              |                                                                                    |                 |
|------------------------------|------------------------------------------------------------------------------------|-----------------|
| **Métrique**                 | **Description**                                                                    | **Pondération** |
| **Volatilité annualisée**    | Écart-type des rendements journaliers × √252                                       | 20 %            |
| **Ratio de Sharpe**          | (Rendement − Taux sans risque BCEAO) / Volatilité                                  | 20 %            |
| **Value-at-Risk 95 %**       | Perte maximale journalière avec 95 % de confiance (méthode historique)             | 15 %            |
| **Maximum Drawdown**         | Perte maximale de pic à creux sur fenêtre glissante 252j                           | 15 %            |
| **Liquidité**                | Composite : valeur moyenne échangée 50 % (échelle logarithmique de 10 000 FCFA à 50 M FCFA), fréquence de cotation 30 %, écart implicite haut-bas 20 % ; rotation du flottant en complément | 15 % |
| **Beta sectoriel**           | Sensibilité au BRVM-30 sur 1 an glissant (indice depuis 2023 ; fallback Composite) | 10 %            |
| **Score de sentiment**       | Impact moyen des avis et des news des 30 derniers jours                            | 5 %             |

**Règles de calcul (révision v1.2)** :

-   Une dimension absente n'est pas comptée négativement : les poids
    disponibles sont renormalisés et la fiabilité du score baisse.

-   Les titres suspendus (F01-11) sont exclus du classement.

-   Sous une fiabilité de 45, le score est affiché comme « lecture
    incomplète » et le Conseiller ne s'en sert pas pour conclure.

**Note des comptes (nouveau, v1.2)** : score fondamental de 0 à 100
qui complète le Safety Score. Cinq critères à 20 % : rentabilité,
croissance (40 % chiffre d'affaires, 60 % bénéfice), solidité, prix
payé (PER), dividende. Comparaison à la médiane du secteur s'il compte
au moins 5 sociétés, sinon à une catégorie plus large. Pas de note si
les critères disponibles pèsent moins de 60 %.

### **2.2.4 Agent Sentiment (F02-A4)**

Rôle : Analyser l'impact des actualités économiques et financières sur
les titres BRVM en utilisant le traitement naturel du langage (NLP) et
un modèle FinBERT fine-tuné sur des corpus financiers francophones.

-   Collecte et indexation des avis officiels BRVM (corpus principal :
    états financiers, rapports d'activité, AG, notations, changements
    de dirigeants) et des articles de presse économique (Agence Ecofin,
    Jeune Afrique Économie, Le Monde Afrique, journaux officiels UMOA).

-   Classification sentiment par article : positif / neutre / négatif
    avec score de confiance.

-   Association des articles aux sociétés cotées via entité nommée (NER)
    et dictionnaire BRVM.

-   Calcul d'un Sentiment Score agrégé par titre sur fenêtres 1j, 7j,
    30j.

-   Génération d'alertes sur pics de sentiment négatif (seuil
    configurable).

-   Critère d'acceptation : le score de sentiment d'un avis est évalué
    contre le rendement du titre à J+1, J+5 et J+20, brut et relatif au
    marché, sur l'historique des publications. Sans pouvoir explicatif
    mesuré, il n'entre pas dans le Safety Score.

### **2.2.5 Agent Conseiller IA (F02-A5)**

Rôle : Fournir un conseil financier personnalisé, pédagogique et
contextuel via une interface conversationnelle. C'est l'agent de
front-office du système, visible de l'utilisateur final. Il lit, par
des outils, les résultats calculés par la couche 1 pour produire des
réponses cohérentes et expliquées.

-   Outils en lecture seule : scores\_risque(filtre) sur risk\_scores ;
    fiche\_titre(ticker) et obligations() via l'API REST ;
    dividendes(ticker) ; avis(ticker, période) ; recherche\_docs(question)
    pour le RAG Qdrant ; profil\_utilisateur() pour la mémoire LangMem.

-   Modèle : Claude Haiku 5.5 (claude-haiku-5-5) en v1, via l'API
    Anthropic, branché dans LangGraph par une couche d'abstraction (le
    modèle se choisit par configuration). Migration prévue vers un
    modèle open source auto-hébergé dès que le budget d'hébergement le
    permet, à condition qu'il passe le banc d'évaluation du Conseiller
    (§5.9).

-   Chaque appel d'outil est autorisé par OpenFGA avec l'identité de
    l'utilisateur : le Conseiller n'a jamais plus de droits que la
    personne qui l'interroge.

-   Interface chat avec streaming de réponses (SSE).

-   RAG sur base de connaissances BRVM : règlements AMF-UMOA,
    prospectus, rapports annuels, fiches techniques des sociétés
    cotées, et PDF des avis officiels BRVM (≈ 7 400 documents, avec OCR
    pour les anciens documents scannés).

-   Mémoire long-terme par utilisateur via LangMem : mémorisation du
    profil de risque, des préférences, des titres en portefeuille et de
    l'historique des échanges.

-   Personnalisation selon le profil (Conservateur / Équilibré /
    Dynamique / Spéculatif).

-   Capacité à expliquer ses recommandations de manière pédagogique
    (mode débutant / expert).

-   Refus explicite de conseil d'investissement direct conforme à la
    réglementation AMF-UMOA.

-   Chaque chiffre cité provient d'un outil et porte sa source et sa
    date. Quand la fiabilité des données d'un titre est inférieure à
    45, le Conseiller répond « lecture incomplète » au lieu de conclure.

## **2.3 Module Dashboard & Visualisation (F03)**

|            |                             |                                                                              |
|------------|-----------------------------|------------------------------------------------------------------------------|
| **ID**     | **Fonctionnalité**          | **Description**                                                              |
| **F03-01** | Cours temps réel            | Affichage live des cours avec délai &lt; 5 min, variation jour, volume       |
| **F03-02** | Graphiques OHLCV            | Graphiques candlestick interactifs avec indicateurs techniques superposables |
| **F03-03** | Classement Safety Score     | Classement des titres du plus sûr au plus risqué avec score et indicateurs   |
| **F03-04** | Scénarios de risque         | Volatilité prévue et fourchettes de prix à 5, 20 et 60 séances, présentées comme scénarios et non comme prévisions de cours |
| **F03-05** | Portefeuille simulé         | Simulation de portefeuille avec P&L, allocation sectorielle, performance     |
| **F03-06** | Heatmap sectorielle         | Vue matricielle de la performance par secteur et par titre                   |
| **F03-07** | Flux d'actualités           | Feed temps réel d'actualités économiques avec score de sentiment associé     |
| **F03-08** | Tableau de bord obligations | Courbe des taux, YTM, duration, notation AMF par émetteur                    |
| **F03-09** | Calendrier des dividendes   | Dividendes brut et net, dates de détachement et de paiement, rendement, lien vers l'avis BRVM |
| **F03-10** | Réaction aux publications   | Rendement du titre à J+1, J+5 et J+20 après chaque publication, brut et relatif au marché |
| **F03-11** | Méthodologie et état des données | Page publique versionnée (poids, seuils, limites) et fraîcheur de chaque jeu de données |
| **F03-12** | Simulation historique       | Backtest exécuté à l'ouverture suivante avec frais SGI réels, comparé à « acheter et conserver » et à 100 trajectoires aléatoires |

## **2.4 Module Alertes (F04)**

|            |                                           |                    |
|------------|-------------------------------------------|--------------------|
| **ID**     | **Fonctionnalité**                        | **Canal**          |
| **F04-01** | Alerte franchissement de seuil de cours   | Email + Push + SMS |
| **F04-02** | Alerte signal IA (achat/vente suggéré)    | Email + Push       |
| **F04-03** | Alerte dégradation score de risque        | Email + Push       |
| **F04-04** | Alerte pic de sentiment négatif           | Push               |
| **F04-05** | Digest hebdomadaire des performances      | Email              |
| **F04-06** | Alerte annonce corporate (dividende, AGE, détachement à J-5, suspension de cotation) | Email + Push |
| **F04-07** | Alerte qualité des données (titre passé sous le seuil de fiabilité) | Interne (équipe) |

**⚠️ À arbitrer avec le juriste (révision v1.1) : l'alerte F04-02 «
signal achat/vente suggéré » peut constituer un conseil en
investissement au sens AMF-UMOA, en tension avec le refus explicite de
conseil direct (§2.2.5). Décision en attente — envisager une
reformulation en « signal informatif » ou un retrait en v1.**

**Garde-fous de signal (révision v1.2)** : quelle que soit la décision
sur F04-02, un signal d'entrée favorable est neutralisé si le RSI 14
dépasse 70, si le Z-score sur 252 séances dépasse 2,2 ou si la hausse
sur un mois dépasse 25 %. Une phase de cycle n'est affichée qu'à sa
deuxième séance consécutive.

## **2.5 Module SaaS & Abonnements (F05)**

|                         |                       |                            |                            |
|-------------------------|-----------------------|----------------------------|----------------------------|
| **Fonctionnalité**      | **Starter (Gratuit)** | **Pro (19 000 FCFA/mois)** | **Enterprise (Sur devis)** |
| **Cours temps réel**    | Délai 15 min          | Délai &lt; 5 min           | Temps réel                 |
| **Scénarios de risque** | 3 titres/jour         | Illimité                   | Illimité + API             |
| **Chat Conseiller IA**  | 20 messages/mois      | Illimité                   | LLM privé                  |
| **Alertes**             | 2 alertes             | Illimité                   | Illimité + Webhook         |
| **Portefeuille simulé** | 1 portefeuille        | 5 portefeuilles            | Illimité                   |
| **Export données**      | Non                   | CSV/JSON                   | API REST complète          |
| **Support**             | Communauté            | Email 48h                  | Dédié SLA 4h               |

**Gestion des droits et des abonnements (révision v1.2)** : plans et
fonctionnalités sont modélisés dans OpenFGA (§5.8). Une organisation
souscrit à un plan ; chaque fonctionnalité du tableau (cours temps réel,
Conseiller, scénarios de risque, alertes, export, API, webhook) est
rattachée aux plans qui l'incluent, et l'accès d'un membre découle de
l'abonnement de son organisation. La date de fin d'abonnement est portée
par une condition OpenFGA : un abonnement expiré coupe l'accès sans
traitement manuel. Les quotas chiffrés (20 messages/mois, 3 titres/jour,
2 alertes) sont comptés hors d'OpenFGA, par des compteurs Redis par
organisation et par période. Le paiement reste chez un prestataire
(mobile money et carte, à choisir) dont le webhook crée, prolonge ou
supprime l'abonnement dans OpenFGA.

# **3. BESOINS NON FONCTIONNELS**

## **3.1 Performance**

|                                                   |                                   |                        |
|---------------------------------------------------|-----------------------------------|------------------------|
| **Indicateur**                                    | **Cible**                         | **Méthode de mesure**  |
| **Latence API REST (P95)**                        | &lt; 200 ms                       | Prometheus + Grafana   |
| **Latence WebSocket (cours live)**                | &lt; 500 ms end-to-end            | Tests de charge Locust |
| **Temps de réponse Agent Conseiller (streaming)** | Premier token &lt; 1 s            | Mesure SSE côté client |
| **Prévision de volatilité (48 titres)**           | &lt; 30 s (exécution journalière) | Métriques taskiq (Prometheus) |
| **Chargement initial dashboard**                  | &lt; 2 s (LCP)                    | Lighthouse CI          |
| **Disponibilité (SLA)**                           | 99,5 % mensuel                    | UptimeRobot            |

## **3.2 Scalabilité**

L'architecture doit supporter une montée en charge progressive sans
refactoring majeur. Les objectifs de scalabilité sont définis sur trois
horizons temporels :

|                         |                         |                     |                                                 |
|-------------------------|-------------------------|---------------------|-------------------------------------------------|
| **Horizon**             | **Utilisateurs actifs** | **Requêtes/min**    | **Stratégie**                                   |
| **Lancement (M0-M6)**   | 0 – 500                 | &lt; 1 000 req/min  | Monolithe modulaire, 2 instances FastAPI        |
| **Croissance (M6-M18)** | 500 – 5 000             | &lt; 10 000 req/min | Microservices, Kubernetes HPA, CDN              |
| **Maturité (M18+)**     | 5 000 – 50 000          | &gt; 10 000 req/min | Multi-région, Redis Cluster, partitionnement DB |

## **3.3 Sécurité**

-   Authentification : JWT à courte durée de vie (15 min) + refresh
    token rotatifs (7 jours). OAuth2 avec Google et GitHub.

-   Chiffrement : TLS 1.3 sur toutes les communications. AES-256 pour
    les données sensibles au repos (profils utilisateurs, historiques de
    portefeuille).

-   Autorisations (AuthZ) : contrôle fin par relations (ReBAC) avec
    OpenFGA, vérifié à chaque requête API et à chaque appel d'outil du
    Conseiller (§6.1.3).

-   Isolation multi-tenant : hiérarchie organisation → équipes →
    utilisateurs modélisée dans OpenFGA, doublée d'un filtre tenant\_id
    systématique en base (défense en profondeur). Chaque tenant ne peut
    accéder qu'à ses propres données.

-   Protection API : Rate limiting par IP et par token (Nginx + Redis).
    Protection contre les attaques DDoS via Cloudflare.

-   Audit logs : Journalisation immuable de toutes les actions sensibles
    (connexion, modification de profil, accès aux données).

-   OWASP Top 10 : Validation systématique des entrées, protection CSRF,
    headers de sécurité HTTP (CSP, HSTS, X-Frame-Options).

-   Conformité : Respect du cadre juridique AMF-UMOA relatif aux
    services d'investissement numériques.

## **3.4 Maintenabilité & Qualité de code**

-   Couverture de tests : minimum 80 % (unit) + 60 % (intégration) sur
    les modules critiques (agents IA, API, ingestion données).

-   Documentation automatique : OpenAPI/Swagger pour toute l'API REST.
    Docstrings NumPy style pour les modules Python.

-   Linting et formatage : Ruff (Python), ESLint + Prettier
    (TypeScript/React). Pre-commit hooks obligatoires.

-   CI/CD : GitHub Actions avec pipeline de build, test, lint, security
    scan (Bandit, Safety) et déploiement automatique.

-   Versioning sémantique : SemVer 2.0 pour l'API et les librairies
    internes.

# **4. ARCHITECTURE GÉNÉRALE DU SYSTÈME**

## **4.1 Vue d'ensemble — Architecture en couches**

L'architecture de BRVM·AI suit un modèle en cinq couches distinctes et
découplées, communiquant via des interfaces bien définies (API REST,
WebSocket, cache Redis). Cette approche garantit la séparation des
responsabilités, facilite les tests indépendants de chaque couche et
permet une évolution incrémentale sans refactoring global.

|                    |                                                                   |                                              |
|--------------------|-------------------------------------------------------------------|----------------------------------------------|
| **Couche**         | **Composants**                                                    | **Rôle**                                     |
| **L1 — Ingestion** | Parser BOC (pdfplumber), Scraper fiches sociétés, Parser flux RSS | Collecte et publication des données brutes   |
| **L2 — Agents IA** | Couche 1 : batch du soir taskiq (Collecteur, Prédicteur, Risk Manager, Sentiment) ; couche 2 : Conseiller LangGraph + Claude Haiku 5.5, LangMem | Calculs vérifiés, prévision de risque, conseil |
| **L3 — Mémoire**   | Qdrant (vecteurs), MongoDB (documents), Redis (cache)             | Persistance, recherche sémantique, état      |
| **L4 — API**       | FastAPI, taskiq, WebSocket Gateway, Auth (JWT/OAuth2) + OpenFGA (AuthZ) | Exposition des services, tâches async, autorisations |
| **L5 — Frontend**  | Next.js 14, TradingView, Recharts, Chat UI                        | Interface utilisateur, visualisation         |

## **4.2 Flux de données (batch quotidien + temps réel léger)**

La couche d'ingestion fonctionne en batch quotidien piloté par un
ordonnanceur (planificateur taskiq) : téléchargement et parsing du
Bulletin Officiel de la Cote (source de référence), backfill historique
(dépôt public + Sika Finance), puis persistance en base (MongoDB /
PostgreSQL). Le cache Redis (clés + pub/sub) assure la diffusion temps
réel léger vers le dashboard et les agents. Le débit réel mesuré (\~1
événement/seconde, cf. spike données) ne justifie pas de message broker
: Apache Kafka est retiré du périmètre v1 (voir DECISIONS.md),
réintroductible si un besoin de replay ou de multi-consommateurs émerge
en phase de maturité (§3.2).

## **4.3 Architecture des agents en deux couches (révision v1.2)**

Le système sépare les calculs du langage. Le LLM ne calcule rien
lui-même : il lit des résultats déjà calculés, vérifiés et datés. Ce
choix remplace le Hierarchical Process de CrewAI prévu en v1.1. Il est
plus rapide (premier token en moins d'1 s, §3.1), moins cher et plus
simple à déboguer qu'une hiérarchie d'agents. La couche 2 est
orchestrée par LangGraph : un graphe d'états explicite (droits, outils,
contrôle des chiffres, réponse) plutôt qu'une délégation libre entre
agents. D'autres nœuds ou sous-graphes pourront s'y ajouter si un
besoin réel apparaît.

### **4.3.1 Couche 1 : batch du soir, sans LLM**

Chaîne de tâches lancée chaque soir après la publication du BOC par le
planificateur taskiq (broker Redis) :

1\. Collecteur : ingestion du BOC et des sources secondaires,
validation, score de fiabilité (F01-09), indicateurs techniques dans la
collection indicators.

2\. Prédicteur : prévision de volatilité et fourchettes (§2.2.2).

3\. Risk Manager : Safety Score et note des comptes dans risk\_scores.

4\. Sentiment : score par titre à partir des avis et de la presse
(§2.2.4).

5\. Fin de chaîne : événement Redis « données prêtes » pour le
dashboard et les alertes.

Chaque étape est un module Python testable qui lit et écrit MongoDB.
L'enchaînement est écrit dans une tâche parente qui appelle les étapes
dans l'ordre ; chaque tâche est idempotente (clé titre + date) pour
pouvoir être relancée.
Une étape en échec bloque la publication des résultats du jour et
déclenche une alerte interne.

### **4.3.2 Couche 2 : flux d'une requête utilisateur**

1\. L'utilisateur envoie une question via l'interface chat (ex : «
Quelles sont les 5 obligations les plus sûres en ce moment ? »).

2\. Le graphe LangGraph vérifie d'abord les droits et le quota de
l'utilisateur (OpenFGA, compteur Redis), puis le LLM (Claude Haiku 5.5)
choisit les outils à appeler : ici obligations() puis scores\_risque().

3\. Les outils renvoient des données datées et sourcées, avec leur
score de fiabilité.

4\. Le Conseiller consulte la mémoire LangMem de l'utilisateur,
effectue une recherche RAG dans Qdrant si nécessaire, et rédige la
réponse en citant uniquement les chiffres des outils. Un nœud de
contrôle vérifie, avant l'envoi, que chaque chiffre cité figure dans un
résultat d'outil.

5\. La réponse est envoyée au frontend en streaming (SSE) avec
l'avertissement légal ; la mémoire LangMem est mise à jour et l'état
de la conversation est sauvegardé par le checkpointer LangGraph
(MongoDB).

## **4.4 Modèle de données**

### **4.4.1 Collections MongoDB**

|                       |                                                                      |                          |
|-----------------------|----------------------------------------------------------------------|--------------------------|
| **Collection**        | **Description**                                                      | **Index clés**           |
| **market\_data**      | Séries OHLCV par titre et par jour (Time-series collection)          | ticker + date (compound) |
| **instruments**       | Fiche technique de chaque titre (actions, obligations, OPCVM)        | ticker (unique), sector  |
| **users**             | Profils utilisateurs, plan SaaS, préférences, profil de risque       | user\_id (unique), email |
| **portfolios**        | Portefeuilles simulés avec positions et historique des transactions  | user\_id + portfolio\_id |
| **predictions**       | Output des modèles prédictifs par titre et par horizon               | ticker + date + horizon  |
| **risk\_scores**      | Safety Score et métriques de risque par titre                        | ticker + date            |
| **sentiment\_scores** | Scores de sentiment par titre et par fenêtre temporelle              | ticker + date            |
| **agent\_logs**       | Journal des décisions et raisonnements des agents (observabilité)    | timestamp + agent\_id    |
| **alerts**            | Alertes configurées par utilisateur et historique des déclenchements | user\_id + alert\_id     |
| **knowledge\_docs**   | Documents indexés dans la base de connaissances (métadonnées)        | doc\_id + source         |
| **ohlcv\_daily**      | Historique OHLCV long (dépôt public), lignage vers le CSV archivé dans MinIO | ticker + date (unique) |
| **indices\_daily**    | Séries des indices de marché et sectoriels                           | code + date (unique)     |
| **indicators**        | Indicateurs techniques calculés par le batch du soir                 | ticker + date            |
| **fundamentals**      | Fondamentaux par titre et par exercice                               | ticker + exercice        |
| **dividends**         | Dividendes brut et net, dates de détachement et de paiement          | ticker + exercice        |
| **corporate\_events** | Avis officiels BRVM classés (catégorie, date, lien PDF)              | ticker + published\_at   |
| **data\_quality**     | Score de fiabilité par titre et journal des lignes écartées ou corrigées | ticker + date        |

# **5. BENCHMARK ET CHOIX TECHNOLOGIQUES**

## **5.1 Framework d'orchestration Multi-Agents**

Le choix du framework d'orchestration est la décision architecturale la
plus structurante du projet. Il conditionne la façon dont les agents
collaborent, partagent le contexte et gèrent les erreurs.

|                               |                  |                |                            |               |
|-------------------------------|------------------|----------------|----------------------------|---------------|
| **Critère**                   | **CrewAI**       | **LangGraph**  | **AutoGen (MS)**           | **Haystack**  |
| **Paradigme**                 | Role-based crews | Graphe d'états | Conversations multi-agents | Pipelines RAG |
| **Courbe d'apprentissage**    | Faible ✅         | Moyenne        | Moyenne                    | Faible        |
| **Flexibilité orchestration** | Haute ✅          | Très haute     | Haute                      | Faible        |
| **Support mémoire native**    | Partielle        | Via LangChain  | Partielle                  | Non           |
| **Production readiness**      | Haute ✅          | Haute          | Moyenne                    | Haute         |
| **Communauté (GitHub stars)** | 30k+ ✅           | 25k+           | 35k+                       | 15k+          |
| **Support Python async**      | Oui ✅            | Oui            | Oui                        | Oui           |
| **Intégration outils custom** | Excellente ✅     | Excellente     | Bonne                      | Moyenne       |
| **Coût (open-source)**        | Gratuit ✅        | Gratuit ✅      | Gratuit ✅                  | Gratuit ✅     |

*Révision v1.2 : choix retenu, LangGraph, pour la couche 2. Son graphe
d'états explicite convient à un Conseiller unique dont les étapes sont
connues (droits, appels d'outils, contrôle des chiffres, réponse). Il
apporte le streaming, la reprise des conversations par checkpointer
(MongoDB) et s'intègre nativement à LangMem. La couche 1 reste un batch
taskiq sans LLM (§4.3). Choix v1.1, remplacé : CrewAI, dont le
processus hiérarchique délègue librement entre agents.*

## **5.2 Mémoire long-terme des agents**

|                                  |                       |             |                     |                     |
|----------------------------------|-----------------------|-------------|---------------------|---------------------|
| **Critère**                      | **LangMem**           | **Mem0**    | **Zep**             | **Solution custom** |
| **Intégration LangChain/CrewAI** | Native ✅              | Bonne       | Bonne               | À développer        |
| **Types de mémoire**             | Episodic + Semantic ✅ | Episodic    | Episodic + Semantic | Dépend              |
| **Persistance**                  | Qdrant/PostgreSQL ✅   | PostgreSQL  | PostgreSQL          | Dépend              |
| **Latence recall**               | &lt; 100 ms ✅         | &lt; 150 ms | &lt; 100 ms         | Variable            |
| **Coût**                         | Open-source ✅         | Freemium    | Payant              | Temps dev.          |
| **Maturité (2026)**              | Stable ✅              | Stable      | Stable              | N/A                 |

*✅ Choix retenu : LangMem. Son intégration native avec LangChain
(socle de LangGraph) et son support des mémoires
épisodique et sémantique en font le choix le plus cohérent. La
persistance vers Qdrant permet de mutualiser l'infrastructure
vectorielle avec le RAG.*

*Point de vigilance (décembre 2026) : la dernière version publiée de
LangMem date d'octobre 2025 (0.0.30). Si le projet n'est plus maintenu,
le store de mémoire long terme natif de LangGraph prend le relais.*

## **5.3 Base de données vectorielle (RAG)**

|                                |               |              |              |              |              |
|--------------------------------|---------------|--------------|--------------|--------------|--------------|
| **Critère**                    | **Qdrant**    | **Pinecone** | **Weaviate** | **ChromaDB** | **pgvector** |
| **Déploiement self-hosted**    | Oui ✅         | Non (cloud)  | Oui          | Oui          | Oui          |
| **Performance ANN (10M vecs)** | Très haute ✅  | Haute        | Haute        | Moyenne      | Basse        |
| **Filtres payload complexes**  | Excellents ✅  | Bons         | Bons         | Limités      | Bons         |
| **Scalabilité horizontale**    | Oui ✅         | Oui          | Oui          | Non          | Limitée      |
| **Client Python**              | Officiel ✅    | Officiel     | Officiel     | Officiel     | sqlalchemy   |
| **Coût**                       | Open-source ✅ | Payant       | Open-source  | Open-source  | Open-source  |
| **Intégration LangChain**      | Native ✅      | Native       | Native       | Native       | Native       |

*✅ Choix retenu : Qdrant. Ses performances sur la recherche ANN
(Approximate Nearest Neighbor) avec filtres de payload complexes sont
supérieures aux alternatives open-source. La capacité de filtrer sur des
métadonnées (ex : 'find similar documents WHERE sector = BANQUE AND date
&gt; 2024') est critique pour le RAG financier contextualisé.*

## **5.4 Message Broker (non retenu en v1)**

|                               |                                 |              |                   |                      |
|-------------------------------|---------------------------------|--------------|-------------------|----------------------|
| **Critère**                   | **Apache Kafka**                | **RabbitMQ** | **Redis Streams** | **NATS**             |
| **Throughput (msgs/s)**       | 1M+ ✅                           | 50k          | 500k              | 10M+                 |
| **Rétention des messages**    | Configurable (jours/semaines) ✅ | Limitée      | Configurable      | Faible               |
| **Replay de messages**        | Oui ✅                           | Non          | Oui               | Non                  |
| **Écosystème connecteurs**    | Kafka Connect (400+) ✅          | Limité       | Partiel           | Partiel              |
| **Complexité opérationnelle** | Haute                           | Moyenne      | Faible ✅          | Faible ✅             |
| **Cas d'usage optimal**       | Event streaming ✅               | Task queue   | Cache + stream    | Microservices légers |

*Décision v1 : aucun message broker. Le débit réel mesuré (\~1
événement/s, spike données du 21/07/2026) ne le justifie pas — la source
de référence (BOC) est un fichier quotidien, pas un flux. La
communication passe par base de données + cron + Redis pub/sub. Kafka
reste le meilleur candidat si un besoin de replay ou de
multi-consommateurs émerge en phase de maturité ; sa réintroduction est
tracée dans DECISIONS.md.*

## **5.5 Framework Backend (API)**

|                                  |                |                     |                    |                       |
|----------------------------------|----------------|---------------------|--------------------|-----------------------|
| **Critère**                      | **FastAPI**    | **Django REST**     | **Flask**          | **Node.js (Express)** |
| **Performance async native**     | Oui (ASGI) ✅   | Non (WSGI)          | Non                | Oui                   |
| **Documentation auto (OpenAPI)** | Native ✅       | Via drf-spectacular | Via flask-restx    | Via swagger-jsdoc     |
| **Typage (Pydantic)**            | Native ✅       | Sérialiseurs        | Non                | Zod/TS                |
| **Écosystème IA/ML**             | Excellent ✅    | Bon                 | Bon                | Moyen                 |
| **WebSocket natif**              | Oui ✅          | Via channels        | Via flask-socketio | Oui                   |
| **Performances (req/s)**         | Très élevées ✅ | Moyennes            | Moyennes           | Élevées               |
| **Courbe apprentissage**         | Faible ✅       | Moyenne             | Très faible        | Faible                |

*✅ Choix retenu : FastAPI. Son support natif de l'async (ASGI/uvicorn)
est indispensable pour gérer simultanément les requêtes utilisateurs,
les WebSockets et les appels aux agents IA sans blocking. L'intégration
de Pydantic pour la validation des schémas réduit les bugs de type en
production.*

## **5.6 Modèles de prédiction financière**

|                            |                                              |                                          |                                    |
|----------------------------|----------------------------------------------|------------------------------------------|------------------------------------|
| **Modèle**                 | **Forces**                                   | **Faiblesses**                           | **Adéquation BRVM**                |
| **LSTM Bidirectionnel**    | Capture dépendances longues, non-linéaire    | Données nombreuses requises, boîte noire | Haute ✅ (séries longues)           |
| **Prophet (Meta)**         | Saisonnalité, jours fériés, robuste outliers | Assumé additif, pas de features externes | Haute ✅ (effets calendaires UEMOA) |
| **XGBoost + Features**     | Interprétable, robuste, peu de données       | Ne capture pas la temporalité pure       | Haute ✅ (features techniques)      |
| **ARIMA/SARIMA**           | Simple, interprétable                        | Hypothèse de stationnarité, limité       | Moyenne (baseline)                 |
| **Transformer (PatchTST)** | State-of-the-art sur benchmarks              | Très gourmand en données et compute      | Faible en v1 (compute limité)      |
| **GARCH(1,1) / volatilité réalisée** | Volatilité prévisible (regroupement des chocs), simple, interprétable | Ne prédit pas le sens du cours | Haute ✅ (Prédicteur v1.2) |

*Révision v1.2 : l'ensemble LSTM + Prophet + XGBoost pour la
prédiction de cours est abandonné en v1 (spike ML du 03/08/2026 : aucun
gain face à la marche aléatoire). Choix retenu : modèles de volatilité
(volatilité réalisée, GARCH(1,1)) et fourchettes par quantiles, évalués
sur leur calibration (§2.2.2). XGBoost reste disponible pour les
re-tests sur d'autres horizons.*

## **5.7 File de tâches et planification (révision v1.2)**

| **Critère**                 | **taskiq**                                   | **Celery**                 |
|-----------------------------|----------------------------------------------|----------------------------|
| **Async natif (asyncio)**   | Oui ✅                                        | Partiel                    |
| **Intégration FastAPI**     | taskiq-fastapi, dépendances partagées ✅      | Manuelle                   |
| **Brokers**                 | Redis, RabbitMQ, NATS, Kafka ✅               | Redis, RabbitMQ, SQS       |
| **Planification**           | Planificateur intégré (sources Redis) ✅      | Celery beat                |
| **Typage**                  | Complet ✅                                    | Partiel                    |
| **Maturité**                | Version 0.x (0.13, septembre 2026)           | Très mature ✅              |
| **Supervision**             | Middleware Prometheus                        | Flower ✅                   |

*✅ Choix retenu : taskiq, avec le broker Redis (taskiq-redis) déjà
présent dans la stack. Il garde tout le backend en asynchrone, de
FastAPI aux tâches. Risque : bibliothèque encore en 0.x ; versions
épinglées, tâches idempotentes et enchaînement des étapes écrit dans
notre code plutôt que dans des extensions peu maintenues.*

## **5.8 Autorisations, multi-tenant et abonnements : OpenFGA (révision v1.2)**

*✅ Choix retenu : OpenFGA, moteur d'autorisation par relations (ReBAC,
inspiré de Google Zanzibar, projet de la CNCF), auto-hébergé avec une
base PostgreSQL, appelé par le SDK Python openfga-sdk.*

Types du modèle d'autorisation :

-   user : un compte. Un particulier reçoit une organisation
    personnelle, pour un seul modèle B2C et B2B.

-   organization : owner, admin, member ; relation parent vers une
    organisation mère, pour la hiérarchie multi-tenant (ex. une SGI
    partenaire et ses clients, un groupe et ses filiales). Les droits
    d'admin descendent vers les organisations filles.

-   team : membres et organisation de rattachement.

-   plan : subscriber (une organisation), avec une condition
    d'expiration de l'abonnement (current\_time < expires\_at).

-   feature : plans associés ; l'accès d'un utilisateur découle de
    l'abonnement de son organisation à l'un de ces plans.

-   portfolio, alert, watchlist, conversation, api\_key : owner, editor,
    viewer et organisation de rattachement.

Ce qu'OpenFGA ne fait pas : l'authentification (JWT et OAuth2
inchangés), le comptage des quotas (compteurs Redis) et le paiement
(prestataire externe, §2.5).

## **5.9 Modèle de langage du Conseiller (révision v1.2)**

*✅ Choix retenu en v1 : Claude Haiku 5.5 (claude-haiku-5-5), par l'API
Anthropic. Contexte d'1 million de tokens, appel d'outils, streaming,
mise en cache du prompt. Tarif public en décembre 2026 : 0,10 $ par
million de tokens en entrée et 0,50 $ en sortie, pour les prompts
jusqu'à 100 000 tokens (0,50 $ et 2,50 $ au-delà).*

-   Coût estimé : 0,1 à 0,3 centime de dollar par message, soit moins de
    2 FCFA (hypothèse : 8 000 tokens en entrée, 1 000 à 4 000 en
    sortie, raisonnement compris). Prompt système et définitions
    d'outils mis en cache ; plafond de consommation par plan.

-   Réglages : raisonnement adaptatif avec un effort bas ou moyen selon
    le type de question.

-   Portabilité : le modèle se choisit par configuration dans LangGraph.
    Prompts et outils restent au format standard ; les fonctions
    propres à Anthropic (mise en cache) passent par un adaptateur.

-   Cible de migration : un modèle open source auto-hébergé sur GPU,
    servi par vLLM (API compatible OpenAI). Il sert aussi l'offre
    Enterprise « LLM privé ».

-   Critère de migration : le banc d'évaluation du Conseiller (questions
    de référence BRVM, exactitude des chiffres cités, respect des
    garde-fous et du refus de conseil, bons appels d'outils, latence).
    On migre seulement si le modèle open source atteint le même niveau
    et si le coût GPU est inférieur à la facture API.

-   Données : les questions des utilisateurs partent vers l'API
    Anthropic. Aucune donnée personnelle inutile dans les prompts
    (identifiant pseudonymisé), mention dans la politique de
    confidentialité, conditions de traitement des données d'Anthropic
    vérifiées avant la bêta.

# **6. SÉCURITÉ, CONFORMITÉ ET GESTION DES RISQUES**

## **6.1 Modèle de sécurité**

La plateforme BRVM·AI traite des données financières sensibles (profils
d'investissement, portefeuilles, historiques de conseil). La sécurité
est donc un axe non négociable, traitée comme une contrainte
transversale et non comme une fonctionnalité additionnelle.

### **6.1.1 Authentification et gestion des sessions**

-   JWT (JSON Web Token) : Access token valide 15 minutes, Refresh token
    valide 7 jours avec rotation automatique.

-   OAuth2 : Connexion via Google et GitHub en plus de l'email/mot de
    passe.

-   MFA (Multi-Factor Authentication) : TOTP (Google Authenticator)
    obligatoire pour les comptes Enterprise.

-   Détection d'anomalies de connexion : alerte sur connexion depuis un
    nouveau pays ou un User-Agent inhabituel.

### **6.1.2 Sécurité des données**

-   Chiffrement en transit : TLS 1.3 sur toutes les communications. HSTS
    avec max-age 1 an.

-   Chiffrement au repos : AES-256-GCM pour les champs sensibles (mots
    de passe bcrypt, tokens, données financières personnelles).

-   Isolation des données multi-tenant : filtre tenant\_id obligatoire
    sur chaque requête MongoDB (Row-Level Security pour les tables
    PostgreSQL), en complément d'OpenFGA. Un tenant ne peut
    physiquement pas accéder aux données d'un autre.

### **6.1.3 Autorisations (AuthZ) avec OpenFGA**

-   Chaque route de l'API vérifie l'autorisation par un appel Check à
    OpenFGA (dépendance FastAPI) ; les listes (portefeuilles, alertes,
    conversations) passent par ListObjects.

-   Le Conseiller appelle ses outils avec l'identité de l'utilisateur :
    chaque outil revérifie les droits, si bien qu'une injection de
    prompt ne peut pas élargir l'accès.

-   Droits d'abonnement : accès aux fonctionnalités dérivé du plan de
    l'organisation, avec expiration par condition (§2.5, §5.8).

-   Modèle d'autorisation versionné dans le dépôt et testé en CI
    (fga model test) ; chaque écriture de relation est inscrite dans les
    audit logs.

## **6.2 Risques techniques et mitigations**

|                                             |                 |            |                                                               |
|---------------------------------------------|-----------------|------------|---------------------------------------------------------------|
| **Risque**                                  | **Probabilité** | **Impact** | **Mitigation**                                                |
| **Indisponibilité du site BRVM (scraping)** | Haute           | Critique   | Cache Redis 24h + données de secours (Ecofin API)             |
| **Dérive des modèles ML (concept drift)**   | Haute           | Élevé      | Suivi de la calibration des fourchettes + réentraînement auto hebdomadaire |
| **Hallucination du LLM (conseiller)**       | Moyenne         | Élevé      | Chiffres issus uniquement des outils + RAG + disclaimer légal + garde-fous de prompt |
| **Surcharge lors de l'ouverture BRVM**      | Moyenne         | Élevé      | Auto-scaling Kubernetes HPA + backpressure Redis              |
| **Fuite de données utilisateurs**           | Faible          | Critique   | Chiffrement + audit logs + tests de pénétration annuels       |
| **Obsolescence d'une dépendance critique**  | Moyenne         | Moyen      | Dépendances versionnées + Dependabot + architecture découplée |
| **Conformité réglementaire AMF-UMOA**       | Faible          | Critique   | Clause de non-conseil juridique + consultation avocat fintech |
| **Disparition ou erreur d'une source tierce** | Haute | Élevé | Archivage MinIO de chaque fichier, BOC comme source maître, contrôles de cohérence automatiques à l'ingestion (ex. colonnes inversées détectées le 18/12/2026) |
| **Licence de rediffusion des données de marché** | Moyenne | Critique | Accords BRVM et SikaFinance avant l'offre payante, mention des sources, aucune reprise du code ou des textes de tiers |
| **Dépendance au fournisseur du LLM (prix, disponibilité, conditions)** | Moyenne | Élevé | Modèle choisi par configuration dans LangGraph, banc d'évaluation, plan de migration vers un modèle open source auto-hébergé, plafonds de coût par plan |
| **Erreur dans le modèle d'autorisation OpenFGA** | Faible | Critique | Tests du modèle en CI, revue de chaque changement, filtre tenant\_id en base en défense en profondeur |
| **taskiq encore en version 0.x** | Moyenne | Moyen | Versions épinglées, tâches idempotentes, enchaînement dans notre code ; repli possible sur un autre gestionnaire de tâches |

# **7. CONVENTIONS DE DÉVELOPPEMENT ET STRUCTURE DU PROJET**

## **7.1 Structure du monorepo**

Le projet est organisé en monorepo géré par un outil de workspace (pnpm
workspaces pour le frontend, Poetry pour le backend). Cette organisation
facilite le partage de types et de schémas entre les services.

|                         |                                             |                                  |
|-------------------------|---------------------------------------------|----------------------------------|
| **Répertoire**          | **Contenu**                                 | **Technologie**                  |
| **apps/api/**           | Backend FastAPI principal                   | Python 3.11 + FastAPI            |
| **apps/agents/**        | Batch d'agents (couche 1) et Conseiller LangGraph (couche 2) | Python + taskiq + LangGraph + LangMem |
| **apps/ml/**            | Modèles de volatilité, notebooks, pipelines ML | Python + statsmodels/arch + scikit-learn |
| **apps/scraper/**       | Scrapers BRVM et parseurs flux              | Python + Playwright + pdfplumber |
| **apps/web/**           | Frontend Next.js                            | TypeScript + Next.js 14          |
| **apps/notifications/** | Service d'alertes multi-canal               | Python + taskiq + Twilio         |
| **infra/**              | Infrastructure as Code                      | Terraform + Kubernetes + Helm    |
| **infra/docker/**       | Dockerfiles et docker-compose               | Docker                           |
| **shared/schemas/**     | Schémas Pydantic / Zod partagés             | Python + TypeScript              |
| **tests/**              | Tests d'intégration end-to-end              | Pytest + Playwright (E2E)        |
| **.github/workflows/**  | Pipelines CI/CD                             | GitHub Actions                   |
| **docs/**               | Documentation technique (MkDocs)            | Markdown + MkDocs Material       |

## **7.2 Conventions de code**

### **7.2.1 Python (Backend & Agents)**

-   Style : PEP 8 strict, enforced par Ruff (remplace flake8 + isort +
    black).

-   Typage : annotations de type obligatoires sur toutes les fonctions
    publiques. mypy en mode strict.

-   Docstrings : format NumPy pour les fonctions publiques. Google style
    pour les classes.

-   Nommage : snake\_case pour variables/fonctions, PascalCase pour
    classes, SCREAMING\_SNAKE\_CASE pour constantes.

-   Tests : Pytest. Naming convention
    test\_&lt;module&gt;\_&lt;scenario&gt;.py. Fixtures dans
    conftest.py.

### **7.2.2 TypeScript (Frontend)**

-   ESLint : configuration Next.js officielle + règles Airbnb.

-   Prettier : configuration partagée avec single quotes, trailing
    commas ES5, printWidth 100.

-   Composants : Functional components uniquement. Props typées avec
    interface (pas de type alias pour les props).

-   State management : Zustand pour l'état global. React Query (TanStack
    Query) pour le cache serveur.

-   Nommage fichiers : PascalCase pour les composants
    (MarketDashboard.tsx), kebab-case pour les utilitaires
    (format-currency.ts).

## **7.3 Git Flow et conventions de commits**

|                             |                               |                                  |
|-----------------------------|-------------------------------|----------------------------------|
| **Branche**                 | **Usage**                     | **Protection**                   |
| **main**                    | Production — releases taggées | PR requise + 2 reviews + CI vert |
| **develop**                 | Intégration continue          | PR requise + 1 review + CI vert  |
| **feature/&lt;nom&gt;**     | Nouvelles fonctionnalités     | Aucune (dev local)               |
| **fix/&lt;nom&gt;**         | Corrections de bugs           | Aucune (dev local)               |
| **hotfix/&lt;nom&gt;**      | Correctifs urgents production | PR directe vers main + develop   |
| **release/&lt;version&gt;** | Préparation d'une release     | PR requise + review QA           |

Format des commits (Conventional Commits) : type(scope): description
courte

-   feat(agents): add FinBERT sentiment scoring pipeline

-   fix(api): resolve race condition in WebSocket handler

-   perf(ml): optimize LSTM inference with ONNX export

-   docs(api): add OpenAPI examples for /predictions endpoint

Ne signer aucun commit.

# **8. STRATÉGIE DE TESTS ET DÉPLOIEMENT**

## **8.1 Pyramide de tests**

|                            |                                                  |                                             |                 |
|----------------------------|--------------------------------------------------|---------------------------------------------|-----------------|
| **Niveau**                 | **Outils**                                       | **Couverture cible**                        | **Responsable** |
| **Tests unitaires**        | Pytest (Python), Jest (TS)                       | &gt; 80 % lignes critiques                  | Développeur     |
| **Tests d'intégration**    | Pytest + testcontainers (MongoDB, Qdrant, Redis) | &gt; 60 %                                   | Développeur     |
| **Tests des agents IA**    | Pytest + mocks LLM + banc d'évaluation du Conseiller (golden datasets BRVM), rejoué à chaque changement de modèle ou de prompt | &gt; 70 % scénarios | Développeur IA  |
| **Tests d'autorisation**   | fga model test (OpenFGA) + tests d'API par rôle et par plan | 100 % des relations du modèle | Lead dev        |
| **Tests de performance**   | Locust (charge), k6 (stress)                     | SLA définis §3.1                            | DevOps          |
| **Tests de sécurité**      | Bandit, Safety, OWASP ZAP                        | 0 vulnérabilité critique                    | Lead dev        |
| **Tests E2E**              | Playwright                                       | Parcours critiques (login, chat, dashboard) | QA              |
| **Tests de régression ML** | MLflow + calibration des fourchettes et erreur de volatilité | Couverture conforme au niveau annoncé ; volatilité meilleure que l'historique simple | Data Scientist  |

## **8.2 Pipeline CI/CD**

Chaque push sur une branche feature déclenche un pipeline GitHub Actions
composé de 5 étapes séquentielles. Un échec à n'importe quelle étape
bloque le merge.

-   Étape 1 — Lint & Format : Ruff (Python), ESLint + Prettier
    (TypeScript). Durée estimée : 2 min.

-   Étape 2 — Security Scan : Bandit (analyse statique Python), Safety
    (CVE dépendances), npm audit. Durée : 3 min.

-   Étape 3 — Tests unitaires : Pytest + Jest en parallèle. Rapport de
    couverture uploadé sur Codecov. Durée : 5 min.

-   Étape 4 — Tests d'intégration : Lancement des services via
    testcontainers. Durée : 10 min.

-   Étape 5 — Build Docker : Construction et push des images sur GitHub
    Container Registry (GHCR). Durée : 8 min.

-   Étape 6 (main seulement) — Déploiement : kubectl apply via Helm
    charts sur cluster Kubernetes staging, puis production après
    approbation manuelle.

## **8.3 Infrastructure de déploiement**

|                   |                                       |                           |                             |
|-------------------|---------------------------------------|---------------------------|-----------------------------|
| **Environnement** | **Infrastructure**                    | **Usage**                 | **Données**                 |
| **Development**   | Docker Compose local                  | Développement et debug    | Données synthétiques        |
| **Staging**       | Kubernetes (2 nodes, 8 vCPU)          | Tests QA et validation    | Données réelles anonymisées |
| **Production**    | Kubernetes (auto-scaling, 4–16 nodes) | Service live utilisateurs | Données réelles             |

Fournisseur cloud cible : OVH Public Cloud (zone GRA — Roubaix) pour la
conformité RGPD, avec bascule possible sur AWS af-south-1 (Cape Town) si
la latence vers l'Afrique de l'Ouest le justifie. Un CDN Cloudflare est
déployé devant le frontend Next.js.

## **8.4 Supervision et observabilité**

|                   |                                     |                                            |
|-------------------|-------------------------------------|--------------------------------------------|
| **Outil**         | **Rôle**                            | **Métriques clés**                         |
| **Prometheus**    | Collecte de métriques               | Latence API, débit ingestion, RAM/CPU pods |
| **Grafana**       | Dashboards de supervision           | SLA, alertes, tendances                    |
| **Sentry**        | Suivi des erreurs applicatives      | Error rate, stack traces, sessions         |
| **MLflow**        | Tracking des expériences ML         | Calibration des fourchettes, erreur de volatilité par titre |
| **OpenTelemetry** | Traces distribuées                  | Span par étape du batch et par appel d'outil, latence RAG |
| **UptimeRobot**   | Monitoring de disponibilité externe | Uptime %, temps de réponse                 |
| **Prometheus (taskiq)** | Monitoring des tâches async         | Durée et échecs par tâche, longueur de file |
| **Coût LLM**      | Suivi de la consommation de tokens  | Tokens et coût par plan, par organisation et par jour |

# **9. FEUILLE DE ROUTE DE DÉVELOPPEMENT**

## **9.1 Vue d'ensemble des phases**

|                             |            |                                                   |                                             |
|-----------------------------|------------|---------------------------------------------------|---------------------------------------------|
| **Phase**                   | **Durée**  | **Objectif principal**                            | **Livrable clé**                            |
| **Phase 0 — Setup**         | 2 semaines | Infrastructure, environnements, monorepo          | Docker Compose fonctionnel, CI/CD actif     |
| **Phase 1 — Data Pipeline** | 6 semaines | Ingestion BRVM complète et fiable                 | Ingestion + MongoDB + Scraper opérationnels |
| **Phase 2 — Agents Core**   | 8 semaines | Batch du soir : Collecteur, Prédicteur volatilité, Risk Manager, Sentiment | Batch planifié, Safety Score v1, fourchettes de volatilité calibrées |
| **Phase 3 — Conseiller IA** | 6 semaines | Conseiller LangGraph + Claude Haiku 5.5 + RAG (avis BRVM) + LangMem + modèle OpenFGA minimal | Chat fonctionnel avec mémoire utilisateur et banc d'évaluation |
| **Phase 4 — Frontend v1**   | 6 semaines | Dashboard temps réel + alertes                    | Dashboard Next.js déployé en staging        |
| **Phase 5 — SaaS & Beta**   | 4 semaines | Auth multi-tenant, AuthZ OpenFGA complète, plans et abonnements, onboarding | Lancement bêta fermée (100 utilisateurs)    |
| **Phase 6 — Production**    | 2 semaines | Déploiement production, monitoring, documentation | Go-live public                              |

## **9.2 Détail Phase 1 — Data Pipeline (Semaines 3–8)**

|             |                                                               |                                              |
|-------------|---------------------------------------------------------------|----------------------------------------------|
| **Semaine** | **Tâche**                                                     | **Livrable**                                 |
| **S3–S4**   | Scraper Playwright BRVM : cours actions, obligations, indices | Scraper testé sur 30 jours d'historique      |
| **S4–S5**   | Ingestion BOC : base + cron + Redis pub/sub                   | Pipeline d'ingestion local opérationnel      |
| **S5–S6**   | MongoDB schema + insertion Time-series + indexation           | Base de données avec 2 ans d'historique BRVM |
| **S6–S7**   | Redis cache + patterns Pub/Sub pour le temps réel             | Cours mis à jour &lt; 5 min en Redis         |
| **S7–S8**   | Parseur flux RSS actualités + feed de nouvelles économiques   | Pipeline news fonctionnel                    |
| **S8**      | Tests d'intégration pipeline complet + documentation          | Phase 1 validée par tests automatisés        |

## **9.3 Détail Phase 2 — Agents Core (Semaines 9–16)**

|             |                                                             |                                            |
|-------------|-------------------------------------------------------------|--------------------------------------------|
| **Semaine** | **Tâche**                                                   | **Livrable**                               |
| **S9–S10**  | Planification du batch (taskiq) + Collecteur : validation, score de fiabilité, indicateurs | Batch du soir planifié, collection indicators |
| **S10–S12** | Modèles de volatilité (volatilité réalisée, GARCH) + fourchettes par quantiles | Fourchettes calibrées sur le jeu de test |
| **S12–S13** | Agent Prédicteur + intégration MLflow + réentraînement auto | Agent Prédicteur déployé                   |
| **S13–S14** | Risk Manager : Safety Score v1 (liquidité composite, renormalisation, exclusion des suspendus) + note des comptes | Scores pour les 48 titres |
| **S14–S15** | Agent Sentiment + FinBERT fine-tuning sur corpus UEMOA      | Scores de sentiment J-30 calculés          |
| **S15–S16** | Tests de bout en bout du batch + logging + alerte d'échec   | Phase 2 validée                            |

## **9.4 Estimation des ressources**

|                                  |                                              |                         |
|----------------------------------|----------------------------------------------|-------------------------|
| **Rôle**                         | **Profil**                                   | **Charge (mois-homme)** |
| **Tech Lead / Architecte IA**    | Senior — Python, LangGraph, MLOps            | 6 mois                  |
| **Data Scientist / ML Engineer** | Senior — PyTorch, Prophet, NLP               | 5 mois                  |
| **Backend Developer**            | Confirmé — FastAPI, taskiq, Redis, MongoDB, OpenFGA | 4 mois             |
| **Frontend Developer**           | Confirmé — Next.js 14, TypeScript, WebSocket | 4 mois                  |
| **DevOps / Cloud Engineer**      | Confirmé — Kubernetes, Terraform, CI/CD      | 3 mois                  |
| **Product Owner / QA**           | Confirmé — tests, spécifications, recette    | 3 mois                  |

# **10. CONCLUSION ET PROCHAINES ÉTAPES**

Ce cahier des charges définit l'ensemble du périmètre fonctionnel,
technique et organisationnel du projet BRVM·AI. Il constitue le document
de référence qui guidera l'ensemble des parties prenantes — équipe de
développement, investisseurs, partenaires techniques — du kickoff
jusqu'à la mise en production.

La plateforme BRVM·AI répond à un besoin réel et croissant sur le marché
financier ouest-africain : démocratiser l'accès à une analyse financière
de qualité institutionnelle grâce à l'intelligence artificielle.
L'architecture en deux couches retenue (batch taskiq déterministe +
conseiller LangGraph sur Claude Haiku 5.5, LangMem, Qdrant, autorisations
OpenFGA) offre un
équilibre optimal entre puissance analytique, personnalisation et
maintenabilité.

## **Prochaines étapes recommandées**

-   Validation du cahier des charges par toutes les parties prenantes et
    signature du document.

-   Mise en place du monorepo GitHub et des environnements de
    développement (Phase 0).

-   Recrutement ou mobilisation des profils identifiés §9.4.

-   Réunion de kickoff technique pour aligner l'équipe sur les
    conventions §7 et l'architecture §4.

-   Premier sprint (2 semaines) : infrastructure Docker Compose +
    CI/CD + scraper BRVM v0.

|                                                                                                                                                                                                                                                                                                                                                                                                                     |
|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| *⚠️ Avertissement légal : BRVM·AI est un outil d'aide à la décision. Les informations et prédictions fournies par la plateforme ne constituent pas des conseils en investissement au sens de la réglementation AMF-UMOA. L'utilisateur reste seul responsable de ses décisions d'investissement. La plateforme recommande à tout utilisateur de consulter un conseiller financier agréé avant tout investissement.* |

*Document rédigé par : DrEPL*

*Version 1.2.0 | Décembre 2026 | Confidentiel*
