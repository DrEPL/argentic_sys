**BRVM·AI**

**Plateforme Multi-Agents d'Analyse et de Conseil Financier**

Bourse Régionale des Valeurs Mobilières (BRVM) — UEMOA

**CAHIER DES CHARGES TECHNIQUE ET FONCTIONNEL**

|                        |                                                              |
|------------------------|--------------------------------------------------------------|
| **Champ**              | **Détail**                                                   |
| **Nature du document** | Cahier des Charges — Spécification Complète                  |
| **Version**            | 1.1.0 — Juillet 2026                                         |
| **Statut**             | Draft — révisé post-spike données (v1.1)                     |
| **Classification**     | Confidentiel — Usage Interne                                 |
| **Technologie cible**  | Python · FastAPI · CrewAI · LangMem · Qdrant · Next.js       |
| **Architecture**       | SaaS Multi-tenant · Microservices · Batch + temps réel léger |
| **Marché cible**       | BRVM — 8 pays UEMOA · 47 sociétés cotées                     |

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
fournir des prédictions fiables sur les instruments cotés à la BRVM, et
offrir un conseiller financier IA personnalisé, disponible 24h/24, en
français et en langues locales.

## **1.2 Objectifs du projet**

### **1.2.1 Objectif principal**

Concevoir, développer et commercialiser une plateforme SaaS
intelligente, nommée BRVM·AI, qui exploite un système multi-agents basé
sur CrewAI pour analyser en temps réel les données de la BRVM, prédire
les tendances des instruments financiers cotés, évaluer automatiquement
le risque de chaque titre, et fournir des recommandations
d'investissement personnalisées via un conseiller financier
conversationnel propulsé par un Large Language Model (LLM).

### **1.2.2 Objectifs spécifiques**

-   Collecter, normaliser et stocker en temps réel toutes les données du
    marché BRVM (cours OHLCV, volumes, capitalisations, dividendes,
    informations corporate).

-   Entraîner des modèles de prédiction de séries temporelles
    financières (LSTM, Prophet, XGBoost) sur l'historique complet des
    titres BRVM.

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
    obligations), indices BRVM-30 et BRVM-Composite, volumes d'échange,
    annonces corporate.

-   Modèles prédictifs sur tous les titres de la cote BRVM (47 actions
    cotées au compartiment Actions, marché Obligations).

-   Scoring de risque automatisé par titre et par portefeuille simulé.

-   Analyse de sentiment sur les dépêches économiques (Agence Ecofin,
    Reuters Afrique, journaux officiels UEMOA).

-   Conseiller IA conversationnel en français (extension wolof/anglais
    en v2).

-   Dashboard web (Next.js) responsive, accessible sur desktop et
    mobile.

-   Système d'alertes multi-canal (email, SMS, push notifications).

-   API REST + WebSocket pour intégration tierce.

-   Authentification multi-tenant avec plans d'abonnement (Starter, Pro,
    Enterprise).

### **1.3.2 Périmètre exclu (Out-of-Scope) — Version 1.0**

-   Exécution directe d'ordres de bourse (pas de connexion aux
    SGI/courtiers en v1).

-   Support des marchés hors BRVM (LSE, NYSE, Euronext…).

-   Application mobile native iOS/Android (prévue en v2, responsive web
    suffisant en v1).

-   Trading algorithmique automatisé (les décisions d'investissement
    restent à la charge de l'utilisateur).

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
| **F01-02** | Historique OHLCV : clôtures fiables depuis 1998, OHLC complet depuis \~2014 (backfill dépôt public + Sika Finance)                                         | MUST         | Moyenne        |
| **F01-03** | Ingestion des annonces corporate (dividendes, AGE, résultats)                                                                                              | MUST         | Moyenne        |
| **F01-04** | Normalisation et validation des données (détection d'anomalies)                                                                                            | MUST         | Haute          |
| **F01-05** | Données obligations : coupon, échéance, fréquence (BOC) ; duration calculée en interne ; notation Bloomfield/WARA (28 corporate) + rating pays (souverain) | MUST         | Haute          |
| **F01-06** | Flux RSS d'actualités économiques UEMOA (Ecofin, AFP, Reuters)                                                                                             | SHOULD       | Faible         |
| **F01-07** | Détection et correction des splits/ajustements de capital                                                                                                  | SHOULD       | Haute          |
| **F01-08** | Export des données brutes en CSV/JSON via API                                                                                                              | COULD        | Faible         |

**Sources de données (révision v1.1) — trois sources vérifiées le
21/07/2026 :**

• Bulletin Officiel de la Cote (PDF quotidien BRVM) : source de
référence, cohérence vérifiée 1033/1033. La page HTML n'est utilisée
qu'en intra-séance, avec recalcul systématique des champs dérivés.

• Dépôt public brvm-data-public : backfill historique (clôtures depuis
1998), concordance 147/147 vs BOC.

• Sika Finance (API) : complément OHLC (haut/bas) et secours. Flottant
par société via les fiches émetteurs officielles BRVM.

Sources tierces non officielles : la licence de rediffusion commerciale
reste à traiter avant commercialisation.

## **2.2 Module Multi-Agents IA (F02)**

Le cœur du système est constitué de cinq agents spécialisés orchestrés
par CrewAI. Chaque agent dispose d'un rôle, d'un ensemble d'outils,
d'une mémoire propre et d'une logique de collaboration avec les autres
agents.

### **2.2.1 Agent Collecteur (F02-A1)**

Rôle : Centraliser, nettoyer et structurer les flux de données brutes
issus de la couche ingestion. Il transforme les données en
représentations normalisées (DataFrames, séries temporelles)
consommables par les autres agents.

-   Normalise les cours en FCFA et en USD (taux de change BCEAO).

-   Calcule les indicateurs techniques de base : RSI, MACD, Bollinger
    Bands, moyennes mobiles EMA 20/50/200.

-   Détecte les valeurs aberrantes et applique une imputation
    automatique.

-   Publie les données normalisées vers Redis et la base, consommées par
    les autres agents.

### **2.2.2 Agent Prédicteur (F02-A2)**

Rôle : Générer des prédictions de cours à court (J+1), moyen (J+7) et
long terme (J+30) pour chaque titre coté. Utilise un ensemble de modèles
complémentaires pour réduire le biais de chaque approche individuelle.

-   Modèle LSTM bidirectionnel pour la capture des dépendances
    temporelles longues.

-   Prophet (Meta) pour la décomposition saisonnière et les effets
    calendaires (fermetures BRVM, jours fériés UEMOA).

-   XGBoost avec features engineered (indicateurs techniques, volumes,
    sentiment score).

-   Ensemble model : moyenne pondérée des prédictions par performance
    historique (RMSE rolling).

-   Intervalle de confiance à 80% et 95% pour chaque prédiction.

-   Réentraînement hebdomadaire automatique des modèles.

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
| **Liquidité (Volume moyen)** | Volume échangé / Capitalisation flottante × 100                                    | 15 %            |
| **Beta sectoriel**           | Sensibilité au BRVM-30 sur 1 an glissant (indice depuis 2023 ; fallback Composite) | 10 %            |
| **Score de sentiment**       | Impact moyen des news des 30 derniers jours (FinBERT)                              | 5 %             |

### **2.2.4 Agent Sentiment (F02-A4)**

Rôle : Analyser l'impact des actualités économiques et financières sur
les titres BRVM en utilisant le traitement naturel du langage (NLP) et
un modèle FinBERT fine-tuné sur des corpus financiers francophones.

-   Collecte et indexation des articles de presse économique (Agence
    Ecofin, Jeune Afrique Économie, Le Monde Afrique, journaux officiels
    UMOA).

-   Classification sentiment par article : positif / neutre / négatif
    avec score de confiance.

-   Association des articles aux sociétés cotées via entité nommée (NER)
    et dictionnaire BRVM.

-   Calcul d'un Sentiment Score agrégé par titre sur fenêtres 1j, 7j,
    30j.

-   Génération d'alertes sur pics de sentiment négatif (seuil
    configurable).

### **2.2.5 Agent Conseiller IA (F02-A5)**

Rôle : Fournir un conseil financier personnalisé, pédagogique et
contextuel via une interface conversationnelle. C'est l'agent de
front-office du système, visible de l'utilisateur final. Il agrège les
outputs des quatre autres agents pour produire des recommandations
cohérentes et expliquées.

-   Interface chat avec streaming de réponses (SSE).

-   RAG sur base de connaissances BRVM : règlements AMF-UMOA,
    prospectus, rapports annuels, fiches techniques des 47 sociétés
    cotées.

-   Mémoire long-terme par utilisateur via LangMem : mémorisation du
    profil de risque, des préférences, des titres en portefeuille et de
    l'historique des échanges.

-   Personnalisation selon le profil (Conservateur / Équilibré /
    Dynamique / Spéculatif).

-   Capacité à expliquer ses recommandations de manière pédagogique
    (mode débutant / expert).

-   Refus explicite de conseil d'investissement direct conforme à la
    réglementation AMF-UMOA.

## **2.3 Module Dashboard & Visualisation (F03)**

|            |                             |                                                                              |
|------------|-----------------------------|------------------------------------------------------------------------------|
| **ID**     | **Fonctionnalité**          | **Description**                                                              |
| **F03-01** | Cours temps réel            | Affichage live des cours avec délai &lt; 5 min, variation jour, volume       |
| **F03-02** | Graphiques OHLCV            | Graphiques candlestick interactifs avec indicateurs techniques superposables |
| **F03-03** | Classement Safety Score     | Classement des titres du plus sûr au plus risqué avec score et indicateurs   |
| **F03-04** | Prédictions visuelles       | Courbes de prédiction J+1/J+7/J+30 avec intervalles de confiance             |
| **F03-05** | Portefeuille simulé         | Simulation de portefeuille avec P&L, allocation sectorielle, performance     |
| **F03-06** | Heatmap sectorielle         | Vue matricielle de la performance par secteur et par titre                   |
| **F03-07** | Flux d'actualités           | Feed temps réel d'actualités économiques avec score de sentiment associé     |
| **F03-08** | Tableau de bord obligations | Courbe des taux, YTM, duration, notation AMF par émetteur                    |

## **2.4 Module Alertes (F04)**

|            |                                           |                    |
|------------|-------------------------------------------|--------------------|
| **ID**     | **Fonctionnalité**                        | **Canal**          |
| **F04-01** | Alerte franchissement de seuil de cours   | Email + Push + SMS |
| **F04-02** | Alerte signal IA (achat/vente suggéré)    | Email + Push       |
| **F04-03** | Alerte dégradation score de risque        | Email + Push       |
| **F04-04** | Alerte pic de sentiment négatif           | Push               |
| **F04-05** | Digest hebdomadaire des performances      | Email              |
| **F04-06** | Alerte annonce corporate (dividende, AGE) | Email + Push       |

**⚠️ À arbitrer avec le juriste (révision v1.1) : l'alerte F04-02 «
signal achat/vente suggéré » peut constituer un conseil en
investissement au sens AMF-UMOA, en tension avec le refus explicite de
conseil direct (§2.2.5). Décision en attente — envisager une
reformulation en « signal informatif » ou un retrait en v1.**

## **2.5 Module SaaS & Abonnements (F05)**

|                         |                       |                            |                            |
|-------------------------|-----------------------|----------------------------|----------------------------|
| **Fonctionnalité**      | **Starter (Gratuit)** | **Pro (19 000 FCFA/mois)** | **Enterprise (Sur devis)** |
| **Cours temps réel**    | Délai 15 min          | Délai &lt; 5 min           | Temps réel                 |
| **Prédictions IA**      | 3 titres/jour         | Illimité                   | Illimité + API             |
| **Chat Conseiller IA**  | 20 messages/mois      | Illimité                   | LLM privé                  |
| **Alertes**             | 2 alertes             | Illimité                   | Illimité + Webhook         |
| **Portefeuille simulé** | 1 portefeuille        | 5 portefeuilles            | Illimité                   |
| **Export données**      | Non                   | CSV/JSON                   | API REST complète          |
| **Support**             | Communauté            | Email 48h                  | Dédié SLA 4h               |

# **3. BESOINS NON FONCTIONNELS**

## **3.1 Performance**

|                                                   |                                   |                        |
|---------------------------------------------------|-----------------------------------|------------------------|
| **Indicateur**                                    | **Cible**                         | **Méthode de mesure**  |
| **Latence API REST (P95)**                        | &lt; 200 ms                       | Prometheus + Grafana   |
| **Latence WebSocket (cours live)**                | &lt; 500 ms end-to-end            | Tests de charge Locust |
| **Temps de réponse Agent Conseiller (streaming)** | Premier token &lt; 1 s            | Mesure SSE côté client |
| **Prédiction batch (47 titres)**                  | &lt; 30 s (exécution journalière) | Celery task monitoring |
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

-   Isolation multi-tenant : Row-Level Security (RLS) en base de
    données. Chaque tenant ne peut accéder qu'à ses propres données.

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
| **L2 — Agents IA** | CrewAI Orchestrator, 5 Agents spécialisés, LangMem                | Intelligence, prédiction, conseil            |
| **L3 — Mémoire**   | Qdrant (vecteurs), MongoDB (documents), Redis (cache)             | Persistance, recherche sémantique, état      |
| **L4 — API**       | FastAPI, Celery, WebSocket Gateway, Auth Service                  | Exposition des services, orchestration async |
| **L5 — Frontend**  | Next.js 14, TradingView, Recharts, Chat UI                        | Interface utilisateur, visualisation         |

## **4.2 Flux de données (batch quotidien + temps réel léger)**

La couche d'ingestion fonctionne en batch quotidien piloté par un
ordonnanceur (cron / Celery beat) : téléchargement et parsing du
Bulletin Officiel de la Cote (source de référence), backfill historique
(dépôt public + Sika Finance), puis persistance en base (MongoDB /
PostgreSQL). Le cache Redis (clés + pub/sub) assure la diffusion temps
réel léger vers le dashboard et les agents. Le débit réel mesuré (\~1
événement/seconde, cf. spike données) ne justifie pas de message broker
: Apache Kafka est retiré du périmètre v1 (voir DECISIONS.md),
réintroductible si un besoin de replay ou de multi-consommateurs émerge
en phase de maturité (§3.2).

## **4.3 Architecture Multi-Agents (CrewAI)**

Le système multi-agents est conçu selon le pattern Hierarchical Process
de CrewAI, dans lequel un agent Manager (l'Orchestrateur) délègue les
tâches aux agents spécialisés en fonction du contexte de la requête
utilisateur et de l'état du marché. Les agents partagent une mémoire
commune via Qdrant et disposent chacun d'une mémoire individuelle
épisodique.

### **4.3.1 Flux de traitement d'une requête utilisateur**

1\. L'utilisateur envoie une question via l'interface chat (ex : «
Quelles sont les 5 obligations les plus sûres en ce moment ? »).

2\. L'Orchestrateur CrewAI analyse l'intention et décompose la tâche en
sous-tâches : collecte des scores de risque actuels (Agent Risk Manager)
+ récupération des cours obligations (Agent Collecteur) + génération de
la réponse (Agent Conseiller).

3\. Chaque agent exécute sa sous-tâche avec ses outils dédiés, publie
son résultat dans le contexte partagé CrewAI.

4\. L'Agent Conseiller synthétise les résultats, consulte la mémoire
LangMem de l'utilisateur pour personnaliser la réponse, effectue une
recherche RAG dans Qdrant si nécessaire, et génère la réponse en
streaming.

5\. La réponse est envoyée au frontend via SSE, et la mémoire LangMem
est mise à jour avec le nouveau tour de conversation.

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

*✅ Choix retenu : CrewAI. Sa logique role-based (chaque agent a un rôle,
un objectif et des outils définis) s'aligne parfaitement avec
l'architecture de nos 5 agents spécialisés. Sa simplicité relative (vs
LangGraph) accélère le développement initial sans sacrifier la
puissance, et son processus hiérarchique natif répond exactement au
besoin d'un orchestrateur délégant aux sous-agents.*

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
(utilisé en sous-couche par CrewAI) et son support des mémoires
épisodique et sémantique en font le choix le plus cohérent. La
persistance vers Qdrant permet de mutualiser l'infrastructure
vectorielle avec le RAG.*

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

*✅ Choix retenu : Ensemble LSTM + Prophet + XGBoost. Chaque modèle
capture une dimension différente : LSTM pour la mémoire temporelle
longue, Prophet pour la saisonnalité (fermetures BRVM, annonces de
résultats trimestriels), XGBoost pour l'intégration des features
techniques. La combinaison par moyenne pondérée (poids déterminés par
RMSE rolling sur 30 jours) réduit la variance de chaque modèle
individuel.*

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

-   Isolation des données multi-tenant : Row-Level Security PostgreSQL /
    filtres MongoDB par tenant\_id. Un tenant ne peut physiquement pas
    accéder aux données d'un autre.

## **6.2 Risques techniques et mitigations**

|                                             |                 |            |                                                               |
|---------------------------------------------|-----------------|------------|---------------------------------------------------------------|
| **Risque**                                  | **Probabilité** | **Impact** | **Mitigation**                                                |
| **Indisponibilité du site BRVM (scraping)** | Haute           | Critique   | Cache Redis 24h + données de secours (Ecofin API)             |
| **Dérive des modèles ML (concept drift)**   | Haute           | Élevé      | Monitoring RMSE rolling + réentraînement auto hebdomadaire    |
| **Hallucination du LLM (conseiller)**       | Moyenne         | Élevé      | RAG obligatoire + disclaimer légal + garde-fous de prompt     |
| **Surcharge lors de l'ouverture BRVM**      | Moyenne         | Élevé      | Auto-scaling Kubernetes HPA + backpressure Redis              |
| **Fuite de données utilisateurs**           | Faible          | Critique   | Chiffrement + audit logs + tests de pénétration annuels       |
| **Obsolescence d'une dépendance critique**  | Moyenne         | Moyen      | Dépendances versionnées + Dependabot + architecture découplée |
| **Conformité réglementaire AMF-UMOA**       | Faible          | Critique   | Clause de non-conseil juridique + consultation avocat fintech |

# **7. CONVENTIONS DE DÉVELOPPEMENT ET STRUCTURE DU PROJET**

## **7.1 Structure du monorepo**

Le projet est organisé en monorepo géré par un outil de workspace (pnpm
workspaces pour le frontend, Poetry pour le backend). Cette organisation
facilite le partage de types et de schémas entre les services.

|                         |                                             |                                  |
|-------------------------|---------------------------------------------|----------------------------------|
| **Répertoire**          | **Contenu**                                 | **Technologie**                  |
| **apps/api/**           | Backend FastAPI principal                   | Python 3.11 + FastAPI            |
| **apps/agents/**        | Agents CrewAI et logique IA                 | Python + CrewAI + LangMem        |
| **apps/ml/**            | Modèles prédictifs, notebooks, pipelines ML | Python + PyTorch + Prophet       |
| **apps/scraper/**       | Scrapers BRVM et parseurs flux              | Python + Playwright + pdfplumber |
| **apps/web/**           | Frontend Next.js                            | TypeScript + Next.js 14          |
| **apps/notifications/** | Service d'alertes multi-canal               | Python + Celery + Twilio         |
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

# **8. STRATÉGIE DE TESTS ET DÉPLOIEMENT**

## **8.1 Pyramide de tests**

|                            |                                                  |                                             |                 |
|----------------------------|--------------------------------------------------|---------------------------------------------|-----------------|
| **Niveau**                 | **Outils**                                       | **Couverture cible**                        | **Responsable** |
| **Tests unitaires**        | Pytest (Python), Jest (TS)                       | &gt; 80 % lignes critiques                  | Développeur     |
| **Tests d'intégration**    | Pytest + testcontainers (MongoDB, Qdrant, Redis) | &gt; 60 %                                   | Développeur     |
| **Tests des agents IA**    | Pytest + mocks LLM + golden datasets BRVM        | &gt; 70 % scénarios                         | Développeur IA  |
| **Tests de performance**   | Locust (charge), k6 (stress)                     | SLA définis §3.1                            | DevOps          |
| **Tests de sécurité**      | Bandit, Safety, OWASP ZAP                        | 0 vulnérabilité critique                    | Lead dev        |
| **Tests E2E**              | Playwright                                       | Parcours critiques (login, chat, dashboard) | QA              |
| **Tests de régression ML** | MLflow + métriques RMSE/MAE sur test set         | RMSE &lt; baseline − 5%                     | Data Scientist  |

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
| **MLflow**        | Tracking des expériences ML         | RMSE, MAE, accuracy prédicteur par titre   |
| **OpenTelemetry** | Traces distribuées                  | Span par agent CrewAI, latence RAG         |
| **UptimeRobot**   | Monitoring de disponibilité externe | Uptime %, temps de réponse                 |
| **Celery Flower** | Monitoring des tâches async         | Queue length, task failure rate            |

# **9. FEUILLE DE ROUTE DE DÉVELOPPEMENT**

## **9.1 Vue d'ensemble des phases**

|                             |            |                                                   |                                             |
|-----------------------------|------------|---------------------------------------------------|---------------------------------------------|
| **Phase**                   | **Durée**  | **Objectif principal**                            | **Livrable clé**                            |
| **Phase 0 — Setup**         | 2 semaines | Infrastructure, environnements, monorepo          | Docker Compose fonctionnel, CI/CD actif     |
| **Phase 1 — Data Pipeline** | 6 semaines | Ingestion BRVM complète et fiable                 | Ingestion + MongoDB + Scraper opérationnels |
| **Phase 2 — Agents Core**   | 8 semaines | Agents Collecteur, Prédicteur, Risk Manager       | Prédictions J+1 sur 47 titres, Safety Score |
| **Phase 3 — Conseiller IA** | 6 semaines | Agent Conseiller + RAG + LangMem                  | Chat fonctionnel avec mémoire utilisateur   |
| **Phase 4 — Frontend v1**   | 6 semaines | Dashboard temps réel + alertes                    | Dashboard Next.js déployé en staging        |
| **Phase 5 — SaaS & Beta**   | 4 semaines | Auth multi-tenant, plans, onboarding              | Lancement bêta fermée (100 utilisateurs)    |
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
| **S9–S10**  | CrewAI setup + Agent Collecteur + outils de normalisation   | Agent Collecteur opérationnel              |
| **S10–S12** | Pipeline ML : LSTM + Prophet + XGBoost + ensemble model     | Prédictions J+1 RMSE &lt; 5 % sur test set |
| **S12–S13** | Agent Prédicteur + intégration MLflow + réentraînement auto | Agent Prédicteur déployé                   |
| **S13–S14** | Agent Risk Manager + calcul Safety Score 5 métriques        | Safety Score pour les 47 titres            |
| **S14–S15** | Agent Sentiment + FinBERT fine-tuning sur corpus UEMOA      | Scores de sentiment J-30 calculés          |
| **S15–S16** | Tests agents + orchestration CrewAI complète + logging      | Phase 2 validée                            |

## **9.4 Estimation des ressources**

|                                  |                                              |                         |
|----------------------------------|----------------------------------------------|-------------------------|
| **Rôle**                         | **Profil**                                   | **Charge (mois-homme)** |
| **Tech Lead / Architecte IA**    | Senior — Python, CrewAI, MLOps               | 6 mois                  |
| **Data Scientist / ML Engineer** | Senior — PyTorch, Prophet, NLP               | 5 mois                  |
| **Backend Developer**            | Confirmé — FastAPI, Redis, MongoDB           | 4 mois                  |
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
L'architecture multi-agents retenue (CrewAI + LangMem + Qdrant) offre un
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

*Document rédigé par : BRVM·AI Project Team*

*Version 1.1.0 — Juillet 2026 — Confidentiel*
