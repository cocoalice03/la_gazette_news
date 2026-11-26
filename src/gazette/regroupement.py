"""Un run de regroupement : articles des dernières 24 h -> vecteurs -> thèmes nommés.

Chaque run est tracé dans MLflow (données, modèle, paramètres, métriques, artefacts)
et enregistré en base (runs, themes, articles_themes) sous le même run_id.

Lancé par le DAG Airflow themes_du_jour, ou à la main : bin/themes.
"""

import argparse
import csv
import io
import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from gazette.depot_themes import RunThemes
from gazette.embeddings import (
    ArticlePropre,
    Encodeur,
    empreinte_entree,
    texte_article,
    vectoriser,
)
from gazette.journal import configurer, tracer
from gazette.suivi import Traceur
from gazette.themes import (
    BRUIT,
    Parametres,
    Regroupement,
    charger_parametres,
    metriques,
    regrouper,
)

CONFIG_PAR_DEFAUT = Path("config/clustering.yaml")
Regrouper = Callable[[list[str], np.ndarray, Parametres], Regroupement]


def executer(
    depot,
    encodeur: Encodeur,
    traceur: Traceur,
    params: Parametres,
    fin: datetime,
    regrouper: Regrouper = regrouper,
    config_texte: str = "",
) -> dict:
    """Un run complet sur la fenêtre ]fin - fenetre_heures, fin]. Retourne son bilan."""
    chrono = time.monotonic()
    debut = fin - timedelta(hours=params.fenetre_heures)
    articles = depot.articles_fenetre(debut, fin)
    fenetre = {"debut": debut.isoformat(), "fin": fin.isoformat(), "nb_articles": len(articles)}

    if len(articles) < params.minimum_articles:
        tracer("regroupement_ignore", motif="trop peu d'articles", **fenetre)
        return {"statut": "trop_peu", **fenetre}

    vectorisation = vectoriser(articles, encodeur, depot)
    tracer(
        "embeddings_prets",
        modele=encodeur.nom,
        calcules=vectorisation.calcules,
        reutilises=vectorisation.reutilises,
    )
    empreinte = empreinte_entree(articles)

    with traceur.run(nom=f"themes-{fin:%Y-%m-%d-%H%M}") as run:
        run.parametres(
            {
                **params.a_plat(),
                "donnees.debut": fenetre["debut"],
                "donnees.fin": fenetre["fin"],
                "donnees.nb_articles": len(articles),
                "donnees.empreinte": empreinte,
            }
        )
        run.etiquettes(
            {
                "modele.nom": encodeur.nom,
                "modele.version": encodeur.version,
                "algorithme": "BERTopic (UMAP + HDBSCAN + c-TF-IDF)",
                "lance_par": os.environ.get("AIRFLOW_CTX_DAG_ID", "manuel"),
            }
        )

        resultat = regrouper([texte_article(a) for a in articles], vectorisation.vecteurs, params)
        mesures = {
            **metriques(vectorisation.vecteurs, resultat.etiquettes),
            "embeddings_calcules": vectorisation.calcules,
            "embeddings_reutilises": vectorisation.reutilises,
            "duree_s": round(time.monotonic() - chrono, 2),
        }
        run.metriques(mesures)
        run.artefact_json("themes.json", _themes_lisibles(resultat, articles))
        run.artefact_texte("affectations.csv", _affectations_csv(resultat, articles))
        if config_texte:
            run.artefact_texte("config/clustering.yaml", config_texte)

        depot.enregistrer_run(
            RunThemes(
                run_id=run.id,
                fenetre_debut=debut,
                fenetre_fin=fin,
                nb_articles=len(articles),
                empreinte_entree=empreinte,
                modele=encodeur.nom,
                parametres=params.a_plat(),
                metriques=mesures,
                themes=resultat.themes,
                affectations=[
                    (a.id, None if e == BRUIT else e)
                    for a, e in zip(articles, resultat.etiquettes, strict=True)
                ],
            )
        )

    bilan = {"statut": "ok", "run_id": run.id, **fenetre, **mesures}
    tracer("regroupement_termine", **bilan, themes=[t.nom for t in resultat.themes])
    return bilan


def _themes_lisibles(resultat: Regroupement, articles: list[ArticlePropre]) -> list[dict]:
    """Pour chaque thème : son nom, ses mots-clés, sa taille et trois titres d'exemple."""
    titres: dict[int, list[str]] = {}
    for article, etiquette in zip(articles, resultat.etiquettes, strict=True):
        titres.setdefault(etiquette, []).append(f"{article.source} : {article.titre}")
    return [
        {
            "numero": t.numero,
            "nom": t.nom,
            "mots_cles": t.mots_cles,
            "taille": t.taille,
            "exemples": titres.get(t.numero, [])[:3],
        }
        for t in resultat.themes
    ]


def _affectations_csv(resultat: Regroupement, articles: list[ArticlePropre]) -> str:
    noms = {t.numero: t.nom for t in resultat.themes}
    sortie = io.StringIO()
    ecrivain = csv.writer(sortie)
    ecrivain.writerow(["article_id", "source", "theme", "nom_theme", "titre"])
    for article, etiquette in zip(articles, resultat.etiquettes, strict=True):
        ecrivain.writerow(
            [article.id, article.source, etiquette, noms.get(etiquette, "bruit"), article.titre]
        )
    return sortie.getvalue()


def executer_depuis_environnement(fin: datetime | None = None) -> dict:
    """Branche les vrais composants : PostgreSQL, SentenceTransformers, MLflow."""
    import psycopg

    from gazette import migrations
    from gazette.depot import dsn_depuis_environnement
    from gazette.depot_themes import DepotThemesPostgres
    from gazette.embeddings import EncodeurSentenceTransformers
    from gazette.suivi import TraceurMlflow

    chemin = Path(os.environ.get("GAZETTE_CONFIG_THEMES", CONFIG_PAR_DEFAUT))
    params = charger_parametres(chemin)
    encodeur = EncodeurSentenceTransformers(
        params.embeddings.modele, params.embeddings.revision, params.embeddings.taille_lot
    )
    with psycopg.connect(dsn_depuis_environnement(), autocommit=True) as connexion:
        migrations.appliquer(connexion)
        return executer(
            DepotThemesPostgres(connexion),
            encodeur,
            TraceurMlflow(),
            params,
            fin or datetime.now(UTC),
            config_texte=chemin.read_text(encoding="utf-8"),
        )


def afficher_themes_du_jour() -> None:
    import psycopg

    from gazette.depot import dsn_depuis_environnement
    from gazette.depot_themes import DepotThemesPostgres

    with psycopg.connect(dsn_depuis_environnement(), autocommit=True) as connexion:
        lignes = DepotThemesPostgres(connexion).themes_du_jour()
    if not lignes:
        print("Aucun thème en base pour l'instant.")
        return
    run_id, debut, fin = lignes[0][:3]
    print(f"Run {run_id} : articles du {debut:%Y-%m-%d %H:%M} au {fin:%Y-%m-%d %H:%M} (UTC)")
    print(f"{'n°':<4}{'taille':<8}{'nom':<45}mots-clés")
    for _, _, _, numero, nom, mots_cles, taille in lignes:
        print(f"{numero:<4}{taille:<8}{nom[:43]:<45}{', '.join(mots_cles)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regrouper les articles propres par thèmes")
    parser.add_argument(
        "--fin",
        type=datetime.fromisoformat,
        help="fin de la fenêtre (ISO 8601), pour rejouer un jour passé ; par défaut : maintenant",
    )
    parser.add_argument(
        "--afficher", action="store_true", help="afficher les thèmes du jour, sans rien calculer"
    )
    args = parser.parse_args(argv)
    configurer()
    if args.afficher:
        afficher_themes_du_jour()
        return 0
    fin = args.fin
    if fin is not None and fin.tzinfo is None:
        fin = fin.replace(tzinfo=UTC)
    bilan = executer_depuis_environnement(fin)
    return 0 if bilan["statut"] in ("ok", "trop_peu") else 1


if __name__ == "__main__":
    sys.exit(main())
