# Dictionnaire de données

Début du dictionnaire, posé au TD 3 avec la collecte. Il s'enrichit au TD 4 (`articles_propres`) et au TD 5 (les thèmes, voir la fin du document).

## Périmètre

On ne garde que le titre, un extrait, le lien, les dates et la rubrique d'un article. Jamais le texte intégral, les images, les commentaires ni l'auteur (donnée personnelle). Ce bornage est appliqué dès la collecte, y compris dans le `payload`.

## `articles_bruts/` : les items tels que reçus

Un fichier JSON par item : `data/articles_bruts/<source>/<id>.json`, où `<source>` est le nom de la source en minuscules sans accents (`le-monde`, `ouest-france`). Le dossier passera dans un bucket MinIO du même nom quand l'infrastructure de production arrivera.

| Champ | Type | Description |
|---|---|---|
| `id` | texte (32 car. hexadécimaux) | 32 premiers caractères du SHA-256 de `source` + `lien`. Clé naturelle de l'item : il ne s'écrit qu'une fois |
| `source` | texte | Nom de la source, tel que dans `sources.csv` |
| `lien` | texte (URL) | Lien de l'article. Un item sans lien est ignoré |
| `titre` | texte ou null | Titre, entités HTML décodées et espaces réduits. Null si absent du flux |
| `resume` | texte ou null | Description ou résumé du flux, sans balises HTML, tronqué à 300 caractères sur une fin de mot |
| `publie_le` | date ISO 8601 UTC ou null | `pubDate` (RSS) ou `published`, à défaut `updated` (Atom). Null si absente |
| `recupere_le` | date ISO 8601 UTC | Début du passage de collecte qui a écrit l'item |
| `rubrique` | texte ou null | Première catégorie du flux, à défaut premier segment du chemin du lien (`/environnement/climat/...` donne `environnement`) |
| `payload` | objet JSON | Entrée du flux telle que lue par feedparser, moins les champs exclus ci-dessous et les dates déjà converties (`*_parsed`) |

Champs retirés du `payload` : `author`, `author_detail`, `authors`, `contributors`, `publisher`, `publisher_detail` (personnes), `content` (texte intégral), `media_content`, `media_thumbnail`, `media_credit`, `credit`, `enclosures`, `image` et les liens `rel="enclosure"` (images), `comments`, `wfw_commentrss`, `slash_comments` (commentaires).

Un item sans titre ou sans date est gardé : c'est au nettoyage (TD 4) de décider s'il entre dans `articles_propres`.

## Table `sources`

Migration `src/gazette/migrations/001_sources.sql`. Une ligne par source de `sources.csv`, synchronisée au début de chaque passage. La synchronisation met à jour `type` et `url_flux` sans toucher à l'état de collecte.

| Colonne | Type | Description |
|---|---|---|
| `nom` | text, clé primaire | Nom de la source |
| `type` | text | `PQR` ou `PQN` |
| `url_flux` | text | URL du flux RSS ou Atom (colonne `acces` de `sources.csv`) |
| `actif` | boolean | Faux quand la source est en sommeil : elle n'est plus interrogée |
| `derniere_reussite` | timestamptz | Dernier passage réussi (200 ou 304) |
| `echecs_consecutifs` | integer | Remis à 0 à chaque réussite. À 3, la source passe en sommeil |
| `etag` | text | ETag de la dernière réponse 200, renvoyé en `If-None-Match` |
| `last_modified` | text | Last-Modified de la dernière réponse 200, renvoyé en `If-Modified-Since` |
| `derniere_erreur` | text | Message du dernier échec (`HTTP 403`, `ConnectError : ...`, `flux illisible : ...`) |
| `en_sommeil_depuis` | timestamptz | Date de mise en sommeil, null si active |

ETag et Last-Modified sont oubliés si l'URL du flux change dans `sources.csv`.

## Table `passages`

Migration `002_passages.sql`. Une ligne par source et par passage : c'est l'historique qui répond à « combien d'articles par source, et lesquelles ont dormi ? ».

| Colonne | Type | Description |
|---|---|---|
| `id` | bigserial | Identifiant |
| `source` | text | Référence `sources.nom` |
| `debut` | timestamptz | Début de la lecture de la source |
| `duree_ms` | integer | Durée, essais compris |
| `statut` | text | `ok` (200), `non_modifie` (304) ou `echec` |
| `code_http` | integer | Dernier code HTTP reçu, null si aucune réponse |
| `recus` | integer | Entrées présentes dans le flux |
| `ecrits` | integer | Items nouveaux écrits dans `articles_bruts/` |
| `ignores` | integer | Entrées non écrites : déjà présentes ou sans lien |
| `erreur` | text | Motif de l'échec |

## Table `schema_migrations`

Versions appliquées (`001_sources`, `002_passages`...) et leur date. Une migration ne s'applique qu'une fois ; un verrou consultatif PostgreSQL empêche deux applications simultanées.

## Thèmes (TD 5)

Migration `005_themes.sql`. Le fonctionnement est décrit dans [mlops.md](mlops.md).

### Table `embeddings` : le cache des vecteurs

| Colonne | Type | Description |
|---|---|---|
| `article_id` | text | `articles_propres.id`. Le vecteur est supprimé avec l'article (rétention) |
| `modele` | text | Modèle d'embedding (avec sa révision si elle est figée). Changer de modèle revectorise tout |
| `empreinte_texte` | text | 16 premiers caractères du SHA-256 du texte vectorisé (titre + extrait). Si le texte change, l'article est revectorisé |
| `vecteur` | real[] | Vecteur normalisé (384 nombres pour le modèle actuel) |
| `calcule_le` | timestamptz | Date du calcul |

Clé primaire : (`article_id`, `modele`).

### Table `runs` : un run de regroupement

| Colonne | Type | Description |
|---|---|---|
| `run_id` | text, clé primaire | Identifiant du run MLflow : le même dans MLflow et en base |
| `lance_le` | timestamptz | Date d'enregistrement |
| `fenetre_debut`, `fenetre_fin` | timestamptz | Fenêtre des articles regroupés ]début, fin] |
| `nb_articles` | integer | Articles de la fenêtre |
| `empreinte_entree` | text | Hash des `id` et des textes des articles : mêmes données, même empreinte |
| `modele` | text | Modèle d'embedding |
| `parametres` | jsonb | Paramètres de `config/clustering.yaml`, à plat (`{"umap.graine": 42, ...}`) |
| `metriques` | jsonb | `nb_themes`, `taille_mediane`, `taille_max`, `part_bruit`, `silhouette`, `embeddings_calcules`, `embeddings_reutilises`, `duree_s` |

### Table `themes`

| Colonne | Type | Description |
|---|---|---|
| `id` | bigserial | Identifiant |
| `run_id` | text | Run qui a produit le thème |
| `numero` | integer | Numéro du thème dans le run (0 = le plus gros) |
| `nom` | text | Les 3 premiers mots-clés (« tempête · austen · vents ») |
| `mots_cles` | text[] | Mots les plus discriminants du thème (c-TF-IDF) |
| `taille` | integer | Nombre d'articles |

### Table `articles_themes`

| Colonne | Type | Description |
|---|---|---|
| `run_id` | text | Run |
| `article_id` | text | Article de la fenêtre |
| `theme_id` | bigint ou null | `themes.id`, null si l'article est isolé (bruit) |

Chaque article de la fenêtre a une ligne. Traçabilité : d'un thème, on remonte à ses articles propres (`articles_themes.article_id` = `articles_propres.id`), puis à l'item brut (`brut_id`), au passage de collecte (`passage_id`) et à la source (`source_id`).

### Vue `themes_du_jour`

Les thèmes du run le plus récent (`fenetre_fin` la plus tardive), avec son `run_id` et sa fenêtre.

## Requêtes utiles

```sql
-- articles écrits par source depuis le début
SELECT source, sum(ecrits) AS articles FROM passages GROUP BY source ORDER BY articles DESC;

-- sources en sommeil ou en difficulté
SELECT nom, actif, echecs_consecutifs, derniere_erreur, en_sommeil_depuis
FROM sources WHERE NOT actif OR echecs_consecutifs > 0;
```
# Contrat de données & Conformité

## 1. Schéma cible (`articles_propres`)
Seules les données autorisées à la réutilisation sont conservées :
- `id` (hash unique)
- `raw_id` (traçabilité vers l'item brut)
- `source_id` (nom du média)
- `title` (titre normalisé)
- `summary` (extrait court, max 300 char)
- `url` (lien d'origine)
- `published_at` (date UTC)

> **Conformité RGPD** : Aucune donnée personnelle, nom d'auteur ou commentaire d'utilisateur n'est stocké.

## 2. Politique de rétention
- **Données brutes (`articles_bruts`)** : Rétention de 90 jours, puis purge automatique.
- **Éditions / Gazette (`articles_propres`)** : Conservation de 30 jours en base active, puis archivage en stockage froid (JSON/Parquet compressé).

## 3. Normalisation des rubriques (Mapping)
Pour corriger la disparité observée entre sources (*Vox Politique*, *societe*, *etudiant*), un mapping unifié est appliqué :
- `societe`, `société`, `faits-divers` ➔ `societe`
- `vox-politique`, `politique` ➔ `politique`
- `tech-web`, `high-tech`, `pixels` ➔ `technologie`