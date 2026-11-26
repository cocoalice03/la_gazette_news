"""Regrouper les vecteurs en thèmes et nommer chaque thème (BERTopic).

BERTopic enchaîne toute la chaîne (famille 3 du TD 5) : UMAP réduit les vecteurs,
HDBSCAN forme les groupes (il trouve seul leur nombre et accepte le bruit), puis
c-TF-IDF donne à chaque groupe ses mots les plus discriminants. Les vecteurs viennent
de notre cache : BERTopic ne recalcule rien.

Tous les réglages viennent de config/clustering.yaml.
"""

from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import yaml

from gazette.mots_vides import MOTS_VIDES

BRUIT = -1


@dataclass(frozen=True)
class ParametresEmbeddings:
    modele: str
    revision: str | None
    taille_lot: int


@dataclass(frozen=True)
class ParametresUmap:
    n_neighbors: int
    n_components: int
    min_dist: float
    graine: int


@dataclass(frozen=True)
class ParametresHdbscan:
    taille_min_theme: int
    echantillons_min: int
    selection: str


@dataclass(frozen=True)
class ParametresNommage:
    nb_mots_cles: int
    nb_mots_nom: int
    ngram_max: int
    min_df: int


@dataclass(frozen=True)
class Parametres:
    fenetre_heures: int
    minimum_articles: int
    embeddings: ParametresEmbeddings
    umap: ParametresUmap
    hdbscan: ParametresHdbscan
    nommage: ParametresNommage

    def a_plat(self) -> dict[str, object]:
        """{"umap.graine": 42, ...} : la forme attendue par MLflow et par la table runs."""
        plat: dict[str, object] = {}
        for cle, valeur in asdict(self).items():
            if isinstance(valeur, dict):
                plat.update({f"{cle}.{k}": v for k, v in valeur.items()})
            else:
                plat[cle] = valeur
        return plat


def charger_parametres(chemin: Path) -> Parametres:
    """Lit le fichier YAML. Une clé manquante ou inconnue est une erreur."""
    brut = yaml.safe_load(chemin.read_text(encoding="utf-8"))
    try:
        return Parametres(
            fenetre_heures=int(brut["fenetre_heures"]),
            minimum_articles=int(brut["minimum_articles"]),
            embeddings=ParametresEmbeddings(**brut["embeddings"]),
            umap=ParametresUmap(**brut["umap"]),
            hdbscan=ParametresHdbscan(**brut["hdbscan"]),
            nommage=ParametresNommage(**brut["nommage"]),
        )
    except (KeyError, TypeError) as erreur:
        raise ValueError(f"{chemin} : paramètre manquant ou inconnu ({erreur})") from None


@dataclass(frozen=True)
class ThemeNomme:
    numero: int
    nom: str
    mots_cles: list[str]
    taille: int


@dataclass(frozen=True)
class Regroupement:
    etiquettes: list[int]  # un numéro de thème par article, BRUIT (-1) pour un article isolé
    themes: list[ThemeNomme]


def regrouper(textes: list[str], vecteurs: np.ndarray, p: Parametres) -> Regroupement:
    from bertopic import BERTopic
    from hdbscan import HDBSCAN
    from sklearn.feature_extraction.text import CountVectorizer
    from umap import UMAP

    modele = BERTopic(
        umap_model=UMAP(
            n_neighbors=p.umap.n_neighbors,
            n_components=p.umap.n_components,
            min_dist=p.umap.min_dist,
            metric="cosine",
            random_state=p.umap.graine,
        ),
        hdbscan_model=HDBSCAN(
            min_cluster_size=p.hdbscan.taille_min_theme,
            min_samples=p.hdbscan.echantillons_min,
            cluster_selection_method=p.hdbscan.selection,
            metric="euclidean",
            prediction_data=True,
        ),
        vectorizer_model=CountVectorizer(
            stop_words=sorted(MOTS_VIDES),
            ngram_range=(1, p.nommage.ngram_max),
            min_df=p.nommage.min_df,
        ),
        top_n_words=p.nommage.nb_mots_cles,
        calculate_probabilities=False,
    )
    etiquettes, _ = modele.fit_transform(textes, embeddings=vecteurs)
    etiquettes = [int(e) for e in etiquettes]

    tailles = Counter(etiquettes)
    themes = []
    for numero in sorted(n for n in tailles if n != BRUIT):
        mots = [mot for mot, _ in (modele.get_topic(numero) or []) if mot][: p.nommage.nb_mots_cles]
        nom = " · ".join(mots[: p.nommage.nb_mots_nom]) or f"thème {numero}"
        themes.append(ThemeNomme(numero, nom, mots, tailles[numero]))
    return Regroupement(etiquettes, themes)


def metriques(vecteurs: np.ndarray, etiquettes: list[int]) -> dict[str, float | int | None]:
    """Nombre de thèmes, taille médiane, part de bruit, silhouette.

    La silhouette (de -1 à 1) dit si les articles sont plus proches de leur thème que
    des autres. Elle n'est calculée que sur les articles classés, et seulement s'il y a
    au moins deux thèmes ; sinon elle vaut None.
    """
    from sklearn.metrics import silhouette_score

    labels = np.asarray(etiquettes)
    classes = labels != BRUIT
    tailles = sorted(Counter(labels[classes].tolist()).values())
    nb_themes = len(tailles)
    silhouette = None
    if nb_themes >= 2 and classes.sum() > nb_themes:
        silhouette = round(
            float(silhouette_score(vecteurs[classes], labels[classes], metric="cosine")), 4
        )
    return {
        "nb_articles": len(etiquettes),
        "nb_themes": nb_themes,
        "taille_mediane": float(np.median(tailles)) if tailles else 0.0,
        "taille_max": max(tailles, default=0),
        "part_bruit": round(float((~classes).mean()), 4) if len(labels) else 0.0,
        "silhouette": silhouette,
    }
