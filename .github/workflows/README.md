# Intégration continue (GitHub Actions)

[`ci.yml`](ci.yml) tourne à chaque push, sur toutes les branches (CDC §8.2) :

| Contrôle | Outils |
|---|---|
| `lint` | ruff (style, annotations, formatage), ty (types), lancés avec `uvx` |
| `securite` | Bandit (code), pip-audit (failles connues des dépendances) |
| `tests` | pytest sur les trois apps, avec MongoDB et un stockage S3 factice (moto) |

Les trois contrôles sont indépendants : une faille publiée dans une dépendance ne masque pas le
résultat des tests. pip-audit remplace Safety, qui demande un compte.

En local, depuis la racine et dans le venv activé (ty y cherche les dépendances) :

```bash
uvx ruff check apps
uvx ruff format --check apps
uvx ty check
```

À venir : couverture, construction et publication des images Docker, déploiement.
