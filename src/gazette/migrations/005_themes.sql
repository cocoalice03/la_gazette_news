-- TD 5 : vecteurs en cache, runs de regroupement, thèmes et affectations.
-- S'appuie sur articles_propres (003, TD 4).

-- Cache des vecteurs : un article n'est vectorisé qu'une fois par modèle,
-- sauf si son texte change (empreinte_texte différente). Quand un article propre est
-- purgé (rétention de 30 jours), son vecteur part avec lui.
CREATE TABLE embeddings (
    article_id       text NOT NULL REFERENCES articles_propres (id) ON DELETE CASCADE,
    modele           text NOT NULL,
    empreinte_texte  text NOT NULL,
    vecteur          real[] NOT NULL,
    calcule_le       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (article_id, modele)
);

-- Un run de regroupement. run_id est l'identifiant du run MLflow :
-- il relie les thèmes en base à leur run tracé (paramètres, métriques, artefacts).
CREATE TABLE runs (
    run_id            text PRIMARY KEY,
    lance_le          timestamptz NOT NULL DEFAULT now(),
    fenetre_debut     timestamptz NOT NULL,
    fenetre_fin       timestamptz NOT NULL,
    nb_articles       integer NOT NULL CHECK (nb_articles >= 0),
    empreinte_entree  text NOT NULL,
    modele            text NOT NULL,
    parametres        jsonb NOT NULL,
    metriques         jsonb NOT NULL
);

CREATE TABLE themes (
    id         bigserial PRIMARY KEY,
    run_id     text NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    numero     integer NOT NULL CHECK (numero >= 0),
    nom        text NOT NULL,
    mots_cles  text[] NOT NULL,
    taille     integer NOT NULL CHECK (taille > 0),
    UNIQUE (run_id, numero)
);

-- Chaque article de la fenêtre, avec son thème. theme_id NULL : article isolé (bruit).
-- Pas de clé étrangère vers articles_propres : l'historique d'un run reste lisible
-- après la purge des articles. Traçabilité : article_id = articles_propres.id, puis
-- brut_id vers l'item brut et source_id vers la source.
CREATE TABLE articles_themes (
    run_id      text NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    article_id  text NOT NULL,
    theme_id    bigint REFERENCES themes (id) ON DELETE CASCADE,
    PRIMARY KEY (run_id, article_id)
);

CREATE INDEX articles_themes_theme ON articles_themes (theme_id);

-- Les thèmes du jour : ceux du run le plus récent. Répond à
-- « quel run a produit les thèmes en base ? » (colonne run_id).
CREATE VIEW themes_du_jour AS
SELECT t.run_id, t.numero, t.nom, t.mots_cles, t.taille, r.fenetre_debut, r.fenetre_fin
FROM themes t
JOIN runs r USING (run_id)
WHERE t.run_id = (
    SELECT run_id FROM runs ORDER BY fenetre_fin DESC, lance_le DESC LIMIT 1
);
