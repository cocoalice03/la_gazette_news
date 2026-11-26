"""Vectorisation et cache : un test sur dix articles."""

import dataclasses

import numpy as np

from conftest import DepotThemesMemoire, EncodeurFactice, dix_articles
from gazette.embeddings import empreinte_entree, texte_article, vectoriser


def test_dix_articles_donnent_dix_vecteurs_normalises():
    resultat = vectoriser(dix_articles(), EncodeurFactice(), DepotThemesMemoire())

    assert resultat.vecteurs.shape == (10, 64)
    assert (resultat.calcules, resultat.reutilises) == (10, 0)
    assert np.allclose(np.linalg.norm(resultat.vecteurs, axis=1), 1.0, atol=1e-5)


def test_un_article_n_est_vectorise_qu_une_fois():
    articles, encodeur, cache = dix_articles(), EncodeurFactice(), DepotThemesMemoire()

    premier = vectoriser(articles, encodeur, cache)
    second = vectoriser(articles, encodeur, cache)

    assert (second.calcules, second.reutilises) == (0, 10)
    assert len(encodeur.textes_encodes) == 10
    assert np.allclose(premier.vecteurs, second.vecteurs)


def test_un_texte_modifie_est_revectorise_seul():
    articles, encodeur, cache = dix_articles(), EncodeurFactice(), DepotThemesMemoire()
    vectoriser(articles, encodeur, cache)

    modifie = dataclasses.replace(articles[0], titre="Tempête Austen : le bilan")
    resultat = vectoriser([modifie, *articles[1:]], encodeur, cache)

    assert resultat.calcules == 1
    assert encodeur.textes_encodes[-1] == texte_article(modifie)


def test_changer_de_modele_revectorise_tout():
    articles, cache = dix_articles(), DepotThemesMemoire()
    vectoriser(articles, EncodeurFactice(), cache)

    autre = EncodeurFactice()
    autre.nom = "autre-modele"

    assert vectoriser(articles, autre, cache).calcules == 10


def test_vecteurs_dans_l_ordre_des_articles():
    articles, encodeur, cache = dix_articles(), EncodeurFactice(), DepotThemesMemoire()
    vectoriser(articles[:5], encodeur, cache)

    dans_l_ordre = vectoriser(articles, encodeur, cache).vecteurs
    a_l_envers = vectoriser(list(reversed(articles)), encodeur, cache).vecteurs

    assert np.allclose(a_l_envers, dans_l_ordre[::-1])


def test_texte_d_un_article_sans_extrait():
    sans_extrait = next(a for a in dix_articles() if a.resume is None)
    assert texte_article(sans_extrait) == sans_extrait.titre


def test_empreinte_d_entree_ne_depend_que_des_articles_et_de_leur_texte():
    articles = dix_articles()
    assert empreinte_entree(articles) == empreinte_entree(list(reversed(articles)))
    assert empreinte_entree(articles) != empreinte_entree(articles[:9])
    modifie = dataclasses.replace(articles[0], resume="Autre extrait")
    assert empreinte_entree(articles) != empreinte_entree([modifie, *articles[1:]])
