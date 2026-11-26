"""Un run complet, avec un encodeur, un dépôt et un traceur en mémoire."""

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from conftest import (
    DepotThemesMemoire,
    EncodeurFactice,
    TraceurMemoire,
    dix_articles,
    regrouper_par_mot,
)
from gazette.embeddings import ArticlePropre
from gazette.regroupement import executer
from gazette.themes import charger_parametres

CONFIG = Path(__file__).parents[1] / "config" / "clustering.yaml"
FIN = datetime(2026, 10, 22, 16, 0, tzinfo=UTC)
ISOLE = ArticlePropre(
    "a11", "Le Monde", "Prix Nobel de littérature 2026 décerné", None, FIN - timedelta(hours=3)
)


def parametres(minimum=5):
    return dataclasses.replace(charger_parametres(CONFIG), minimum_articles=minimum)


def lancer(depot, traceur, encodeur=None, minimum=5, regrouper=regrouper_par_mot, fin=FIN):
    return executer(
        depot,
        encodeur or EncodeurFactice(),
        traceur,
        parametres(minimum),
        fin,
        regrouper=regrouper,
        config_texte=CONFIG.read_text(),
    )


def test_un_run_trace_donnees_parametres_metriques_et_artefacts():
    depot, traceur = DepotThemesMemoire([*dix_articles(), ISOLE]), TraceurMemoire()

    bilan = lancer(depot, traceur)

    (run,) = traceur.runs
    assert bilan["statut"] == "ok" and bilan["run_id"] == run.id
    assert run.statut == "FINISHED"
    assert run.params["donnees.nb_articles"] == 11
    assert run.params["donnees.fin"] == FIN.isoformat()
    assert len(run.params["donnees.empreinte"]) == 16
    assert run.params["umap.graine"] == 42
    assert run.tags["modele.nom"] == "factice"
    assert run.mesures["nb_themes"] == 3
    assert run.mesures["part_bruit"] == pytest.approx(1 / 11, abs=1e-4)
    assert set(run.artefacts) == {"themes.json", "affectations.csv", "config/clustering.yaml"}
    assert run.artefacts["themes.json"][0]["exemples"]


def test_les_themes_en_base_portent_le_run_id_du_run_trace():
    depot, traceur = DepotThemesMemoire([*dix_articles(), ISOLE]), TraceurMemoire()

    lancer(depot, traceur)

    (enregistre,) = depot.runs
    assert enregistre.run_id == traceur.runs[0].id
    assert [t.nom for t in enregistre.themes] == [
        "tempête · austen · vents",
        "manifestations · interdites · mobilisation",
        "découvert · ménages · banques",
    ]
    assert len(enregistre.affectations) == 11
    assert ("a11", None) in enregistre.affectations


def test_seuls_les_articles_des_dernieres_24_h_sont_regroupes():
    ancien = dataclasses.replace(ISOLE, id="a00", publie_le=FIN - timedelta(hours=25))
    depot = DepotThemesMemoire([*dix_articles(), ancien])

    bilan = lancer(depot, TraceurMemoire())

    assert bilan["nb_articles"] == 10
    assert "a00" not in {article_id for article_id, _ in depot.runs[0].affectations}


def test_trop_peu_d_articles_aucun_run():
    depot, traceur = DepotThemesMemoire(dix_articles()), TraceurMemoire()

    bilan = lancer(depot, traceur, minimum=30)

    assert bilan["statut"] == "trop_peu"
    assert traceur.runs == [] and depot.runs == []


def test_le_deuxieme_run_reutilise_les_vecteurs():
    depot, traceur, encodeur = (
        DepotThemesMemoire(dix_articles()),
        TraceurMemoire(),
        EncodeurFactice(),
    )

    lancer(depot, traceur, encodeur)
    lancer(depot, traceur, encodeur, fin=FIN + timedelta(minutes=30))

    assert traceur.runs[1].mesures["embeddings_calcules"] == 0
    assert traceur.runs[1].mesures["embeddings_reutilises"] == 10
    assert len(depot.runs) == 2


def test_un_regroupement_qui_plante_laisse_un_run_failed_et_rien_en_base():
    depot, traceur = DepotThemesMemoire(dix_articles()), TraceurMemoire()

    def en_panne(textes, vecteurs, params):
        raise RuntimeError("panne")

    with pytest.raises(RuntimeError, match="panne"):
        lancer(depot, traceur, regrouper=en_panne)

    assert traceur.runs[0].statut == "FAILED"
    assert depot.runs == []
