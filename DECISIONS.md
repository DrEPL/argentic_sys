# DECISIONS — Argentic_Sys

Journal des décisions techniques et produit structurantes du projet BRVM·AI.
Une décision par bloc, la plus récente en haut.

---

## 2026-12-31 : Comptes et connexion par email et mot de passe

**Décision** (ligne 4.2, CDC §6.1.1) : l'API gère des comptes (`auth.py`). Les routes `/auth/...`
servent à s'inscrire, se connecter, prolonger sa session et se déconnecter. La connexion donne deux
jetons : un jeton d'accès (JWT) de 15 minutes et un jeton de renouvellement de 7 jours.

**Demandé par le CDC** : ces deux durées, la rotation automatique du second jeton et des mots de passe
en bcrypt (§3.3, §6.1). La mémoire et les quotas du Conseiller exigent un utilisateur identifié.

**Choix faits là où le CDC ne dit rien** :
- **Jeton de renouvellement dans un cookie** que le code de la page ne peut pas lire : un script
  malveillant glissé dans la page ne peut pas le copier.
- **Jeton volé** : le jeton de renouvellement change à chaque usage. Si un ancien revient, quelqu'un en
  a une copie : la session est fermée, pour le voleur comme pour l'utilisateur, qui se reconnecte.
- **Rien d'utilisable dans la base** : elle ne garde que des empreintes des mots de passe et des jetons.
- **Mot de passe** : 12 caractères au moins, sans imposer majuscule ni chiffre, ce que le NIST
  déconseille. Le NIST en demande 15 sans second facteur ; 12 est un compromis pour une saisie sur
  téléphone. 72 octets au plus, car bcrypt ne lit pas plus loin.
- **Essais limités** : 10 échecs en 15 minutes sur un compte bloquent les suivants, même avec le bon
  mot de passe. La réponse et le calcul sont les mêmes que le compte existe ou non.
- **Erreurs de saisie** : FastAPI renvoie d'office la valeur refusée, donc le mot de passe. L'API ne la
  renvoie plus, sur toutes ses routes.
- **Clé de signature** : `JWT_SECRET`, dans `.env`, de 32 octets au moins. Sans elle, les données de
  marché répondent mais la connexion échoue, et le journal de l'API dit pourquoi.
- **Données de marché ouvertes** : elles se lisent sans compte jusqu'aux droits d'accès (ligne 4.3).

**Alternatives écartées** : Argon2id, premier choix de l'OWASP, car le CDC demande bcrypt, qui reste
accepté ; le jeton de renouvellement dans le stockage du navigateur, lisible par tout script de la
page ; Redis pour compter les échecs, car MongoDB suffit et efface seul les anciens.

**Vérifications** : 13 tests, et le parcours complet dans un navigateur sur une base temporaire. Une
collection Postman de 59 requêtes teste toute l'API, comptes compris ; elle passe sur une copie des
données réelles.

**Limites** :
- Pas encore faits : connexion Google et GitHub, double authentification, alerte de connexion
  inhabituelle, chiffrement AES des empreintes (§6.1), vérification de l'email et mot de passe oublié.
- Rien ne prouve donc qu'un email appartient à celui qui s'inscrit.
- Un jeton d'accès déjà donné reste valable jusqu'à 15 minutes après la déconnexion.
- Qui connaît un email peut bloquer sa connexion en ratant 10 essais. La limite par adresse IP, que le
  CDC confie à Nginx et Redis (§3.3), est à poser avant d'ouvrir l'API sur internet.
- Deux onglets qui renouvellent la session au même instant la ferment. La page de chat (ligne 4.4)
  devra les faire passer l'un après l'autre.
- Une connexion a pris de 1 à 4 secondes sur ce PC, saturé pendant les essais : bcrypt est lent exprès.

**Décideurs** : Nick (31/12/2026) pour le périmètre, choix proposés à sa relecture.

---

## 2026-12-31 : API complétée pour le Conseiller et le dashboard

**Décision** (ligne 4.1, CDC §2.2.5) : l'API donne maintenant les indicateurs, les prévisions, les
fondamentaux, les dividendes et les avis, par cinq nouvelles routes. `/bonds` donne la note de risque
et classe les obligations de la plus sûre à la moins sûre. L'API reste en lecture seule ; les comptes et
les droits d'accès viennent aux lignes 4.2 et 4.3.

**Demandé par le CDC** : des données datées et sourcées pour le Conseiller, qui ne calcule rien
lui-même (§4.3), et un calendrier des dividendes avec leur rendement (F03-09).

**Choix faits là où le CDC ne dit rien** :
- **Une route par sujet**, plutôt qu'une fiche unique : le Conseiller ne lit que ce que la question
  demande.
- **Dates** : `/stocks` et `/bonds` ne disaient pas de quelle séance venaient leurs notes. Elles le
  disent (`date_score`, `date`).
- **Rendement d'un dividende** : le net divisé par le dernier cours d'avant le détachement, tous deux
  par action de l'époque. Le cours en base, ajusté des fractionnements, est donc ramené à l'époque.
  Sans cours dans les 30 jours d'avant, le rendement reste vide.
- **`net_ajuste`** : le net par action d'aujourd'hui. Sonatel a payé 1 740 F par action pour 2025,
  avant son fractionnement par 10. Face au cours actuel, il faut lire 174 F.
- **Justesse des fourchettes** : chaque prévision est accompagnée de la part des cours vraiment finis
  dans leur fourchette sur un an, pour ne pas annoncer 90 % quand la dernière année donne 80 %.
- **Période des avis** : elle retient aussi les avis qui prennent effet dans la période. Une assemblée
  d'août annoncée en juillet sort dans les deux mois.
- **Pendant le batch** : les cours des obligations arrivent avant leurs notes. `/bonds` reste sur la
  dernière séance notée tant que la suivante ne l'est pas.
- **Titre inconnu** : erreur 404, pour ne pas laisser croire à une société sans dividende.
- **Index par date** : l'API le crée à sa première connexion sur les cinq collections lues par séance.
  Sans lui, chaque lecture parcourt tout l'historique, qui grossit chaque jour.

**Alternatives écartées** : ne donner que les notes d'agences des obligations, car le Conseiller doit
citer les plus sûres (§4.3.2) ; reprendre les ratios du dépôt public, déjà écartés le 28/12/2026.

**Vérifications** sur la base réelle, au 30/12/2026 : les 48 titres et les 217 obligations répondent.
46 titres ont des prévisions (SEMC et SICC sont suspendus) et 202 obligations une note. 310 dividendes
sur 328 ont un rendement, de 6,6 % en médiane.

**Limites** :
- 17 dividendes n'ont pas de net en FCFA connu, et un autre (SLBC, exercice 2023) n'a pas de cours assez
  récent : pas de rendement.
- Un dividende exceptionnel versé avec l'ordinaire gonfle le rendement (FTSC, exercice 2024 : 30,9 %).
- 235 avis n'ont pas de date de publication et viennent en dernier.
- La cible de 200 ms (§3.1) est tenue sur ce PC, avec un seul utilisateur : 95 % des lectures répondent
  en moins de 120 ms, depuis que les indices se lisent en une seule requête. Reste à la vérifier avec
  plusieurs utilisateurs à la fois.

**Décideurs** : Nick (31/12/2026) pour le périmètre, choix proposés à sa relecture.

---

## 2026-12-31 : Note de risque des obligations, tirée des notes d'agences

**Décision** (CDC §4.3.2) : `obligations.py` note chaque obligation de 0 à 100 à chaque séance. La note
mesure une seule chose, le risque que l'émetteur ne rembourse pas. Elle est rangée dans une nouvelle
collection, `bond_scores` (code, séance), avec son détail.

**Demandé par le CDC** : le Conseiller doit pouvoir citer les obligations les plus sûres. Le CDC ne
donne aucun barème : toute la méthode est un choix, validé par Nick avant le code.

**Méthode** : la note des agences donne un niveau, l'échéancier donne la vie moyenne, et l'étude de S&P
sur les États (dette en monnaie locale, 1993 à 2024) donne la part de défauts pour ce niveau et cette
durée. Ce risque est converti en note sur une échelle logarithmique, de 0,1 % (100 points) à 40 % (0).

**Choix faits** :
- **Agences internationales d'abord**. Pour les États, S&P, Moody's et Fitch comptent seules, avec leur
  note en monnaie locale quand elle existe. Avec plusieurs notes, celle du milieu, et la moins bonne
  des deux du milieu si leur nombre est pair : c'est la règle du règlement européen 2017/653.
- **Sénégal** : ses emprunts sont en bas du classement, car Moody's (Caa2) et S&P (CCC) jugent aussi sa
  dette en FCFA très risquée. Bloomfield lui donne BBB+, l'État a annoncé que cette dette est exclue de
  la restructuration, et aucun impayé en FCFA n'a été trouvé.
- **Notes régionales** : aucune table officielle ne les relie aux notes internationales. AAA vaut BB, AA
  vaut BB-, A vaut B+, BBB vaut B, BB vaut B-. La CRRH-UEMOA (AAA et Ba2) et le Bénin (AA- et BB-) sont
  notés sur les deux échelles et donnent le repère. La Côte d'Ivoire et le Sénégal n'y collent pas.
- **Plafond** : une société ou un fonds noté dans la région ne dépasse pas son État de plus de deux
  crans. Moody's applique cette règle aux sociétés.
- **Garantie** : une garantie totale donne la note du garant. Un cas connu, SWAS.O1 (FAGACE).
- **Liquidité et taux d'intérêt restent hors de la note**. La base ne suit les obligations que depuis 13
  séances, et 132 sur 217 n'y ont jamais été échangées. Donner 20 % de la note à la sensibilité aux taux
  ne changeait presque pas le classement (corrélation des rangs de 0,99).
- **FCTC** : 11 des 24 obligations de fonds ont leur propre note chez GCR. Elles sont ajoutées à
  `notations.csv`, avec Baobab, Nourmony Holding, le FAGACE et la nouvelle fiche de la CRRH-UEMOA.
- **Ordre du batch** : la note est calculée avant le Safety Score. Une note d'agence rangée en fin de
  passage compte donc à partir de la séance suivante.

**Vérifications** : cinq autres barèmes donnent presque le même classement (corrélations de 0,97 à
0,99). Il va dans le même sens que les taux des 154 obligations au pair, sans plus (0,56).

**Effet au 29/12/2026** (essai sur une copie de la base) : 202 obligations notées sur 217. Les autres
sont 13 obligations de fonds sans note d'agence et 2 qui arrivent à échéance. En haut, les emprunts de la
Côte d'Ivoire remboursés en 2027 (TPCI.O41 : 100, TPCI.O44 : 95,3). Notes médianes : Côte d'Ivoire 63,3,
Bénin 40,4, Burkina Faso 28,4, Togo 22,8, Sénégal 8,6, Mali 8,1, Niger 1,6.

**Limites** :
- Les défauts observés sont ceux d'États du monde entier. Le pourcentage est un ordre de grandeur ;
  c'est le classement qui compte.
- Le marché demande plus aux sociétés et aux fonds qu'au Sénégal, à l'inverse de la note.
- Les notes d'agences sont tenues à la main, et le bulletin n'indique pas les garanties. Une note ou une
  garantie oubliée fausse le classement.
- Les notes de FNSBC.O3 et du FCTC Sonatel et la garantie de SWAS.O1 viennent de la presse.
- La fin de validité d'une fiche Bloomfield n'écarte pas la note, seul l'âge de deux ans compte. ORGT.O2
  et PTRC.O1 sont notées avec des fiches finies le 31/07/2026 ; `etat` signale ces deux émetteurs.
- Un recalcul de séances anciennes utilise les notes publiées à leur date, mais les garanties connues
  aujourd'hui. Le fichier ne garde pas toutes les notes passées : au 16/07/2026, 122 obligations sur 207
  sont notées, et cette séance ne se compare pas à celles de décembre.

**Décideurs** : Nick (31/12/2026) pour la méthode, détails proposés à sa relecture.

---

## 2026-12-31 : Fourchettes de prix, bornes réglées chaque semaine sur cinq ans

**Décision** (F02-A2, CDC §2.2.2) : chaque prévision de volatilité donne trois scénarios de prix à 5, 20
et 60 séances, rangés sur la même ligne de `predictions` : `prix_5`, `prix_50` et `prix_95`. Les bornes
sont réglées une fois par semaine sur les prévisions rejouées des cinq dernières années, tous titres
confondus. Elles sont gardées dans une nouvelle collection, `calibrations`, avec leur justesse sur la
dernière année.

**Demandé par le CDC** : des fourchettes à 5, 50 et 95 % tirées de la volatilité prévue, un taux de
couverture proche du niveau annoncé, un réentraînement hebdomadaire et un suivi de la calibration.

**Justesse** : part des cours finis dans leur fourchette (90 % attendus), sur environ 30 000 prévisions
par horizon rejouées de 2012 à 2026, chacune avec les seuls cours connus à sa date :

| Horizon | Dedans | Sous la borne basse | Sur la borne haute | Pire année | Meilleure année |
|---|---|---|---|---|---|
| 5 séances | 90,1 % | 4,7 % | 5,2 % | 85 % (2026) | 93 % (2023) |
| 20 séances | 90,2 % | 4,6 % | 5,2 % | 82 % (2026) | 95 % (2022) |
| 60 séances | 89,7 % | 4,7 % | 5,6 % | 81 % (2026) | 97 % (2022) |

**Choix faits là où le CDC ne dit rien** :
- **Scénario médian** : le cours du jour. Le CDC écarte toute prévision du sens, et depuis 2012 le cours
  finit sous celui du jour dans 47 à 51 % des cas selon l'horizon (les cours inchangés comptent pour
  moitié).
- **Bornes mesurées, pas théoriques** : la loi normale donne 90,5 %, 89,4 % et 87,7 %. Elle est trop
  étroite à 60 séances, surtout vers le haut.
- **Cinq ans de recul** : de un à dix ans essayés. Moins de cinq ans donne des fourchettes trop étroites
  à 60 séances, dix ans des fourchettes trop larges.
- **Mêmes bornes pour tous les titres** : un réglage par titre, essayé aussi, rapproche les titres des
  90 % (écart moyen de 3,7 points au lieu de 4,8 à 60 séances) mais ne réduit l'erreur des bornes que de
  2 %. La version simple est gardée, ce réglage pourra être ajouté.
- **MLflow**, cité par le CDC pour ce suivi, n'est pas ajouté : `calibrations` suffit à deux bornes par
  horizon.

**Limites** :
- La justesse est bonne en moyenne, moins par année et par titre. En 2026, les cours ont davantage bougé
  que prévu, dans les deux sens : 87 %, 83 % et 80 % dedans sur la dernière année. À 60 séances, la part
  va de 73 % (BICB) à 98 % (SGBC) selon le titre.
- Un titre en repli sur sa volatilité historique a des fourchettes trop étroites : 82 % à 60 séances.
- Un détachement de dividende prévu pendant l'horizon n'est pas déduit du cours.
- Le tableau vient des données publiques. Sur la base complète, `--evaluer` donne 90,0 %, 90,1 % et
  89,6 %. Il rejoue maintenant une prévision par semaine au lieu d'une toutes les 20 séances. L'erreur de
  la volatilité change de moins de 0,1 point.
- La première séance de la semaine prend 20 à 40 secondes de plus, le temps de régler les bornes. Les
  autres restent sous la seconde (cible du CDC : 30 secondes par jour).

**Décideurs** : Nick (31/12/2026) pour le périmètre, choix de méthode proposés à sa relecture.

---

## 2026-12-31 : Prévision de volatilité, moyenne du GARCH et de l'historique

**Décision** (F02-A2, CDC §2.2.2) : `volatilite.py` prévoit chaque soir la volatilité de chaque titre à
5, 20 et 60 séances. La prévision est la moyenne, en variance, de la volatilité historique sur un an et
d'un GARCH(1,1) propre au titre. Elle est rangée dans `predictions` (titre, séance, horizon), prévue par
le CDC §4.4.1.

**Demandé par le CDC** : un GARCH(1,1) par titre, un repli sur la volatilité historique pour les titres
peu liquides, et un gain mesuré face à la volatilité historique simple.

**Pourquoi une moyenne** : seul, le GARCH fait mieux que l'historique à 5 séances, mais pas à 60. La
moyenne des deux fait mieux aux trois horizons. Erreur moyenne en points de volatilité, sur 7 500
prévisions par horizon rejouées de 2012 à 2026, chacune avec les seuls cours connus à sa date :

| Horizon | Historique seule | GARCH seul | Moyenne | Titres mieux prévus |
|---|---|---|---|---|
| 5 séances | 21,1 | 20,1 | 20,4 | 40 sur 47 |
| 20 séances | 13,7 | 13,5 | 13,3 | 36 sur 47 |
| 60 séances | 10,0 | 10,0 | 9,7 | 36 sur 47 |

**Choix faits là où le CDC ne dit rien** :
- **Repli** : moins de 250 cotations sur les quatre ans du modèle. Entre 250 et 500, la moyenne fait
  encore mieux que l'historique. Au 29/12/2026, seul BBGC, coté depuis septembre, est en repli.
- **Séance sans cotation** : comptée comme une séance sans mouvement, puisque l'horizon est en séances de
  marché.
- **Ajustement du modèle** : la variance moyenne est celle des quatre ans, et les deux autres paramètres
  sont cherchés parmi 121 couples. Le calcul tient en numpy, en une seconde pour toute la cote (cible du
  CDC : 30 secondes). La bibliothèque `arch`, citée par le CDC, n'est pas ajoutée : sur 38 dates
  depuis 2018, elle ne fait pas mieux, elle prévoit parfois une volatilité presque nulle (ETIT, SEMC),
  et elle amène scipy et statsmodels.
- **Réentraînement** : le modèle est ajusté à chaque séance, ce qui couvre le réentraînement
  hebdomadaire du CDC.
- **Emplacement** : dans `apps/agents`, avec les autres étapes du batch, et non dans `apps/ml`.

**Limites** :
- Le gain est réel mais modeste, environ 3 % d'erreur en moins. Une bonne part de l'erreur vient de la
  volatilité constatée elle-même, très variable sur 5 séances.
- Les chiffres ci-dessus viennent des données publiques. Sur la base complète, `--evaluer` donne une
  erreur de 20,37 points contre 21,04 à 5 séances, 13,18 contre 13,55 à 20 et 9,67 contre 10,01 à 60.
- Les cours ne sont pas corrigés des dividendes : un détachement compte comme une baisse.

**Reste à décider** : le CDC §2.2.2 dit que la volatilité prévue « alimente le Safety Score », alors que
son tableau §2.2.3 définit la métrique par l'écart-type des rendements passés. Le Safety Score reste sur
la volatilité passée tant que Nick n'a pas tranché.

**Décideurs** : Nick (30/12/2026) pour le périmètre, choix de méthode proposés à sa relecture.

---

## 2026-12-30 : Alerte de bulletin introuvable retirée quand il arrive

**Décision** (F04-07) : si un bulletin en retard arrive avant l'envoi de l'email, son alerte est
retirée. C'était déjà le cas pour une panne du site. Une alerte déjà envoyée reste dans l'historique,
et un bulletin refusé garde la sienne.

**Constat** : le bulletin du 23/12/2026 est arrivé le 30/12. Son alerte, déposée le 28/12, serait
partie à tort avec le premier email. Elle a été supprimée de la base.

**Décideurs** : Nick (30/12/2026).

---

## 2026-12-30 : Note des comptes, comparée à la médiane du secteur

**Décision** (CDC §2.2.3) : `comptes.py` donne à chaque société une note de 0 à 100, tirée de ses
comptes. Elle est calculée avec le Safety Score, à chaque séance, et rangée avec lui dans `risk_scores`
(`note_comptes`, et le détail dans `comptes`). Les deux notes restent séparées.

**Demandé par le CDC** : cinq critères à 20 % (rentabilité, croissance, solidité, prix payé, dividende),
la croissance comptant 40 % pour le chiffre d'affaires et 60 % pour le bénéfice ; comparaison à la
médiane du secteur s'il a au moins cinq sociétés, sinon à une catégorie plus large ; pas de note sous
60 % des poids.

**Choix faits là où le CDC ne dit rien** :
- **Points** : 50 à la médiane, 100 au double de la médiane, 0 pour une perte ou un dividende nul,
  proportionnels entre les deux. Un simple rang dans le secteur donnait un classement proche
  (corrélation de 0,94), mais il séparait autant deux banques presque identiques que deux très
  différentes.
- **Rentabilité** : résultat net sur capitaux propres. La marge nette aurait surtout mesuré le métier :
  un distributeur de carburant marge 1 à 2 %, un opérateur télécom 11 à 22 %.
- **Croissance** : dernier exercice comparé à celui de quatre ans plus tôt, soit toute la profondeur de
  la source. Elle ne se mesure pas pour une société qui était en perte et ne l'est plus.
- **Solidité** : capitaux propres sur total du bilan, et ratio de solvabilité pour les services
  financiers, dont le bilan est fait des dépôts des clients.
- **Bénéfice par action du prix payé** : celui que la BRVM retient (`bnpa_boc`), sinon celui du dépôt
  public. Le PER affiché est donc celui du bulletin, au cours de la séance. Cela règle, pour ce critère,
  le choix laissé ouvert le 28/12/2026 pour six titres.
- **Dividende** : le dernier annoncé, net. À partir d'octobre, seul compte celui de l'exercice
  précédent, car 95 % des paiements ont lieu avant la fin de septembre. Une société sans dividende a 0
  point, sauf si elle est cotée depuis moins d'un an.
- **Catégorie plus large** : toutes les sociétés hors services financiers. Elle sert aux
  télécommunications, à l'énergie et aux services publics (deux à quatre sociétés chacun).
- **Comptes trop anciens** : au-delà de deux ans, ils sont écartés. UNLC, dont les derniers comptes
  connus datent de 2023, n'a donc pas de note.
- **Titre suspendu** : pas de note, comme pour le Safety Score.

**Secteurs** : ils viennent maintenant du BOC, où un code suit chaque titre, et la collecte les met à
jour chaque soir. Ceux des fiches de la BRVM suivaient l'ancienne nomenclature, étaient écrits de
plusieurs façons et manquaient pour neuf titres. Sur 31 bulletins de juin à décembre 2026, chacun des
48 titres garde le même secteur.

**Ordre du batch** : inchangé. Les comptes sont mis à jour après les scores, donc un exercice qui vient
d'être publié compte à partir de la séance suivante.

**Effet** : essai sur une copie de la base, pour les onze séances du 11 au 28/12/2026 (46 titres).
- 45 notes au 28/12, de 4 à 84, médiane 52. En tête : CABC (84), STBC (77), NEIC (76). En queue :
  STAC, SCRC et BNBC, sous 10.
- La note bouge peu d'une séance à l'autre : 1,4 point d'écart en moyenne entre le plus haut et le plus
  bas du 11 au 28/12.
- Elle dit autre chose que le Safety Score (corrélation des rangs de 0,39), qui ne change sur aucune
  ligne.

**Limites** :
- La note est relative. Dans un secteur faible, une société moyenne est bien notée : chez les
  industriels, une rentabilité de 7 % double la médiane et vaut 100 points à SIVC.
- La croissance dépend beaucoup de l'année de départ : le bénéfice de CABC a été multiplié par 42 depuis
  le creux de 2021.
- SMBC, PRSC et BNBC n'ont pas de capitaux propres dans la source : ils sont notés sur trois critères,
  juste au seuil de 60 %.
- Pour les six titres aux comptes différents, seul le prix payé suit les comptes IFRS ; rentabilité et
  croissance restent sur les comptes locaux, seuls connus sur cinq ans. Le résultat 2025 de BICB dans le
  dépôt public (24,2 Md) n'a toujours été retrouvé dans aucun document.
- Un recalcul de séances anciennes utilise les comptes connus aujourd'hui, pas ceux de l'époque.

**Décideurs** : Nick (30/12/2026) pour le périmètre, choix de méthode proposés à sa relecture.

---

## 2026-12-30 : Safety Score v1, liquidité composite et poids recalculés

**Décision** (F02-A3, CDC §2.2.3) : le Safety Score remplace ses approximations du 19/08/2026 par la
méthode du CDC v1.2. Le sentiment (5 %) reste à l'écart tant qu'il n'a pas prouvé son utilité.

**Demandé par le CDC** :
- Liquidité composite, sur des échelles fixes : valeur moyenne échangée (50 %, échelle logarithmique
  de 10 000 à 50 M FCFA), fréquence de cotation (30 %), écart entre le plus haut et le plus bas (20 %).
- Bêta contre le BRVM-30 sur un an, et contre le Composite avant que le BRVM-30 ait assez d'historique.
- Une métrique absente n'est plus notée 50 : les poids des autres sont recalculés et la fiabilité du
  score baisse.
- Un titre suspendu n'est pas noté.
- Sous 45 de fiabilité, le score est marqué « lecture incomplète ». L'API donne la fiabilité et cette
  mention, et classe ces titres après les autres.

**Choix faits là où le CDC ne dit rien** :
- **Fenêtre de la liquidité** : un an, comme les autres métriques. Testée sur 115 dates depuis 2016,
  elle annonce la liquidité des trois mois suivants aussi bien qu'une fenêtre d'un mois, et la note
  bouge huit fois moins.
- **Écart haut-bas** : 0 point à 7,5 %, la limite de variation d'une séance à la BRVM. Seules comptent
  les séances échangées dont le plus haut et le plus bas sont réels.
- **Fiabilité du score** : fiabilité des données du titre, multipliée par la part des poids disponibles.
- **Rotation du flottant** : calculée et rangée, mais sans poids. Le CDC la cite « en complément », et
  trois flottants sont à prendre avec prudence (décision du 28/12/2026).
- **Titre coté mais sans cours à la séance** : il reste noté, et son dernier cours ancien baisse sa
  fiabilité. Cela remplace la règle du 25/12/2026, qui l'excluait.
- **Titre introduit depuis peu** : sous 60 rendements, seule sa liquidité est connue, donc « lecture
  incomplète ».

**Recalcul** : `python -m brvm_agents.safety --tout` refait la fiabilité et le Safety Score de toutes les
séances déjà notées. À lancer après une correction de l'historique ou un changement de méthode.

**Effet** : essai sur une copie de la base, pour les dix séances du 11 au 28/12/2026.
- Le classement change peu (corrélation des rangs entre 0,976 et 0,983) et les scores montent de 6 à 7
  points en moyenne.
- UNLC bouge le plus, de 7,7 à 29,3 le 28/12 : son bêta passe de 1,25 contre le Composite à 0,51
  contre le BRVM-30, et sa liquidité de 2 à 72.
- Cinq lignes s'ajoutent : UNLC, deux jours sans cours, et BBGC, trois jours en « lecture incomplète »
  avant d'atteindre 60 rendements. Depuis le 16/12, tous les titres notés dépassent 83 de fiabilité.

**Limites** :
- La nouvelle liquidité sépare peu les titres (entre 72 et 97 le 28/12) : presque tous s'échangent à
  chaque séance. Les moins échangés gagnent donc une dizaine de points sur le score. C'est l'effet des
  échelles du CDC.
- Une séance à un seul cours a un écart haut-bas nul, ce qui flatte un peu les titres peu échangés.
- Les cinq autres sous-scores restent des rangs : le Safety Score compare les titres entre eux.

**Décideurs** : Nick (30/12/2026) pour le périmètre, choix de méthode proposés à sa relecture.

---

## 2026-12-30 : created_at et updated_at, là où une ligne peut changer

**Décision** : huit collections portent maintenant `created_at` et `updated_at`, en UTC. Le critère est
simple : une ligne qui peut être corrigée ou recalculée après sa création, sans autre date pour le
savoir. Le même jour, 45 scores de fiabilité avaient un peu changé après un recalcul, et rien en base
ne disait quand.

| Collection | Ce qui la modifie après coup |
|---|---|
| `ohlcv_daily`, `indices_daily` | fractionnements, haut et bas complétés, correction par le bulletin |
| `bonds` | échéance corrigée, rendement et duration recalculés |
| `instruments` | nombre de titres, flottant, statut de cotation, opérations |
| `dividends` | montant corrigé par un avis ou par le bulletin |
| `fundamentals` | comptes corrigés à la source |
| `data_quality`, `risk_scores` | recalcul après un bulletin tardif ou un changement de règle |

**Collections laissées de côté** :
- `market_data`, `exchange_rates`, `lignes_ecartees` : écrites une fois, elles ne changent plus. Leur
  date et leur source suffisent.
- `corporate_events` : copie du registre public, avec la date de publication de l'avis.
- `notations` : une nouvelle note crée une nouvelle ligne, et les corrections passent par
  `notations.csv`, suivi dans git.
- `indicators` : entièrement recalculés depuis `ohlcv_daily`, qui porte les dates.
- `batch_runs`, `alertes_internes`, `data_status` : elles ont déjà leur date (`maj`, `creee`,
  `mis_a_jour`).

**Règle** : `updated_at` ne bouge que si une valeur change. Le batch réécrit beaucoup de lignes à
l'identique cinq fois par jour ; sans cette règle, la date donnerait toujours le dernier passage. La
comparaison est faite par MongoDB, dans l'écriture elle-même. Deux cas ne comptent pas : la date de
relevé et le PER des fondamentaux, qui bougent chaque jour sans que les comptes changent, et l'annonce
d'un dividende que le bulletin répète à l'identique jusqu'au paiement. Les mesures de risque sont
arrondies à six décimales avant d'être rangées : entre le PC (Windows) et le conteneur (Linux), les
dernières décimales du calcul diffèrent sans que le score change.

**Lignes déjà en base** : `created_at` vient de l'identifiant MongoDB, qui contient la date de création.
La dernière modification n'avait pas été gardée : `updated_at` prend la date de l'ajout des deux champs.

**Scores remis à jour** : l'essai a montré que les scores déjà en base n'avaient pas suivi les
corrections de cours du 29/12/2026. La fiabilité et le Safety Score des dix séances du 11 au
28/12/2026 ont été recalculés, et 47 scores d'essai du 19/08/2026, sans séance derrière, supprimés.
À retenir : une correction de l'historique se termine par le recalcul des scores déjà en base.

**À venir** : les comptes utilisateurs et les abonnements auront les deux champs dès leur création.

**Décideurs** : Nick (30/12/2026), pour l'ajout « là où c'est nécessaire », le choix des collections et
le recalcul des scores.

---

## 2026-12-30 : État des données, contrôlé à chaque passage du batch

**Décision** (F01-12) : `etat.py` relève pour 12 jeux de données la date la plus récente, la dernière
mise à jour et la couverture. Le résultat est dans la nouvelle collection `data_status`, une fiche par
jeu, et l'API le donne sur `/data-status`. La page publique « Méthodologie et état des données »
(F03-11) s'en servira.

**États possibles** :
- `en_retard` : les cotations ont plus de 7 jours, un calcul n'a pas suivi la dernière séance, les
  avis ont plus de 21 jours (la BRVM est restée jusqu'à 19 jours sans en publier, en janvier 2026), le
  cours du dollar plus de 7, ou une donnée de référence n'a pas pu être mise à jour depuis 3 jours.
- `incomplet` : la couverture passe sous 90 %. Pour les indices, il faut les onze.
- `a_jour` sinon.

**Couverture** : ce qui est présent par rapport à ce qui est attendu, avec la liste des manquants.

| Jeu | Attendu | Présent |
|---|---|---|
| Cotations, historique, indicateurs, fiabilité, Safety Score | titres cotés, ni suspendus ni radiés | une ligne à la dernière séance |
| Indices | les 11 indices du bulletin | une valeur à la dernière séance |
| Obligations | obligations du bulletin | échéance connue |
| Dividendes | titres qui ont déjà payé un dividende | dernier montant confirmé |
| Notations | émetteurs d'obligations, hors FCTC | une note encore valable |
| Fondamentaux | titres cotés | comptes du dernier exercice, nombre de titres et flottant |

Les avis et le cours du dollar n'ont pas de couverture : seule leur date compte. Les notations n'ont
pas de seuil, car les agences révisent souvent leurs notes après la fin de validité.

**Alerte** : un message part quand l'état d'un jeu se dégrade, une seule fois tant qu'il ne s'est pas
rétabli. Le retard des avis couvre un cas que rien ne signalait : le dépôt public répond toujours,
mais n'est plus alimenté.

**API** : `/market` ne montre plus que les indices de la séance. Les sept indices de l'ancienne
nomenclature, arrêtés en 2025, restent sur `/indices`.

**Limites** :
- L'historique des contrôles n'est pas gardé, seulement le dernier.
- Si le PC est éteint, aucun contrôle ne tourne. Cette surveillance viendra avec le serveur.

**Décideurs** : Nick (30/12/2026) pour le périmètre et les seuils, ajoutés au CDC (F01-12).

---

## 2026-12-30 : Finitions du Collecteur, indices, cours en dollars et dividende non confirmé

**Décision** (CDC §2.2.1, §1.3.1 et F01-09) : la collecte range chaque jour les 11 indices du bulletin,
les cours peuvent être lus en dollars, et le score de fiabilité tient compte du dernier dividende.

**Indices** : la première page du bulletin donne le Composite, le BRVM-30, le Prestige, le Principal et
les 7 secteurs de la nomenclature 2025. Seuls les deux premiers étaient gardés. Les codes sont ceux du
dépôt public, pour prolonger les séries existantes. Les indices « Total Return » ne sont pas gardés,
le CDC ne les demande pas.

Le nom du Principal et celui de la Consommation de base sont suivis d'un renvoi, « (**) ». Dans le
bulletin du 30/12/2026, il est imprimé avec une police sans table de caractères, et ces deux indices
n'étaient pas lus. Il est maintenant traduit, comme dans le tableau des obligations (corrigé le
31/12/2026).

**Cours du dollar** : le CDC cite le taux de change de la BCEAO. Sa page ne montre qu'un jour à la fois
et n'offre pas de fichier. `taux_change.py` refait donc son calcul : la parité fixe de l'euro (655,957
FCFA) divisée par le cours euro-dollar de la Banque centrale européenne, arrondie au centime. Le
résultat est identique au cours publié par la BCEAO aux trois dates comparées (24, 28 et 29/12/2026).
La série de la BCE remonte à 1999 et s'obtient en une requête. Elle est dans la nouvelle collection
`exchange_rates`, mise à jour par le batch après les scores.

La clôture en dollars (`close_usd`) est calculée par l'API à la lecture, avec le cours du jour ou, à
défaut, le dernier publié avant. Elle n'est pas stockée : un fractionnement change toute la série en
FCFA, et une copie en dollars deviendrait fausse.

**Dividende non confirmé** : 10 points de pénalité quand le montant du dernier dividende payé n'a que
le calendrier de la BRVM pour source, sans avis lu, sans annonce du bulletin et sans montant égal dans
la colonne « Dernier dividende payé ». Exemple : SEMC, 14,40 F au calendrier et 14 F au bulletin.
C'est la plus faible des pénalités : elle ne touche pas les cours, sur lesquels reposent les scores.
Un titre qui n'a jamais versé de dividende n'est pas pénalisé. Après un fractionnement, le bulletin
divise aussi l'ancien dividende : la comparaison en tient maintenant compte (SIVC, 630 F payés en
2017, 63 F au bulletin depuis la division du titre par dix).

**Limites** :
- Dans la source publique, l'indice des services publics (BRVM-SP) s'arrête en janvier 2025 et ne
  reprend qu'en novembre 2026. Les bulletins de cette période permettraient de combler le trou.
- Si la BRVM renomme un indice de compartiment ou de secteur, il manque sans alerte. Ce contrôle
  relève de l'état des données (F01-12).
- La BCE ne publie rien les week-ends et ses jours fériés : le dernier cours connu est alors repris.

**Décideurs** : Nick (30/12/2026) pour le périmètre, source du dollar et poids de la pénalité proposés à
sa relecture.

---

## 2026-12-29 : Obligations, échéancier reconstitué, rendement, duration et notations

**Décision** (F01-05) : `bonds.py` lit maintenant toutes les colonnes du tableau des obligations.
`rendement.py` en déduit la date d'échéance, le rendement actuariel et la duration. `notations.py`
range les notes des États, des institutions et des sociétés dans la nouvelle collection `notations`.

**Lecture du bulletin** : le tableau est lu à la position de ses filets, avec les lignes de titre
coupées en deux. L'ancienne lecture perdait l'année d'échéance de 69 obligations sur 211 et le taux de
24, classait les emprunts de la BIDC et de la CRRH parmi les emprunts d'État, et ne voyait pas les
trois obligations de Fidelis Finance, dont le code a sept lettres. Le cours, la mention « NC » ou
« SP », le volume, le coupon couru et le coupon net sont maintenant gardés.

**Remboursement du capital** : le bulletin écrit AC (amortissement constant) ou ACD (constant différé)
sans donner le différé. Trois sources permettent de reconstituer le calendrier, de la plus sûre à la
moins sûre :
1. Le nominal du bulletin, dès qu'il baisse : le reste est rendu en tranches égales.
2. La fiche technique du dépositaire central (DC/BR), qui donne l'échéancier de l'emprunt. Une centaine
   de fiches ont été lues le 29/12/2026. Le différé va de zéro à trois ans : trois ans pour les emprunts
   du Mali à sept ans ou plus, un an pour ceux du Sénégal à cinq ans. Six FCTC ont des tranches
   inégales. Ces cas sont dans `echeances.csv`, colonne `tranches`.
3. Une règle par défaut, pour les emprunts sans fiche : deux ans de différé, puis une tranche égale à
   chaque coupon. C'est ce que donnent presque toutes les fiches de la Côte d'Ivoire. Sur 64 bulletins
   de 2018 à 2026, elle retrouve tous les nominaux suivants de 48 emprunts sur 70, dont 42 des 54 emprunts
   d'État.

Pour deux FCTC (FEPTC.O2 et O3), la fiche annonce un remboursement sans différé alors que le nominal du
bulletin montre deux ans de différé. Le bulletin l'emporte.

Beaucoup d'emprunts gardent un nominal de 10 000 FCFA jusqu'à la fin. Ce n'est pas un remboursement
final : la note d'information du TPCI 2017-2024 précise que l'État rembourse alors une partie des
titres, un dixième à chaque semestre, sans baisser le nominal. En moyenne, un porteur reçoit les mêmes
sommes, et le calcul est le même. Les FCTC marqués AC remboursent dès le premier coupon.

**Date d'échéance** : elle vient de l'année du titre et de la date du coupon. Avec deux ou quatre
coupons par an, plusieurs dates sont possibles : la première cotation donne alors la date d'émission.
Les fiches du DC/BR ont corrigé dix dates ainsi déduites, par exemple quand l'emprunt a été émis
l'année suivant celle du titre (Ecobank, Sucrivoire). Les 114 obligations concernées sont dans
`echeances.csv`, avec l'origine de chaque date.
Les nouvelles sont datées seules, à leur première apparition dans `bonds`.

**Calcul** : rendement actuariel annuel avant impôt, au cours de référence augmenté du coupon couru.
Quand le bulletin marque « (*) », le coupon à venir reste au vendeur et n'est pas compté. La duration
est celle de Macaulay, et la duration modifiée est aussi calculée. Pour le seul emprunt à taux
variable (TPCI.O77), le coupon annoncé est supposé se répéter.

**Notations** : `notations.csv` est tenu à la main, une ligne par note, avec sa date et sa source. Le
fichier couvre les 7 États, 37 sociétés cotées et 5 autres émetteurs. Les agences n'ont pas de flux
libre et les notes des États ne passent pas par la BRVM. Le batch lit ensuite les fiches Bloomfield que
la BRVM publie pour les sociétés, sans archiver le PDF, et signale par email les avis des autres
agences, à ajouter au fichier.

**Limites** :
- Quinze emprunts encore dans leur différé n'ont pas de fiche au DC/BR et suivent la règle par défaut :
  EOM.O17 et O18, TPBF.O28 à O30, TPBJ.O9 et O10, TPCI.O99 et O100, TPNE.O10, TPTG.O7 et O8, SWAS.O1,
  FEPTC.O4 à O6. Une année d'écart sur le différé change la duration d'environ cinq mois, et presque pas
  le rendement d'un titre au pair. Un nouvel emprunt suit aussi la règle, tant que sa fiche n'est pas
  ajoutée au fichier.
- La plupart des obligations s'échangent rarement. Le cours de référence peut dater de plusieurs mois et
  donner un rendement irréaliste, parfois négatif. `mention` vaut `non_cote` quand le titre n'a pas été
  échangé ce jour-là. À moins de 30 jours de l'échéance, le rendement n'est pas calculé.
- Les notes des États changent souvent : celle du Sénégal a été abaissée plusieurs fois en 2026. Elles
  doivent être mises à jour à la main.
- Bloomfield ne note pas tous les États. Une note en devises ne mesure pas le risque d'un emprunt en
  FCFA : la colonne `echelle` fait la différence quand la source la donne.
- La note de la société qui a cédé ses créances ne s'applique pas à son FCTC. Certains FCTC ont leur
  propre note, contrairement à ce qui était écrit ici (corrigé le 31/12/2026).

**Décideurs** : Nick (29/12/2026) pour le périmètre, règle de remboursement proposée à sa relecture.

---

## 2026-12-29 : Barres douteuses écartées des séries et journalisées

**Décision** (F01-04) : à chaque backfill, les cours et les indices passent trois contrôles avant
d'être rangés. Une barre écartée n'est ni corrigée, ni estimée. Elle va dans la nouvelle collection
`lignes_ecartees`, avec son motif, ses valeurs et sa source.

| Motif | Règle | Cas trouvés le 29/12/2026 |
|---|---|---|
| `jour_ferie` | la BRVM n'a pas tenu de séance ce jour-là | 248 barres d'actions sur 20 jours, 825 points d'indices sur 126 jours |
| `hors_fourchette` | ouverture ou clôture hors du plus bas et du plus haut | 1 barre : Abidjan Catering, 02/08/2002 |
| `pointe_isolee` | saut de plus de 25 %, puis retour à 10 % près du cours d'avant en 5 séances au plus | aucun |

La source retire déjà les pointes et la plupart des jours fériés. Il lui restait des jours fériés où
elle répète la séance précédente, surtout de 2015 à 2017. La règle des pointes sert surtout à se
protéger d'une erreur future.

**Jours fériés** (`calendrier.py`) :
- Dates fixes, et fêtes calculées à partir de Pâques.
- Autres dates lues dans le titre des avis de la BRVM (« Rappel, mardi 25 août 2026, jour férié »).
  L'année est la plus proche de la publication, car un avis de 2023 porte l'année 2022.
- 19 dates sans avis daté (fêtes musulmanes, victoires à la CAN), inscrites dans
  `FERIES_CONSTATES` : la source y répète la séance précédente, indices compris.

**Copie exacte de la veille** : la règle s'applique à une séance entière. La source la contrôle pour
l'historique, et la collecte refuse un bulletin identique au précédent. Deux séances identiques
restent possibles pour un seul titre : ces barres sont gardées.

**Le BOC fait foi** : ces contrôles ne retirent jamais une barre venue du BOC, qui a les siens dans
`collecte.py`. Le backfill des indices garde maintenant les points du BOC, comme celui des cours.
Un jour férié connu n'est plus compté comme un bulletin en retard : l'alerte des 5 jours ne concerne
plus que les vrais retards et les fermetures non annoncées.

**Indicateurs** : leur calcul supprime désormais les lignes dont la barre n'existe plus. Sans cela,
celles des barres écartées restaient dans `indicators`.

**Correction de `boc.py`** : à partir d'un milliard de FCFA, le bulletin imprime les trois derniers
chiffres de la valeur échangée à la ligne du dessous. Elle était donc enregistrée 1 000 fois trop
petite. Le nombre du dessous est repris si la valeur complète correspond au volume échangé. Cinq
cotations de 2026 sont concernées : Ecobank CI (07/07) et SONATEL (14/07, 15/07, 14/12 et 18/12).

**Limites** :
- Une fête sans avis daté doit être ajoutée à la main dans `FERIES_CONSTATES`.
- Lors de 31 séances de 2012 à 2025, la source a un point d'indice mais aucun cours d'action.
  Rien n'est inventé pour combler ces trous.
- Le 01/11/2022, jour férié, six indices de la source changent de valeur alors que leur point du 31/10
  répète celui du 28/10 : la séance du 31/10 semble datée un jour trop tard. Le point est écarté comme
  les autres, sans être déplacé. Il reste dans `lignes_ecartees`.
- ETI et PALMCI (17/07/2015) et SETAO (12/09/2016) n'ont pas de barre à la séance qui précède le jour
  férié. La barre écartée en est peut-être la seule trace.
- Les anciennes barres (avant novembre 2006 pour la plupart) ne peuvent pas être comparées à un
  bulletin.

**Décideurs** : Nick (29/12/2026) pour le périmètre, seuils proposés à sa relecture.

---

## 2026-12-29 : Fractionnements, attributions gratuites et droits ajustés d'après les avis

**Décision** (F01-07) : `operations.py` lit les opérations sur titre dans les avis officiels
(`corporate_events`) et ramène les cours antérieurs à l'échelle actuelle. Les volumes suivent le
nombre de titres. Une opération n'est appliquée que si la rupture est visible : le dépôt public
ajuste lui-même la plupart de ses cours, et une série n'est jamais ajustée deux fois. SONATEL n'est
donc plus un cas particulier écrit dans `backfill.py`.

**Ce que la source laissait à corriger** :
- Six ruptures de cours depuis 2016, toutes expliquées par un document officiel :

| Titre | Séance | Opération | Facteur |
|---|---|---|---|
| SONATEL | 26/10/2026 | fractionnement, 10 pour 1 | 0,1 |
| SAFCA | 24/04/2026 | droit de souscription : 5 505 F, référence 3 890 F sans le droit | 0,7066 |
| FILTISAC | 26/09/2025 | dividende exceptionnel de 564,96 F net, cours de 3 760 F | 0,8497 |
| ONATEL BF | 05/02/2018 | fractionnement d'août 2018, 2 pour 1, ajusté par la source à partir de cette date seulement | 0,5 |
| BOA Côte d'Ivoire | 09/06/2016 | attribution gratuite, 9 pour 41 | 0,82 |
| BOA Niger | 03/06/2016 | attribution gratuite, 1 pour 19 | 0,95 |

- Volumes de 36 titres avant le 05/02/2018 : la source reprend alors un autre fournisseur, dont les
  volumes ne tiennent pas compte des fractionnements de 2012 à 2019. Quand elle les a ajustés
  (PALMCI, SEMC et toutes les opérations de 2024), ils sont des multiples du rapport, arrondis à
  l'entier inférieur : c'est ce qui permet de ne pas les ajuster deux fois.
- SONATEL avant novembre 2006 : les 1 627 séances de l'ancien dépôt sont divisées par 10. La série
  est continue de 1998 à aujourd'hui.

**Règles** :
- Le titre d'un avis donne le plus souvent le rapport (« 10 actions nouvelles pour 1 ancienne »).
  `OPERATIONS` complète ceux qui ne le donnent pas ou dont la date est fausse, après lecture du
  document : 12 opérations sur 60.
- L'avis d'une attribution donne la date d'enregistrement. Le droit est détaché deux séances avant.
- Droits de souscription : le CDC ne les cite pas, mais leur détachement fait baisser le cours de la
  même façon. Ils sont ajustés avec la valeur théorique publiée par la BRVM.
- Dividendes : seul un dividende exceptionnel est ajusté, pour son montant net, celui que la BRVM
  retranche du cours. Un dividende annuel reste visible dans la série, même élevé : celui de
  FILTISAC (1 161,60 F net), détaché le même jour, y laisse une baisse de 32 %.
- `dividends` garde les montants de l'époque. `facteur_ajustement` les ramène au titre actuel.
- Les opérations sont copiées dans `instruments` et renvoyées par l'API (`/stocks/{ticker}`), pour
  être signalées sur les graphiques.

**Chaque soir**, la collecte compare la série au cours précédent du BOC, déjà ajusté par la BRVM.
Si un avis explique l'écart, l'historique du titre est ajusté et ses indicateurs sont recalculés.
Sinon, un saut de plus de 7,6 % que le dividende du jour n'explique pas déclenche une alerte. Il faut
alors lire l'avis, compléter `OPERATIONS` et relancer la séance. Cette règle complète celle du
2026-07-21.

**Backfill** : il garde désormais les barres venues du BOC, qui fait foi. Il se lance après `avis`,
qui fournit les opérations.

**Limites** :
- Le registre ne contient aucun avis de ce type avant juin 2016. Les ruptures plus anciennes ne sont
  pas expliquées et restent telles quelles.
- Une baisse de moins de 7,6 % ne se distingue pas d'une séance ordinaire : le droit de souscription
  de BOA Mali du 06/10/2021 (6,6 %) est connu et signalé, mais pas ajusté dans l'historique.
- Le droit de souscription d'Unilever de juillet 2019 est écarté : le titre n'a aucun cours dans la
  source entre le 23/07/2019 et le 03/07/2020.
- BOA Niger passe de 702 F (26/09/2006) à 1 274 F (06/11/2006) entre l'ancien dépôt et la source,
  sans explication trouvée.
- Le volume n'est pas ajusté pour un droit de souscription ou un dividende. La valeur échangée de
  SAFCA avant le 24/04/2026 est donc sous-estimée d'environ 30 %.

**Correction de `boc.py`** : la veille d'une opération, le BOC ajoute une mention « (Val-T) » dans
la ligne du titre, qui n'était alors plus lue (SONATEL, 23/10/2026).

**Décideurs** : Nick (29/12/2026) pour le périmètre, règles proposées à sa relecture.

---

## 2026-12-28 : Fondamentaux, nombre de titres et flottant contrôlés avec le BOC

**Décision** (F01-10) : `fondamentaux.py` remplit `fundamentals`, une fiche par titre et par
exercice (CDC §4.4), et complète le nombre de titres et le flottant dans `instruments`. Le batch le
lance après les scores, comme les avis : un échec alerte sans rien bloquer.

**Source** : le dépôt public relève chaque jour les comptes publiés par SikaFinance (48 titres, cinq
exercices, 240 fiches). Seuls les montants sont repris ; marges, rentabilité et croissance se
recalculent. Un exercice que la source ne montre plus reste en base. Le dividende reste dans
`dividends`, qui a la même clé. Pour une banque, `ca` est le produit net bancaire.

**Bénéfice par action (BNPA) et PER** :
- `per` est le dernier cours divisé par `bnpa`, sur l'exercice de référence (`reference: true`), le
  dernier publié. Il reste vide pour une société en perte.
- Le BOC imprime son propre PER, d'où l'on tire le BNPA de la BRVM (`bnpa_boc`, `per_boc`). En
  décembre 2026, il confirme 37 titres sur 48. Quatre sociétés en perte n'ont pas de PER, et SEMC,
  suspendu, n'est pas comparé : un PER de plus de 30 jours peut porter sur d'anciens comptes.
- Il diffère pour 6 titres : BICB, ONTBF, SDCC, TTLS, CABC et ABJC. Vérification faite dans leurs
  états financiers, la BRVM retient leurs comptes IFRS et le dépôt public leurs comptes locaux
  (SYSCOHADA). Seul le résultat de BICB dans le dépôt public (24,2 Md, contre 36,2 Md en IFRS) n'a
  été retrouvé dans aucun document. Les deux BNPA sont gardés ; il reste à choisir lequel utiliser
  dans la note des comptes (§2.2.3).
- ETI : le dépôt public donne 10 F de BNPA pour 2025. Le BOC confirme le calcul « résultat net /
  nombre de titres », soit 19,11 F, qui est retenu (`origine_bnpa: calcule`).

**Nombre de titres** : la capitalisation imprimée par le BOC est la somme des nombres de titres
multipliés par les cours. Avec les nombres du dépôt public et trois corrections (Sonatel, SAFCA,
Bridge Bank), le compte tombe juste au franc près sur les 31 bulletins en cache, de juin à décembre
2026. La collecte refait ce contrôle chaque jour. Un écart déclenche une alerte, qui propose le
titre concerné si un avis récent porte sur son capital ; il faut alors compléter `NOMBRE_TITRES`.

**Flottant** : celui de la fiche officielle de la BRVM si elle a moins de trois ans, sinon celui du
dépôt public, dont ni la date ni l'origine ne sont connues (`flottant_source`). Les 20 % exacts de
NSIA Banque, Oragroup et SIB sont à prendre avec prudence. Bridge Bank n'a pas de fiche : 20 %,
d'après son avis de première cotation (10 millions de titres vendus sur 50).

**Corrections de `fiches.py`** : 24 nombres d'actions en base étaient faux, car la plupart des
fiches datent de 2015 ou écrivent « 27.450.000 ». Le nombre d'actions n'en est donc plus tiré. La
fiche de CFAO, qui affiche le symbole de Bernabé, et celle de SICABLE, sans symbole, sont rattachées
à leur titre. La décision du 2026-07-21 (flottant et nombre d'actions tirés des fiches) est donc
modifiée.

**Correction de `boc.py`** : un titre coté depuis moins d'un an n'a pas de variation annuelle dans
le BOC. Le PER de Bridge Bank était donc rangé à la place de cette variation, désormais laissée
vide.

**Limites** : la source s'arrête à 2024 pour SEMC et SICC, et à 2023 pour UNLC. La licence de
SikaFinance reste à obtenir avant toute offre payante (§2.1).

**Décideurs** : Nick (28/12/2026) pour le périmètre, règles proposées à sa relecture.

---

## 2026-12-28 : Avis officiels classés, dividendes brut et net

**Décision** (F01-03) : `avis.py` et `dividendes.py` remplissent `corporate_events` et `dividends`,
les deux collections prévues par le CDC §4.4. Le batch les met à jour à chaque passage, après les
scores : aucun n'en dépend encore, donc un échec déclenche une alerte sans rien bloquer.

**Sources** :
- Les 7 501 avis et les 328 dividendes (exercices 2015 à 2025) viennent du dépôt public, qui suit
  chaque jour les pages de la BRVM. Le classement en neuf familles est le nôtre, et les textes
  rédigés par le dépôt public ne sont pas repris.
- Le BOC annonce chaque paiement dans « Opérations en cours », avec le brut et le taux de retenue,
  ou avec le net. Sa colonne « Dernier dividende payé » sert à confirmer le net.

**Règles pour les dividendes** :
- Une fiche par titre et par exercice. Le net est celui d'une personne physique.
- Ordre de confiance : avis lu, puis BOC, puis calendrier de la BRVM. L'annonce du BOC la plus
  récente l'emporte. Exemple : Ecobank TG, 0,9 F au calendrier, corrigé à 0,9184 F par le BOC.
- Un brut n'est jamais recalculé. Il n'est connu que pour 41 fiches, toutes à partir de l'exercice
  2024 : les avis plus anciens que nous avons lus ne donnent que le net.
- `confirme` compare le net au BOC à 1 % près : vrai, faux (la valeur du BOC est dans `net_boc`), ou
  vide si aucun bulletin collecté n'en parle.
- Une date incohérente est gardée et signalée dans `anomalies_dates` (14 fiches). Exemple : SOGB,
  exercice 2025, détachement un dimanche, avant même l'avis.
- Paiement que seul le BOC connaît : l'exercice est supposé être l'année précédant le paiement, ce
  qui est vrai pour 326 des 328 fiches. Une annonce non reconnue part par email, une seule fois.

**Archive des PDF, suspendue jusqu'à l'arrivée du serveur** (écart provisoire avec F01-03) : chaque
avis garde le lien vers son document, mais le batch ne télécharge rien. L'archive complète compte
environ 6 300 documents et 7 Go, dont 4 Go de rapports annuels (estimation sur 36 PDF), et prend une
vingtaine d'heures : brvm.org impose 10 secondes entre deux requêtes. Le code est prêt :
`python -m brvm_scraper.avis --pdf N` archive N documents, les avis de dividende et d'opérations sur
titres d'abord, les rapports annuels en dernier.

**Limites** :
- Les avis dépendent du dépôt public. S'il s'arrête, seuls les dividendes du BOC continuent.
- La plupart des avis sont des images scannées : les lire demande l'OCR prévu pour la recherche
  documentaire (CDC §2.2.5). D'ici là, les montants absents des sources ci-dessus restent vides.
- Les montants sont ceux de l'époque : le rendement devra tenir compte des fractionnements (F01-07).
- 72 avis n'ont pas de document et 6 pointent vers RichBourse : ils ne seront pas archivés.

**Décideurs** : Nick (28/12/2026) pour le périmètre et l'archive suspendue, règles proposées à sa
relecture.

---

## 2026-12-27 : Statut de cotation lu dans le BOC, historique tiré des avis

**Décision** (F01-11) : `statuts.py` suit les suspensions, reprises, radiations et admissions des
actions. Chaque fiche d'`instruments` porte une liste `statuts` (statut, date d'effet, numéro et PDF
de l'avis). Aucune collection n'est ajoutée au modèle du CDC §4.4.

**Sources** :
- Le BOC fait foi au quotidien. Il écrit « SP » (suspendu) ou « NC » (non coté ce jour) à la place
  des cours. Ces lignes étaient ignorées sans trace ; elles vont maintenant dans le journal de
  `data_quality`. « NC » veut dire que le titre n'a pas été échangé : son statut ne change pas.
- L'historique vient des avis officiels du dépôt public (`events.json`), chargés une fois avec
  `python -m brvm_scraper.statuts`. Le BOC n'est en base que pour juin, juillet et décembre 2026.

**Règles** :
- Une suspension commence à la première séance sans cours à partir de l'avis. Elle finit au premier
  cours après l'avis de reprise ou, sans avis de reprise (Oragroup en 2020), au premier cours publié.
- Titre absent de 5 bulletins de suite : radié à partir du premier. La BRVM n'a pas de mention pour
  ce cas et le dépôt public se trompe de date (Movis CI : octobre 2026 au lieu de juin 2025). C'est
  donc une déduction, à vérifier quand l'alerte arrive.
- Titre qui apparaît dans le BOC sans aucun cours antérieur : nouvelle admission.
- Chaque changement est signalé une fois par email à l'équipe.

**Constat** : SEMC et SICC sont suspendus depuis le 16/09/2026 (avis 270-2026 et 268-2026). Ils
n'ont pas de cours, donc pas de Safety Score, comme le demande le CDC §2.2.3.

**Limites** : pour une suspension future, le numéro et le PDF de l'avis arrivent avec l'ingestion
quotidienne des avis (F01-03, voir l'entrée du 28/12/2026). Les avis de suspension du dépôt public
commencent en 2018 : une suspension plus ancienne n'apparaît pas.

**Décideurs** : Nick (27/12/2026) pour le périmètre, règles proposées à sa relecture.

---

## 2026-12-27 : ruff et ty lancés avec uv

**Décision** : trois vérifications avant chaque commit, sans aucune erreur, et dans l'intégration
continue : `uvx ruff check apps`, `uvx ruff format --check apps` et `uvx ty check`. ty remplace mypy.
C'est un écart avec le CDC §7.2.1, qui demande « mypy en mode strict ».

**Conséquences** :
- Un seul fichier `ty.toml` à la racine remplace les trois sections mypy. Il couvre aussi les tests.
- ty n'exige pas que les fonctions soient annotées : les règles `ANN0` et `ANN2` de ruff le font.
- ty cherche les dépendances dans le venv actif, à activer avant de le lancer.
- La CI installe ses dépendances avec uv et fixe les versions (ruff 0.17.8, ty 1.5.0), à monter à
  la main.

**Décideurs** : Nick (27/12/2026).

---

## 2026-12-26 : Panne de la source, alertes par email et intégration continue

**Panne du site de la BRVM** : seul un code 404 veut dire « bulletin absent ». Délai dépassé,
connexion impossible, autre code HTTP ou page à la place du PDF valent panne, après un second essai
30 secondes plus tard. Après deux jours de bulletins sans réponse, le passage n'insiste pas. Alerte
le jour même, une fois par jour. Si l'alerte n'a pas pu partir et que le site répond au passage
suivant, elle est retirée : c'est la connexion de la machine du batch qui manquait.

**Alertes internes (F04-07)** : par email, sans service tiers.
- `alertes.py` range chaque alerte dans `alertes_internes`, puis envoie un seul email par passage.
  Un email qui ne part pas est renvoyé au passage suivant. Le canal Redis `brvm:alertes_internes`,
  que personne n'écoutait, est supprimé.
- Sujets : panne du site, bulletin refusé ou introuvable depuis 5 jours, étape en échec, titre passé
  sous 60 de fiabilité, série rompue par un fractionnement. Au plus une alerte par mois pour un même
  problème sur un même titre.
- Si MongoDB ne répond pas, l'email part directement.
- Limite connue : si le PC est éteint ou si le worker est arrêté, rien ne part. À couvrir par une
  surveillance externe au moment de l'hébergement.

**Intégration continue (§8.2)** : `.github/workflows/ci.yml`, à chaque push. Écarts avec le CDC :
- Contrôles en parallèle et non à la suite : une faille publiée dans une dépendance ne doit pas
  masquer le résultat des tests.
- pip-audit remplace Safety, qui demande un compte.
- Les tests de l'API remplissent leur propre base temporaire, au lieu de lire la base réelle.
- Reste à faire : couverture, construction et publication des images Docker.

**Décideurs** : Nick (26/12/2026) pour le périmètre, choix techniques proposés à sa relecture.

---

## 2026-12-25 : Batch du soir avec taskiq, première version

**Décision** : `apps/agents/brvm_agents/batch.py` enchaîne collecte, indicateurs, fiabilité et
Safety Score (CDC §4.3.1). Le Prédicteur et le Sentiment s'ajouteront à la liste `ETAPES`.

**Fonctionnement** :
- Cinq passages par jour (7 h, 13 h, 17 h, 19 h et 21 h UTC), week-end compris. En décembre 2026, la
  BRVM a mis en ligne certains BOC un à deux jours après la séance, à toute heure.
- Chaque passage cherche tous les BOC manquants des 10 derniers jours ouvrés. Si l'un arrive après
  ceux des séances suivantes, celles-ci sont recalculées. Un point issu du backfill ne remplace pas
  le BOC. Au-delà de 10 jours de retard, le batch demande un backfill.
- Un BOC refusé n'empêche pas de traiter les autres. Un jour sans BOC depuis 5 jours (retard anormal
  ou jour férié) déclenche une seule alerte.
- `batch_runs` garde le statut de chaque séance. Événement Redis `brvm:donnees_pretes` en cas de
  succès, alerte par email en cas d'échec (voir l'entrée du 26/12/2026).
- `risk_scores` est daté de la séance, et non plus de l'heure du calcul. Les titres sans cours à la
  séance sont exclus du classement.

**Choix techniques** :
- Le BOC n'a ni haut ni bas : ses barres portent `haut_bas_fiable: false`, et ATR, ADX et
  stochastique restent vides pour elles. Le dépôt public, publié plus tard dans la soirée, les
  complète au batch suivant, seulement si la clôture concorde. Son absence ne bloque rien.
- Une séance est un jour ayant des cours d'actions : la source ajoute parfois un point d'indice un
  jour férié (25/12/2026), qui ne compte ni pour le score, ni pour la fiabilité, ni pour le rattrapage.
- Écart de plus de 25 % entre la série et le cours précédent du BOC : fractionnement probable, la
  série du titre n'est pas prolongée et le motif va dans `data_quality`.
- Barème de fiabilité (F01-09), absent du CDC : cours absents 40, dernier cours ancien 30, séances
  sans volume 25, historique court 20, cours figés 15.
- Broker `ListQueueBroker` avec `socket_timeout=None` : sinon le délai de 5 s par défaut de
  redis-py 8 fait tomber un worker inactif.

**Reste à faire** : indices sectoriels depuis le BOC (seuls Composite et BRVM 30 sont prolongés),
conversion en USD, pénalité « dividende non confirmé », métriques Prometheus, Safety Score v1.

**Décideurs** : Nick (25/12/2026) pour le batch, choix techniques et barème proposés à sa relecture.

---

## 2026-12-25 : Backfill migré vers harzat/brvm-data-public

**Décision** : `backfill.py` et `indices.py` lisent le nouveau dépôt. La liste des titres et des
indices vient de ses registres JSON, et non plus d'une liste figée dans le code.

**Corrections à l'ingestion** (vérifiées sur les données du 24/12/2026) :
- Actions : « Plus bas » et « Ouverture » sont échangés quand la variation est écrite avec un
  point décimal. Après correction, les 141 549 lignes respectent la fourchette haut-bas.
- Indices : pas d'échange. Leurs variations ont toujours un point décimal, sans ce défaut.
- SONATEL : cours antérieurs au 26/10/2026 divisés par 10 et volumes multipliés par 10,
  seulement si la rupture est visible dans la source.

**Conséquences** :
- Sur la période couverte, la nouvelle série remplace l'ancienne : les barres absentes du nouveau
  dépôt sont supprimées de `ohlcv_daily` et de `indices_daily`.
- Le nouveau dépôt commence fin 2006. Les barres antérieures déjà en base sont conservées, mais
  celles de SONATEL restent à l'échelle d'avant le fractionnement.
- Archives MinIO sous `github/harzat/` ; celles de l'ancien dépôt ne sont pas écrasées.
- Reste à faire (F01-07) : ajustement général à partir des avis BRVM.

**Décideurs** : Nick (25/12/2026) pour la migration, choix techniques proposés à sa relecture.

---

## 2026-12-18 — Stack v1.2 : taskiq, LangGraph, OpenFGA, Claude Haiku 5.5

**Décision** (CDC v1.2, §5.1, §5.7 à §5.9, §6.1.3) :
- **taskiq** remplace Celery pour les tâches et la planification du batch du soir (broker Redis,
  `taskiq-redis`, intégration `taskiq-fastapi`).
- **LangGraph** orchestre la couche 2 : un graphe d'états explicite (droits et quota → appels
  d'outils → contrôle des chiffres → réponse), checkpointer MongoDB, mémoire LangMem.
- **OpenFGA** gère l'autorisation fine (ReBAC), la hiérarchie multi-tenant (organisation mère →
  organisations → équipes → utilisateurs) et les droits liés aux abonnements (plan → fonctionnalités,
  expiration par condition). Quotas comptés dans Redis, paiement chez un prestataire externe.
- **LLM : Claude Haiku 5.5** (`claude-haiku-5-5`) en v1, choisi par configuration dans LangGraph ;
  migration prévue vers un modèle open source auto-hébergé (vLLM) quand l'hébergement sera finançable.

**Raison** :
- taskiq est async natif, comme FastAPI, et réutilise Redis déjà présent dans la stack.
- LangGraph convient à un agent unique aux étapes connues, mieux qu'une délégation libre entre agents.
- OpenFGA couvre dans un même modèle les rôles, la hiérarchie des tenants et l'accès par plan.
- Claude Haiku 5.5 : 0,10 $ / 0,50 $ par million de tokens (entrée / sortie, prompts ≤ 100K),
  soit environ 0,1 à 0,3 centime de dollar par message (estimation, à mesurer en bêta).

**Conséquences** :
- Versions de référence (PyPI, 18/12/2026) : taskiq 0.13.0, taskiq-redis 1.2.4, langgraph 1.3.5,
  langchain-anthropic 1.9.1, openfga-sdk 0.11.0. langgraph exige Python ≥ 3.11.
- Risques suivis : taskiq encore en 0.x ; LangMem sans nouvelle version depuis octobre 2025
  (repli : store natif de LangGraph) ; dépendance au fournisseur du LLM.
- Banc d'évaluation du Conseiller à construire en phase 3 : il conditionne toute migration de modèle.
- Serveur OpenFGA (avec PostgreSQL) à ajouter au docker-compose ; modèle d'autorisation versionné
  et testé en CI.

**Décideurs** : Nick (18/12/2026).

---

## 2026-12-18 — Agents en deux couches, Prédicteur réorienté vers la volatilité

**Décision** : le Hierarchical Process CrewAI (un Manager qui délègue à 4 sous-agents) est
abandonné en v1. Le système passe à deux couches (CDC v1.2, §4.3) :
- **Couche 1, batch du soir sans LLM** : Collecteur → Prédicteur → Risk Manager → Sentiment,
  modules Python enchaînés par le planificateur taskiq après le BOC, puis événement Redis « données prêtes ».
- **Couche 2, un seul Conseiller LLM avec outils** en lecture seule (`scores_risque`,
  `fiche_titre`, `obligations`, `dividendes`, `avis`, `recherche_docs`, `profil_utilisateur`).
  Le LLM ne calcule aucun chiffre : il cite uniquement les résultats des outils.

Le **Prédicteur** ne prédit plus le cours : il prévoit la volatilité (volatilité réalisée,
GARCH(1,1)) et des fourchettes par quantiles, évaluées sur leur calibration. Le critère
« RMSE < 5 % sur J+1 » est abandonné.

**Raison** :
- Spike ML du 03/08/2026 : au pas journalier, aucun gain face à la marche aléatoire (skill −0,022) ;
  la marche aléatoire atteint déjà « RMSE < 5 % » sur 44/47 titres.
- BRVMetrics est arrivé au même constat et a retiré sa projection ARIMA.
- Un seul LLM à outils est plus rapide (premier token < 1 s visé), moins cher et plus simple à
  déboguer qu'une hiérarchie d'agents ; le code actuel est déjà un pipeline batch.

**Conséquences** :
- CDC v1.2 : §1.2, §1.3, §2.2, §2.3 (F03-04), §2.5, §4.1, §4.3, §5.1, §5.6, §7.1, §8, §9 mis à jour.
- CrewAI retiré des dépendances prévues ; LangGraph retenu pour orchestrer la couche 2 (voir
  l'entrée « Stack v1.2 »).
- Re-test d'une prédiction directionnelle possible plus tard (horizon hebdo/mensuel, données
  exogènes, titres liquides).

**Décideurs** : Tech Lead (validé par Nick le 18/12/2026).

---

## 2026-12-18 — CDC v1.2 : nouvelle source publique et enseignements de BRVMetrics

**Décision** : le backfill bascule sur le dépôt public **`harzat/brvm-data-public`** (qui
alimente BRVMetrics) et le projet reprend plusieurs principes publiés par BRVMetrics
(méthodologie v1.22) : score de fiabilité des données par titre, liquidité en valeur absolue,
note des comptes sectorielle, garde-fous de signal, méthodologie et état des données publics.

**Raison** :
- L'ancien dépôt de backfill (`Fredysessie/brvm-data-public`) répondait HTTP 404 le 18/12/2026
  depuis l'environnement d'analyse (à confirmer en local).
- Le nouveau dépôt, vérifié le 18/12/2026, est à jour au 17/12 et structuré : 48 CSV d'actions,
  18 CSV d'indices, fondamentaux (flottant 47/48), 328 dividendes, 7 494 avis BRVM, suspensions.
- Défauts constatés, à corriger à l'ingestion : « Plus bas » et « Ouverture » inversés depuis
  2019 sur 80 523 lignes (confirmé contre la page officielle BRVM du 26/11/2026 : 46/46) — les
  lignes concernées ont une variation écrite avec un point décimal ; fractionnement SONATEL
  10 pour 1 du 26/10/2026 non ajusté.

**Conséquences** :
- `backfill.py` et `indices.py` à migrer ; nouveaux ingesteurs : fondamentaux, dividendes,
  avis (`corporate_events`), statut de cotation ; collection `data_quality`.
- Safety Score v1 : liquidité composite + flottant complet, renormalisation des poids,
  exclusion des titres suspendus, seuil « lecture incomplète » sous une fiabilité de 45.
- Le BOC reste la source qui fait foi. Toute offre payante exige des accords de licence
  BRVM et SikaFinance ; aucune reprise du code ou des textes de BRVMetrics.

**Décideurs** : Tech Lead (validé par Nick le 18/12/2026).

---

## 2026-08-19 — Safety Score v0 : approximations assumées

**Décision** : le Safety Score v0 (Risk Manager, `apps/agents`) est calculé sur 6 métriques
depuis `ohlcv_daily` + `indices_daily`, avec des approximations documentées plutôt que
d'attendre toutes les données idéales.

**Approximations** :
- **Liquidité** : valeur échangée médiane (volume × cours) au lieu de « volume / flottant »
  (§2.2.3) — le flottant n'est disponible que pour 31/47 titres.
- **Beta** : contre le BRVM Composite (BRVMC), pas le BRVM-30 (profondeur 1998 vs 2023).
- **Sentiment** (5 % au CDC) : différé (Agent Sentiment non construit) → pondérations
  renormalisées sur les 6 métriques.
- **Score transverse** (rang percentile) : le Safety Score est relatif au marché, pas absolu.

**Conséquences** :
- Un vrai score exploitable tout de suite (banques en tête, petits industriels en bas —
  cohérent avec l'intuition marché).
- À affiner : liquidité flottant-based quand les 47 flottants seront complets ; beta BRVM-30
  quand l'historique le permettra ; brancher le sentiment. Stocké dans `risk_scores`.

**Décideurs** : Tech Lead.

---

## 2026-08-03 — Historique OHLCV dans une collection dédiée `ohlcv_daily`

**Décision** : le backfill historique (dépôt public `brvm-data-public`, 1998→présent) est
stocké dans une collection MongoDB **`ohlcv_daily`**, distincte de `market_data` (bulletin
BOC quotidien). Modèle `DailyBar` (open/high/low/close/volume). Chaque barre porte la
référence de lignage vers le CSV source archivé dans MinIO (`github/{TICKER}.daily.csv`).

**Raison** : les deux sources ont des formes et des rôles différents :
- `market_data` (BOC) : bulletin officiel du jour — riche (valeur transigée, variation,
  cours de référence), fait foi, mais sans plus-haut / plus-bas.
- `ohlcv_daily` (GitHub) : série temporelle longue pour l'analyse — vrai OHLCV, mais sans
  valeur transigée. Fiabilité H/L : réelle depuis ~2014, synthétique avant.

Les mélanger dans une seule collection produirait des documents hétérogènes. Deux
collections = deux usages clairs.

**Conséquences** :
- L'analyse (Safety Score, volatilité, rendements) s'appuie sur `ohlcv_daily` (profondeur
  1998→présent) ; `market_data` reste la référence du bulletin quotidien.
- Sur la période de recouvrement (2018→présent), les deux coexistent : à arbitrer plus tard
  si un besoin de série unique émerge (précédence BOC).
- Clé (ticker, date) unique par collection ; ré-ingestion idempotente.
- Le nom de société n'est PAS répété sur chaque barre : il vit dans un référentiel
  `instruments` (ticker → nom, enrichi plus tard : secteur, pays, flottant), à joindre au
  besoin. Garde `ohlcv_daily` léger.

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Retrait de Kafka en v1

**Décision** : Apache Kafka est retiré du périmètre v1. La communication entre ingestion
et agents passe par des mécanismes simples — base de données + tâches planifiées (cron),
cache Redis pour le temps réel — sans message broker.

**Raison** : le débit réel mesuré est de **1,05 event/s** (316 instruments rafraîchis
toutes les 5 min), contre une cible CDC (§3.1) de > 10 000 events/s — surdimensionnement
d'un facteur ~9 500. La source de référence (BOC) est par ailleurs un **fichier
quotidien**, pas un flux : l'architecture réelle est un batch journalier + poll HTML
léger. Kafka (cluster, exploitation, compétence) coûte cher pour un débit que gère une
simple table Postgres avec un cron.

**Alternatives considérées** :
- Conserver Kafka (CDC initial) : rejeté, coût opérationnel injustifié vu le débit.
- Redis Streams / NATS : non retenus en v1, même surdimensionnement pour le besoin.

**Conséquences** :
- Allège la Phase 1 (6 sem.) et le poste DevOps (3 mois-homme, §9.4).
- Supprime les 7 topics du §4.2 : remplacés par tables + cron + Redis pub/sub.
- **Réversible** (« pour l'instant ») : réintroduire Kafka si un besoin réel de replay
  ou de multi-consommateurs émerge (montée en charge M18+, §3.2).
- CDC à mettre à jour en conséquence (§3.1, §4.1, §4.2, §9.4).

**Décideurs** : PO + Tech Lead.

---

## 2026-07-21 — Architecture à trois sources de données de marché

**Décision** : le pipeline de données actions repose sur trois sources indépendantes
qui se recoupent, chacune avec un rôle défini :
- **BOC (PDF officiel)** — source de référence, opposable, sert de vérité terrain.
- **Dépôt GitHub `Fredysessie/brvm-data-public`** — backfill historique 1998→2018,
  que le BOC ne couvre pas (archive BOC limitée à 2018).
- **Sika Finance (API JSON `POST /api/general/GetHistos`)** — complément OHLC
  (haut/bas, absents du BOC) et source de secours, historique depuis 2007.

**Alternatives considérées** :
- Source unique (BOC seul) : rejetée. Archive limitée à 2018, et pas de haut/bas.
  Une seule source = aucun moyen de détecter ses propres anomalies.
- `african-markets.com` : rejetée (voir bloc dédié — opt-out IA).
- Agrégateurs internationaux (Twelve Data, Yahoo, EODHD) : rejetés, ne couvrent
  pas réellement la BRVM (vérifié : 0 donnée exploitable).

**Conséquences** :
- Le croisement des trois sources sur la période 2018→présent fournit le contrôle
  qualité : concordance vérifiée à 147/147 (7 titres × 21 séances) entre GitHub et BOC.
- Profondeur utile différenciée : **clôtures fiables depuis 1998**, **vrais haut/bas
  seulement depuis ~2014** (avant, O=H=L=C synthétiques). À écrire dans la révision
  de F01-02.
- GitHub et Sika sont des sources tierces non officielles, sans garantie de stabilité :
  acceptables pour un backfill ponctuel, à ne pas mettre en dépendance de production
  critique. La question de la **licence de rediffusion commerciale** reste ouverte
  (parquée par le PO, à traiter avant commercialisation).

**Décideurs** : Tech Lead, sur données du spike (`docs/spikes/RAPPORT_SPIKE.md`).

---

## 2026-07-21 — Flottant par société : fiches sociétés officielles BRVM

**Décision** : le flottant (free float) et le nombre d'actions de chaque société sont
sourcés depuis les fiches sociétés officielles de la BRVM
(`brvm.org/fr/emetteurs/societes-cotees/{slug}`).

**Raison** : la capitalisation flottante est requise par le Safety Score (§2.2.3,
métrique liquidité, pondération 15 %) et n'est **pas** dans les lignes de cotation du
BOC (cap. globale marché uniquement). La fiche société officielle donne nombre
d'actions, flottant en %, capital social et actionnariat — vérifié sur AGL/SDSC
(54 435 300 actions, flottant 25,01 %).

**Alternatives considérées** :
- `african-markets.com` (affiche la M.Cap par titre) : rejetée, opt-out IA.
- Calcul depuis cap. globale : impossible, la cap. par titre n'est pas décomposée.

**Conséquences** :
- Donnée de référence **annuelle**, parfois datée (flottant AGL arrêté au 31/12/2022).
  Rafraîchissement annuel suffisant — le flottant bouge peu.
- 47 fiches à récolter et à rattacher au référentiel `instruments`.
- Capitalisation flottante = flottant % × nombre d'actions × cours (recalculée, pas stockée).

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Duration obligataire calculée en interne, pas sourcée

**Décision** : la duration des obligations est **calculée** à partir des champs du BOC,
et non recherchée auprès d'une source externe.

**Raison** : le BOC (pages obligations 4–8) publie taux de coupon, échéance, fréquence
(A/S/T), montant du coupon, prochaine date de détachement, valeur nominale, type
d'amortissement, cours et coupon couru. C'est suffisant pour reconstruire l'échéancier
de flux et calculer la duration. (Corrige le spike n°1 qui la déclarait « absente ».)

**Conséquences** :
- Travail restant : décoder les codes d'amortissement (`AC` / `ACD`) pour bâtir
  l'échéancier exact.
- La **notation** reste, elle, une dépendance externe partielle : Bloomfield/WARA ne
  couvrent que 28 émetteurs sur 45, et **les obligations souveraines (le gros du
  marché) ne sont pas notées** — pour elles, rating pays (Moody's/S&P/Fitch), source
  distincte. Le Safety Score obligataire aura donc deux régimes de notation.
- Le référentiel obligataire doit être filtré par date d'échéance (des titres échus
  depuis 2017 restent listés dans le BOC).

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Écartement de african-markets.com comme source

**Décision** : `african-markets.com` n'est pas utilisé comme source de données, malgré
un contenu exploitable (M.Cap par titre, dividendes, rapports).

**Raison** : son `robots.txt` déclare une opposition explicite et lisible par machine
à l'usage IA — `Content-Signal: ai-train=no`, `Disallow: /` pour ClaudeBot/GPTBot/
CCBot/Google-Extended, et une réserve de droits au titre de l'article 4 de la directive
UE 2019/790 (opt-out fouille de textes et données). Alimenter une plateforme d'analyse
IA avec cette source irait contre une volonté déclarée.

**Conséquences** : les données que ce site apportait (flottant/M.Cap) sont sourcées
ailleurs — fiches sociétés officielles BRVM (voir bloc dédié).

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Source de référence des données de marché : Bulletin Officiel de la Cote (PDF)

**Décision** : le Bulletin Officiel de la Cote (BOC), PDF quotidien publié par la BRVM
à l'URL prédictible `https://www.brvm.org/sites/default/files/boc_YYYYMMDD_2.pdf`,
est la source de référence pour toutes les données de cotation actions.
La page HTML `/fr/cours-actions/0` reste utilisée, mais **uniquement** pour le
rafraîchissement intra-séance, jamais comme source de vérité.

**Alternatives considérées** :
- Page HTML `/fr/cours-actions/0` comme source primaire : rejetée. Ses champs dérivés
  contredisent ses propres champs bruts — **17 lignes cohérentes sur 47** (ex. CBIBF
  affiché à −4,55 % alors que ses cours donnent −0,94 %). Cause probable : cache partiel
  côté BRVM. Le BOC, lui, est à **1 033 / 1 033** sur le même contrôle.
- Sika Finance comme source primaire : rejetée, URLs sondées en 404, pas de point
  d'entrée stable identifié.
- Achat de flux auprès d'une SGI : non exploré à ce stade, coût inconnu. À rouvrir si
  le besoin temps réel devient contractuel (plan Enterprise).

**Conséquences** :
- Le pipeline principal est un **batch quotidien**, pas un flux temps réel.
- Le BOC apporte des champs absents de la page HTML : valeur transigée, variation
  annuelle, dividende (montant + date), rendement net, PER, code secteur, indices,
  carnet d'ordres. Gisement à exploiter pour le scoring de risque et de liquidité.
- Dépendance à la stabilité de mise en page du PDF. Vérifiée sur 2018→2026, mais
  toute dérive future casse l'extracteur : prévoir un test de non-régression sur
  un BOC de référence figé.

**Décideurs** : Tech Lead, sur données du spike (`docs/spikes/RAPPORT_SPIKE.md`).

---

## 2026-07-21 — Aucun champ dérivé publié n'est stocké tel quel

**Décision** : le pipeline ne persiste que les champs bruts (cours, volumes, dates).
Toute grandeur dérivée — variation jour, variation annuelle, rendement — est
**recalculée** à partir des champs bruts stockés.

**Raison** : la page HTML BRVM publie des variations arithmétiquement incompatibles
avec les cours de la même page (30 lignes sur 47 en écart). Stocker un dérivé publié,
c'est importer silencieusement l'erreur de la source dans les jeux d'entraînement ML,
sans aucun moyen de la détecter en aval.

**Implémentation** :
- Les champs dérivés de la source sont conservés à part, en **colonne de contrôle**
  uniquement, jamais servis à l'utilisateur ni consommés par les modèles.
- Règle de validation (rattachée à F01-04) : si
  `|variation_publiée − variation_recalculée| > 0,02 pt`, la ligne est marquée
  suspecte et une alerte d'ingestion est levée.

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Parsing du BOC par coordonnées, pas par expression régulière sur le texte

**Décision** : l'extraction des tables du BOC segmente les colonnes sur les
**coordonnées x des mots** (`pdfplumber.extract_words`), avec un seuil de rupture
de colonne à 5 pt.

**Raison** : le BOC utilise l'espace à la fois comme séparateur de milliers (`15 930`)
et comme séparateur de colonnes. Un parsing textuel est donc structurellement ambigu
et produit des valeurs fausses **silencieusement** : la première implémentation par
regex a fusionné `15 930 15 930` en `1593015930` sans lever d'erreur. Les coordonnées
lèvent l'ambiguïté sans heuristique : écart intra-nombre ≈ 2 pt, écart inter-colonnes
≈ 10 pt.

**Implémentation** : `apps/scraper/brvm_scraper/boc.py`, fonctions `_group_cells()` et
`_parse_row()`. Constante `COLUMN_GAP_PT = 5.0` (`config.py`).

**Conséquences** :
- Le seuil de 5 pt est calibré sur la mise en page 2026. À re-vérifier si le format
  du BOC évolue.
- Un contrôle de cohérence arithmétique doit rester en sortie d'extracteur : c'est
  lui qui a révélé le bug de fusion, pas l'absence d'exception.

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Détection des ajustements de capital sans source externe

**Décision** : les ruptures de continuité de cours (`cours_precedent(J) ≠ clôture(J−1)`)
sont expliquées à partir du champ dividende du BOC lui-même, sans recours à un
fournisseur externe.

**Raison** : sur l'extraction de contrôle (22 séances, 986 transitions), les
**4 seules discontinuités** correspondent toutes à un détachement de dividende,
vérifié au chiffre près — TTLS : `4 110 − 176,65 = 3 935` (ex-date 16/07) ;
ETIT : `37 − 0,92 = 36` (ex-date 30/06). Le BOC porte le montant et la date du
dividende sur la même ligne que la cotation.

**Implémentation** (rattachée à F01-07) : toute rupture de continuité doit être
expliquée par un dividende connu à cette date. Sinon, elle est signalée comme anomalie
et bloque l'ingestion de la ligne.

**Conséquences** :
- F01-07 ne nécessite pas de source externe payante.
- Ne couvre que les détachements de dividende. Les splits et augmentations de capital
  restent à traiter — non observés sur la fenêtre de 22 séances, donc non validés.

**Décideurs** : Tech Lead.

---

## 2026-07-21 — Respect du Crawl-delay et cache disque des BOC

**Décision** : tout accès à `brvm.org` respecte le `Crawl-delay: 10` déclaré dans
`robots.txt`. Les PDF téléchargés sont mis en cache sur disque et jamais re-téléchargés.

**Raison** : contrainte déclarée par la source, et le respecter ne coûte rien —
le backfill complet de l'historique tient en ~5,6 h de machine en une seule passe,
et la mise à jour quotidienne en 10 s. Aucun chemin utile n'est interdit par
`robots.txt`.

**Implémentation** : `apps/scraper/brvm_scraper/boc.py`, constante
`CRAWL_DELAY_SECONDS = 10` (`config.py`), cache dans `data/boc_cache/`.

**Conséquences** : le débit d'ingestion est plafonné par construction. Sans effet sur
le besoin réel (1,05 event/s mesuré), mais interdit tout scraping agressif en cas
d'évolution du besoin — ce qui est voulu.

**Décideurs** : Tech Lead.

---
