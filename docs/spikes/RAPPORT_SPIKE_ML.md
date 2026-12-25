# Spike prédictions ML — Rapport

**Date :** 3 août 2026
**Question :** peut-on prédire les cours BRVM mieux qu'un modèle naïf, et la cible du CDC
(« RMSE < 5 % sur J+1 », Phase 2) veut-elle dire quelque chose ?
**Verdict :** **Non au pas journalier.** La cible du CDC est trompeuse, et aucun signal
directionnel exploitable n'émerge avec des features techniques standard.

---

## 1. Méthode

- **Données** : historique complet des 47 titres (dépôt `Fredysessie/brvm-data-public`, validé
  147/147 contre le BOC). **47/47 titres chargés, 156 533 points**, 1998→2026.
- **Cible** : rendement log de **demain** (pas le prix — prédire le prix est trivial).
- **Découpe** : chronologique 80 % / 20 % (aucune fuite temporelle).
- **Séances sans mouvement exclues** du test directionnel (rendement nul fréquent sur illiquides ;
  `signe(0)` fausserait la mesure).
- **Baselines** : marche aléatoire (prix de demain = aujourd'hui) et classe majoritaire (toujours le sens dominant).
- **Modèle** : gradient boosting (XGBoost dans le notebook ; **HistGradientBoosting** pour ce
  rapport-préview local). 11 features : rendements retardés, moyennes/écarts glissants, RSI, MACD, z-score de volume.

> Ce rapport est un **préview via le fallback sklearn** (xgboost/prophet/statsmodels non installés
> en local). Le notebook `brvm_prediction_spike.ipynb` exécute la version complète (XGBoost +
> Prophet + ARIMA) sur Colab/Kaggle. Les deux constats ci-dessous ne devraient pas bouger — même
> famille de modèle — mais la confirmation Prophet/ARIMA reste à faire côté Colab.

## 2. Constat n°1 — la cible « RMSE < 5 % » est trompeuse

La **marche aléatoire** — un modèle qui **ne prédit rien** — atteint déjà la cible :

| RMSE % (marche aléatoire, J+1) | Valeur |
|---|---|
| Médiane | **2,56 %** |
| Titres < 5 % (cible CDC) | **44 / 47** |
| Titres < 10 % | 47 / 47 |

Atteindre « RMSE < 5 % » ne prouve donc **aucune** capacité de prédiction. La métrique doit changer.

## 3. Constat n°2 — pas de signal directionnel exploitable

| Métrique (moyenne 46 titres) | Valeur | Lecture |
|---|---|---|
| Précision directionnelle | **52,5 %** | à peine mieux que pile ou face |
| Base « classe majoritaire » | 52,8 % | le modèle ne la bat pas |
| **Edge (modèle − base)** | **−0,3 %** | ≈ zéro |
| **Skill vs marche aléatoire** | **−0,022** | négatif = ne bat pas la marche aléatoire |
| Titres battant la base | 20 / 46 | ≈ moitié = bruit |

Le modèle ne capte rien au-delà du taux de base. Résultat **attendu** pour un marché frontière peu
liquide au pas journalier (efficience faible + microstructure).

## 4. Ce que ça prouve — et ce que ça ne prouve pas

- **Prouve** : au pas **journalier**, avec des **features techniques** et un gradient boosting, il
  n'y a pas d'edge. Et la métrique du CDC est vide de sens.
- **Ne prouve pas** que toute prédiction est impossible : un **autre horizon** (hebdo/mensuel), des
  **features exogènes** (sentiment, fondamentaux, dividendes) ou un périmètre **titres liquides
  uniquement** pourraient différer. À re-tester si on veut sauver la feature.

## 5. Recommandations (à arbitrer par le PO — non décidées)

1. **Changer la métrique de succès du CDC** (§9.3) : « précision directionnelle » + « skill vs
   marche aléatoire » sur titres liquides, à la place du « RMSE < 5 % ». *(Décision produit.)*
2. **Ne pas mettre la prédiction de cours en avant** dans le produit ni le marketing (plan Pro).
   Le **cœur de valeur** devient le **Safety Score + Conseiller IA** — qui reposent sur des données
   déjà solides et ne dépendent pas d'une capacité prédictive. *(Décision produit + commerciale.)*
3. **Si on garde la prédiction** : la restreindre aux titres liquides (≈ 11/47), tester un horizon
   plus long et ajouter des features exogènes, puis re-évaluer avant tout engagement. *(Décision technique.)*

## 6. Livrables

> Notebook retiré du dépôt le 25/12/2026 ; dernière version : commit `2acad60`.

| Fichier | Contenu |
|---|---|
| `brvm_prediction_spike.ipynb` | Notebook autonome Colab/Kaggle : télécharge 1998-2026, baseline, XGBoost/Prophet/ARIMA, direction, liquidité, verdict |
| `RAPPORT_SPIKE_ML.md` | Ce rapport (préview sklearn) |

*Spike réalisé sur données réelles. Préview local ; version complète à exécuter sur Colab/Kaggle.*
