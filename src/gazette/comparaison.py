"""Étape 1 du TD 5 : les trois familles de regroupement sur la même fenêtre d'articles.

  famille 1, « on donne le nombre »    : K-Means, k fixé à l'avance
  famille 2, « elle le trouve seule »  : HDBSCAN sur les vecteurs
  famille 3, « toute la chaîne »       : BERTopic (UMAP + HDBSCAN + c-TF-IDF), retenu

Affiche un tableau markdown à coller dans docs/mlops.md. Rien n'est écrit en base,
sauf les vecteurs dans le cache. Usage : bin/themes-comparer [--k 12]
"""

import argparse
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from gazette.embeddings import ArticlePropre, texte_article, vectoriser
from gazette.themes import BRUIT, Parametres, charger_parametres, metriques, regrouper


def comparer(
    articles: list[ArticlePropre], vecteurs: np.ndarray, params: Parametres, k: int
) -> list[tuple[str, list[int]]]:
    from hdbscan import HDBSCAN
    from sklearn.cluster import KMeans

    kmeans = KMeans(n_clusters=k, random_state=params.umap.graine, n_init=10)
    hdbscan = HDBSCAN(
        min_cluster_size=params.hdbscan.taille_min_theme,
        min_samples=params.hdbscan.echantillons_min,
        cluster_selection_method=params.hdbscan.selection,
    )
    bertopic = regrouper([texte_article(a) for a in articles], vecteurs, params)
    return [
        (f"1. K-Means (k={k})", [int(e) for e in kmeans.fit_predict(vecteurs)]),
        ("2. HDBSCAN seul", [int(e) for e in hdbscan.fit_predict(vecteurs)]),
        ("3. BERTopic", bertopic.etiquettes),
    ]


def en_markdown(
    articles: list[ArticlePropre], vecteurs: np.ndarray, resultats: list[tuple[str, list[int]]]
) -> str:
    lignes = [
        "| Approche | Thèmes | Taille médiane | Bruit | Silhouette |",
        "|---|---|---|---|---|",
    ]
    for nom, etiquettes in resultats:
        m = metriques(vecteurs, etiquettes)
        silhouette = "-" if m["silhouette"] is None else f"{m['silhouette']:.3f}"
        lignes.append(
            f"| {nom} | {m['nb_themes']} | {m['taille_mediane']:.0f} "
            f"| {m['part_bruit']:.0%} | {silhouette} |"
        )
    for nom, etiquettes in resultats:
        lignes += ["", f"### {nom} : les 3 plus gros groupes", ""]
        groupes: dict[int, list[str]] = {}
        for article, e in zip(articles, etiquettes, strict=True):
            if e != BRUIT:
                groupes.setdefault(e, []).append(article.titre)
        for e, titres in sorted(groupes.items(), key=lambda g: -len(g[1]))[:3]:
            lignes.append(f"- **groupe {e}** ({len(titres)} articles) : " + " / ".join(titres[:3]))
    return "\n".join(lignes)


def main(argv: list[str] | None = None) -> int:
    import psycopg

    from gazette import migrations
    from gazette.depot import dsn_depuis_environnement
    from gazette.depot_themes import DepotThemesPostgres
    from gazette.embeddings import EncodeurSentenceTransformers

    parser = argparse.ArgumentParser(description="Comparer trois façons de regrouper")
    parser.add_argument("--k", type=int, default=12, help="nombre de groupes pour K-Means")
    args = parser.parse_args(argv)

    params = charger_parametres(
        Path(os.environ.get("GAZETTE_CONFIG_THEMES", "config/clustering.yaml"))
    )
    encodeur = EncodeurSentenceTransformers(
        params.embeddings.modele, params.embeddings.revision, params.embeddings.taille_lot
    )
    fin = datetime.now(UTC)
    with psycopg.connect(dsn_depuis_environnement(), autocommit=True) as connexion:
        migrations.appliquer(connexion)
        depot = DepotThemesPostgres(connexion)
        articles = depot.articles_fenetre(fin - timedelta(hours=params.fenetre_heures), fin)
        if len(articles) <= args.k:
            print(f"Seulement {len(articles)} articles : pas assez pour comparer.")
            return 1
        vecteurs = vectoriser(articles, encodeur, depot).vecteurs
    print(
        f"{len(articles)} articles, du {fin - timedelta(hours=params.fenetre_heures):%d/%m %H:%M}"
        f" au {fin:%d/%m %H:%M} (UTC)\n"
    )
    print(en_markdown(articles, vecteurs, comparer(articles, vecteurs, params, args.k)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
