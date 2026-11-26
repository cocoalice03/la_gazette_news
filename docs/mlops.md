# MLOps : les thèmes du jour

Chaque matin, le pipeline prend les articles propres des dernières 24 h, les transforme en vecteurs, les regroupe par sujet et donne un nom à chaque groupe. Chaque exécution est un **run tracé** : on sait avec quelles données, quel modèle, quels paramètres il a tourné, ce qu'il a mesuré et ce qu'il a produit. C'est ce qui fait de ce script un composant MLOps.

## La chaîne

```
articles_propres (24 h) ──► vecteurs (cache) ──► groupes + bruit ──► thèmes nommés (en base)
                              SentenceTransformers      BERTopic : UMAP → HDBSCAN → c-TF-IDF
                       └────────────────────── un run MLflow, de bout en bout ──────────────────┘
```

| Étape | Code | Ce qui se passe |
|---|---|---|
| Lire | `depot_themes.py` | Les articles propres du TD 4 publiés dans la fenêtre (`published_at`), triés par `id` (ordre stable, donc résultat reproductible) |
| Vectoriser | `embeddings.py` | Titre + extrait deviennent un vecteur de 384 nombres. Un article déjà vectorisé est relu dans la table `embeddings` |
| Regrouper et nommer | `themes.py` | BERTopic réduit les vecteurs (UMAP), forme les groupes (HDBSCAN) et nomme chaque groupe par ses mots les plus discriminants (c-TF-IDF) |
| Tracer et enregistrer | `regroupement.py`, `suivi.py` | Un run MLflow, puis `runs`, `themes` et `articles_themes` en base, sous le même `run_id` |

## Le choix, et ce qu'on a écarté

Comme prévu au cadrage (section 5.4) : **SentenceTransformers + BERTopic, tracé dans MLflow**. Un seul modèle, un seul algorithme, des paramètres dans un fichier, pas de fine-tuning.

| Famille (TD 5) | Outil | Retenu ? | Pourquoi |
|---|---|---|---|
| 1. « On donne le nombre » | K-Means | Non | Le nombre de sujets change chaque jour, et chaque article est forcé dans un groupe, même un fait divers isolé |
| 2. « Elle le trouve seule » | HDBSCAN seul | Non | Bons groupes, mais il faut coder le nommage à côté |
| 3. « Toute la chaîne » | **BERTopic** | **Oui** | HDBSCAN à l'intérieur (nombre de thèmes trouvé seul, bruit accepté) et nommage par mots-clés intégré, sans LLM |
| Hors sujet | Résumé par LLM | Non | Interdit par le cahier des charges, et payant |

Le modèle d'embedding est `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` : multilingue (il comprend le français, contrairement à `all-MiniLM-L6-v2`), léger (384 dimensions) et rapide sur CPU. Les vecteurs sont calculés par nous, puis passés à BERTopic : BERTopic ne recalcule rien.

## Les paramètres

Tous dans [`config/clustering.yaml`](../config/clustering.yaml), aucun dans le code. Un paramètre manquant ou inconnu fait échouer le run.

| Paramètre | Valeur | Effet |
|---|---|---|
| `fenetre_heures` | 24 | Articles publiés dans les 24 dernières heures |
| `minimum_articles` | 30 | En dessous, pas de run (statut `trop_peu`) |
| `embeddings.modele` | paraphrase-multilingual-MiniLM-L12-v2 | Le modèle de vecteurs ; il sert aussi de clé au cache |
| `embeddings.revision` | null | Commit Hugging Face du modèle. **À figer** pour une reproductibilité totale |
| `umap.n_neighbors` | 15 | Petit : thèmes précis ; grand : thèmes larges |
| `umap.n_components` | 5 | Dimensions gardées avant le regroupement |
| `umap.graine` | 42 | Graine aléatoire : mêmes données + même graine = mêmes thèmes |
| `hdbscan.taille_min_theme` | 5 | Un thème réunit au moins 5 articles |
| `hdbscan.echantillons_min` | 3 | Plus grand = plus prudent, plus d'articles en bruit |
| `hdbscan.selection` | eom | `eom` : thèmes de tailles variées ; `leaf` : plus petits et plus nombreux |
| `nommage.nb_mots_cles` | 8 | Mots-clés gardés par thème |
| `nommage.nb_mots_nom` | 3 | Mots-clés repris dans le nom (« tempête · austen · vents ») |
| `nommage.ngram_max` | 2 | Compte aussi les paires de mots (« pouvoir achat ») |

Les mots vides (le, la, selon, jeudi, direct...) sont dans `src/gazette/mots_vides.py`.

## Ce qu'un run trace

| Quoi | Dans MLflow | En base |
|---|---|---|
| **Données** | paramètres `donnees.debut`, `donnees.fin`, `donnees.nb_articles`, `donnees.empreinte` (hash des articles et de leur texte) | `runs.fenetre_debut`, `fenetre_fin`, `nb_articles`, `empreinte_entree` |
| **Modèle** | étiquettes `modele.nom`, `modele.version` (version de sentence-transformers et révision), `algorithme` | `runs.modele` |
| **Paramètres** | tous ceux du fichier (`umap.graine`, `hdbscan.taille_min_theme`...), plus une copie du fichier en artefact | `runs.parametres` |
| **Métriques** | `nb_themes`, `taille_mediane`, `taille_max`, `part_bruit`, `silhouette`, `embeddings_calcules`, `embeddings_reutilises`, `duree_s` | `runs.metriques` |
| **Artefacts** | `themes.json` (nom, mots-clés, taille, 3 titres d'exemple), `affectations.csv` (article → thème), `config/clustering.yaml` | `themes`, `articles_themes` |

La **silhouette** va de -1 à 1 : proche de 1, les articles sont bien plus proches de leur thème que des autres. Elle est calculée sur les articles classés, avec la distance cosinus. La **part de bruit** est la part d'articles qu'aucun thème n'a pris.

Le run est lancé par le pipeline (étiquette `lance_par` = `themes_du_jour`), pas à la main. Si le regroupement ou l'écriture en base échoue, le run est marqué `FAILED` dans MLflow et rien n'est écrit en base.

## Où lire les runs

| Pour | Où |
|---|---|
| Tous les runs, comparer paramètres et métriques | MLflow, http://localhost:5001, expérience `themes-du-jour` |
| Les thèmes du jour et le run qui les a produits | `bin/themes --afficher`, ou la vue SQL `themes_du_jour` |
| Les articles d'un thème | table `articles_themes` (voir requêtes ci-dessous) |
| Les journaux d'un run | Airflow, http://localhost:8080, DAG `themes_du_jour`, tâche `regrouper` |

```sql
-- quel run a produit les thèmes en base ?
SELECT DISTINCT run_id, fenetre_debut, fenetre_fin FROM themes_du_jour;

-- les thèmes du jour
SELECT numero, nom, taille, mots_cles FROM themes_du_jour ORDER BY taille DESC;

-- les articles d'un thème du jour
SELECT t.nom, a.source_id, a.title, a.url
FROM articles_themes x
JOIN themes t ON t.id = x.theme_id
JOIN articles_propres a ON a.id = x.article_id
WHERE x.run_id = (SELECT run_id FROM themes_du_jour LIMIT 1)
ORDER BY t.numero;

-- l'évolution des métriques, run après run
SELECT run_id, fenetre_fin, metriques->>'nb_themes' AS themes,
       metriques->>'part_bruit' AS bruit, metriques->>'silhouette' AS silhouette
FROM runs ORDER BY fenetre_fin DESC;
```

## Lancement et reproductibilité

- **Automatique** : le DAG `themes_du_jour` tourne chaque jour à **6 h** (heure de Paris), avant l'édition de 7 h. Le nettoyage du TD 4 doit tourner dans le DAG `collecte_flux`, juste après chaque collecte : le passage de 5 h 30 se termine au plus tard à 5 h 55, donc à 6 h les articles propres de la nuit sont en base. La tâche `verifier` passe au rouge s'il n'y a eu aucun thème.
- **À la main** : `bin/themes` lance un run tout de suite.
- **Rejouer un jour passé** : `bin/themes --fin 2026-10-23T06:00:00+02:00`. Mêmes articles, même fichier de paramètres, même révision du modèle : mêmes thèmes. Le paramètre `donnees.empreinte` permet de vérifier que les données sont identiques.
- Le modèle est téléchargé au premier run (environ 470 Mo) et gardé dans le volume Docker `modeles-hf`.

## Ce que le regroupement lit du TD 4

La table `articles_propres` (migration `003`, TD 4). Le regroupement n'utilise que cinq colonnes, renommées dans la requête de `depot_themes.py` :

| Colonne du TD 4 | Nom dans le code du TD 5 | Rôle ici |
|---|---|---|
| `id` | `id` | Clé du cache (`embeddings`) et des affectations (`articles_themes`) |
| `source_id` | `source` | Affichée dans les exemples de chaque thème |
| `title` | `titre` | Vectorisé |
| `summary` | `resume` | Vectorisé après le titre (la règle R04 garantit au moins 80 caractères) |
| `published_at` | `publie_le` | Sélection de la fenêtre de 24 h |

Les articles rejetés (table `rejets`) ne sont jamais regroupés. La migration du TD 5 est `005_themes` (la `004` est `rejets`, du TD 4). Le cache des vecteurs suit la rétention du TD 4 : quand un article propre est purgé, son vecteur est supprimé.

## Étape 1 du TD 5 : les trois familles sur un vrai jeu d'articles

À remplir avec la sortie de `bin/themes-comparer` (K-Means, HDBSCAN seul et BERTopic sur la même fenêtre).

| Approche | Thèmes | Taille médiane | Bruit | Silhouette |
|---|---|---|---|---|
| 1. K-Means (k=12) | | | | |
| 2. HDBSCAN seul | | | | |
| 3. BERTopic | | | | |

Ce qu'on en retient : _à compléter_.

## Les thèmes du jour

À remplir avec `bin/themes --afficher`.

- Date : _à compléter_
- Run : `run_id` _à compléter_ (lien MLflow : http://localhost:5001)
- Fenêtre : _à compléter_, _N_ articles

| n° | Nom | Taille | Mots-clés |
|---|---|---|---|
| | | | |

## Relecture de deux journées (pour le TD 6)

Pour chaque journée : ce qui est bon, ce qui est absurde, et une hypothèse sur pourquoi.

### Journée 1 : _date_, run _run_id_

- Bon :
- Absurde :
- Hypothèse :

### Journée 2 : _date_, run _run_id_

- Bon :
- Absurde :
- Hypothèse :
