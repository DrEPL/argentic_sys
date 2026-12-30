# apps/ml : pipelines ML

La prévision de volatilité (CDC v1.2 §2.2.2) est une étape du batch, en numpy : voir `../agents/brvm_agents/volatilite.py`. Ce dossier servira aux modèles qui demandent un entraînement à part. Pas de prédiction de cours en v1. MLflow pour le tracking.

**Stack** : Python · statsmodels/arch · scikit-learn
**Statut** : squelette. Constats du spike : `../../docs/spikes/RAPPORT_SPIKE_ML.md`.
