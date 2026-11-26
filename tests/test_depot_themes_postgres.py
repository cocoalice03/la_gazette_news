"""Thèmes et cache sur un vrai PostgreSQL, dans un schéma jetable. Ignorés sans GAZETTE_DSN_TEST.

Les articles sont écrits dans la vraie table articles_propres du TD 4 (migration 003).
"""

import dataclasses
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from conftest import EncodeurFactice, TraceurMemoire, dix_articles, regrouper_par_mot
from gazette import migrations
from gazette.depot_themes import DepotThemesPostgres
from gazette.regroupement import executer
from gazette.themes import charger_parametres

DSN = os.environ.get("GAZETTE_DSN_TEST")
pytestmark = pytest.mark.skipif(not DSN, reason="GAZETTE_DSN_TEST non défini")

CONFIG = Path(__file__).parents[1] / "config" / "clustering.yaml"
FIN = datetime(2026, 10, 22, 16, 0, tzinfo=UTC)


@pytest.fixture
def connexion():
    schema = f"test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        try:
            with psycopg.connect(
                DSN, autocommit=True, options=f"-c search_path={schema}"
            ) as connexion:
                yield connexion
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")


def inserer_article(connexion, article_id, source, titre, resume, publie_le):
    connexion.execute(
        """
        INSERT INTO sources (nom, type, url_flux) VALUES (%s, 'PQN', %s)
        ON CONFLICT DO NOTHING
        """,
        (source, f"https://exemple.fr/{source}/rss"),
    )
    connexion.execute(
        """
        INSERT INTO articles_propres (id, source_id, url, title, summary, published_at,
                                      recupere_le, brut_id, passage_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1)
        """,
        (
            article_id,
            source,
            f"https://exemple.fr/{article_id}",
            titre,
            resume,
            publie_le,
            publie_le,
            f"brut-{article_id}",
        ),
    )


@pytest.fixture
def depot(connexion):
    migrations.appliquer(connexion)
    for a in dix_articles():
        inserer_article(connexion, a.id, a.source, a.titre, a.resume, a.publie_le)
    return DepotThemesPostgres(connexion)


def lancer(depot, fin=FIN, traceur=None):
    params = dataclasses.replace(charger_parametres(CONFIG), minimum_articles=5)
    return executer(
        depot,
        EncodeurFactice(),
        traceur or TraceurMemoire(),
        params,
        fin,
        regrouper=regrouper_par_mot,
    )


def test_articles_de_la_fenetre_lus_depuis_les_colonnes_du_td4(depot):
    articles = depot.articles_fenetre(FIN - timedelta(hours=24), FIN)

    assert [a.id for a in articles] == [f"a{i:02d}" for i in range(1, 11)]
    premier = articles[0]
    assert premier.source == "Le Monde"
    assert premier.titre.startswith("Tempête Austen")
    assert premier.resume.startswith("Des rafales")
    assert premier.publie_le == datetime(2026, 10, 22, 6, 10, tzinfo=UTC)
    assert depot.articles_fenetre(FIN, FIN + timedelta(hours=1)) == []


def test_sans_article_propre_pas_de_run(connexion):
    migrations.appliquer(connexion)
    traceur = TraceurMemoire()

    bilan = lancer(DepotThemesPostgres(connexion), traceur=traceur)

    assert bilan["statut"] == "trop_peu" and traceur.runs == []


def test_cache_d_embeddings_aller_retour_et_mise_a_jour(depot):
    depot.ecrire_embeddings("m", [("a01", "e1", [0.5, 0.25]), ("a02", "e2", [1.0, 0.0])])
    depot.ecrire_embeddings("m", [("a01", "e1bis", [0.125, 0.75])])

    lu = depot.lire_embeddings("m", ["a01", "a02", "a03"])

    assert lu == {"a01": ("e1bis", [0.125, 0.75]), "a02": ("e2", [1.0, 0.0])}
    assert depot.lire_embeddings("autre-modele", ["a01"]) == {}


def test_le_vecteur_part_avec_l_article_purge(depot, connexion):
    depot.ecrire_embeddings("m", [("a01", "e1", [0.5, 0.25])])

    connexion.execute("DELETE FROM articles_propres WHERE id = 'a01'")

    assert depot.lire_embeddings("m", ["a01"]) == {}


def test_run_enregistre_et_themes_du_jour(depot, connexion):
    traceur = TraceurMemoire()
    lancer(depot, traceur=traceur)
    premier = traceur.runs[0].id

    lignes = depot.themes_du_jour()
    assert {ligne[0] for ligne in lignes} == {premier}
    assert sorted(ligne[4] for ligne in lignes) == [
        "découvert · ménages · banques",
        "manifestations · interdites · mobilisation",
        "tempête · austen · vents",
    ]
    assert connexion.execute("SELECT count(*) FROM articles_themes").fetchone() == (10,)
    (vecteurs_en_cache,) = connexion.execute("SELECT count(*) FROM embeddings").fetchone()
    assert vecteurs_en_cache == 10

    lancer(depot, fin=FIN + timedelta(hours=1), traceur=traceur)
    assert {ligne[0] for ligne in depot.themes_du_jour()} == {traceur.runs[1].id}
    assert traceur.runs[1].mesures["embeddings_calcules"] == 0


def test_le_bruit_est_garde_sans_theme(depot, connexion):
    inserer_article(
        connexion,
        "a11",
        "Le Monde",
        "Prix Nobel de littérature décerné",
        "Le jury a récompensé une romancière pour l'ensemble de son œuvre.",
        FIN - timedelta(hours=2),
    )
    lancer(depot)

    assert connexion.execute(
        "SELECT theme_id FROM articles_themes WHERE article_id = 'a11'"
    ).fetchone() == (None,)
