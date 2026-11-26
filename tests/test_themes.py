"""Paramètres, métriques et regroupement BERTopic."""

import dataclasses
from pathlib import Path

import numpy as np
import pytest

from gazette.themes import BRUIT, charger_parametres, metriques, regrouper

CONFIG = Path(__file__).parents[1] / "config" / "clustering.yaml"


def test_parametres_lus_depuis_le_fichier():
    p = charger_parametres(CONFIG)

    assert p.fenetre_heures == 24
    assert p.embeddings.modele.endswith("paraphrase-multilingual-MiniLM-L12-v2")
    plat = p.a_plat()
    assert plat["umap.graine"] == 42
    assert plat["hdbscan.taille_min_theme"] == 5
    assert "umap" not in plat


def test_parametre_inconnu_refuse(tmp_path):
    fichier = tmp_path / "clustering.yaml"
    fichier.write_text(CONFIG.read_text().replace("  graine: 42", "  graine: 42\n  vitesse: 3"))

    with pytest.raises(ValueError, match="vitesse"):
        charger_parametres(fichier)


def test_parametre_manquant_refuse(tmp_path):
    fichier = tmp_path / "clustering.yaml"
    fichier.write_text(CONFIG.read_text().replace("fenetre_heures: 24\n", ""))

    with pytest.raises(ValueError, match="fenetre_heures"):
        charger_parametres(fichier)


def nuages(par_theme=10, bruit=4, dimensions=8, graine=0):
    """Trois nuages de points bien séparés, plus quelques points isolés."""
    rng = np.random.default_rng(graine)
    vecteurs, etiquettes = [], []
    for theme in range(3):
        centre = np.eye(dimensions)[theme]
        vecteurs += list(centre + rng.normal(0, 0.02, (par_theme, dimensions)))
        etiquettes += [theme] * par_theme
    vecteurs += list(rng.normal(0, 1, (bruit, dimensions)))
    etiquettes += [BRUIT] * bruit
    return np.asarray(vecteurs, dtype=np.float32), etiquettes


def test_metriques_d_un_bon_regroupement():
    vecteurs, etiquettes = nuages()

    m = metriques(vecteurs, etiquettes)

    assert m["nb_articles"] == 34
    assert m["nb_themes"] == 3
    assert m["taille_mediane"] == 10
    assert m["taille_max"] == 10
    assert m["part_bruit"] == pytest.approx(4 / 34, abs=1e-4)
    assert m["silhouette"] > 0.8


def test_metriques_quand_tout_est_du_bruit():
    vecteurs, _ = nuages()

    m = metriques(vecteurs, [BRUIT] * len(vecteurs))

    assert (m["nb_themes"], m["taille_mediane"], m["part_bruit"]) == (0, 0.0, 1.0)
    assert m["silhouette"] is None


def test_pas_de_silhouette_avec_un_seul_theme():
    vecteurs, _ = nuages()
    assert metriques(vecteurs, [0] * len(vecteurs))["silhouette"] is None


# --- BERTopic : lancé en CI, où les dépendances du regroupement sont installées -------

SUJETS = {
    "tempête": "tempête rafales vents alerte côte inondations arbres électricité",
    "grève": "grève syndicats manifestation cortège retraites préfecture salariés usines",
    "football": "football match but stade supporters entraîneur victoire championnat",
}


def corpus_trois_sujets(par_sujet=15, dimensions=32):
    rng = np.random.default_rng(7)
    textes, vecteurs, sujets = [], [], []
    for numero, (sujet, vocabulaire) in enumerate(SUJETS.items()):
        mots = vocabulaire.split()
        centre = np.eye(dimensions)[numero]
        for _ in range(par_sujet):
            textes.append(" ".join(rng.choice(mots, size=6)))
            vecteurs.append(centre + rng.normal(0, 0.05, dimensions))
            sujets.append(sujet)
    vecteurs = np.asarray(vecteurs, dtype=np.float32)
    return textes, vecteurs / np.linalg.norm(vecteurs, axis=1, keepdims=True), sujets


def petits_parametres():
    p = charger_parametres(CONFIG)
    return dataclasses.replace(
        p,
        umap=dataclasses.replace(p.umap, n_neighbors=5),
        hdbscan=dataclasses.replace(p.hdbscan, taille_min_theme=5, echantillons_min=2),
        nommage=dataclasses.replace(p.nommage, ngram_max=1),
    )


def test_bertopic_retrouve_les_trois_sujets_et_les_nomme():
    pytest.importorskip("bertopic")
    textes, vecteurs, sujets = corpus_trois_sujets()

    resultat = regrouper(textes, vecteurs, petits_parametres())

    assert len(resultat.themes) == 3
    for sujet, vocabulaire in SUJETS.items():
        etiquettes = [e for e, s in zip(resultat.etiquettes, sujets, strict=True) if s == sujet]
        classes = {e for e in etiquettes if e != BRUIT}
        assert len(classes) == 1, f"{sujet} est éclaté en {classes}"
        assert etiquettes.count(BRUIT) <= 3
        (theme,) = [t for t in resultat.themes if t.numero in classes]
        assert theme.mots_cles and set(theme.mots_cles) <= set(vocabulaire.split())
        assert theme.nom == " · ".join(theme.mots_cles[:3])


def test_bertopic_reproductible():
    pytest.importorskip("bertopic")
    textes, vecteurs, _ = corpus_trois_sujets()
    p = petits_parametres()

    assert regrouper(textes, vecteurs, p) == regrouper(textes, vecteurs, p)
