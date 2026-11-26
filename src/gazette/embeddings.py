"""Vectorisation des articles propres : titre + extrait -> un vecteur, avec un cache.

Un article n'est vectorisé qu'une fois par modèle. Il l'est de nouveau seulement si
son texte a changé (empreinte différente) ou si le modèle change.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import numpy as np


@dataclass(frozen=True)
class ArticlePropre:
    """Les colonnes de articles_propres (TD 4) dont le regroupement a besoin."""

    id: str
    source: str
    titre: str
    resume: str | None
    publie_le: datetime


class Encodeur(Protocol):
    nom: str  # identifiant du modèle, sert de clé au cache
    version: str  # ce qui permet de retrouver exactement le modèle utilisé

    def encoder(self, textes: list[str]) -> np.ndarray: ...


class CacheEmbeddings(Protocol):
    def lire_embeddings(
        self, modele: str, ids: Sequence[str]
    ) -> dict[str, tuple[str, list[float]]]: ...

    def ecrire_embeddings(
        self, modele: str, lignes: Sequence[tuple[str, str, list[float]]]
    ) -> None: ...


class EncodeurSentenceTransformers:
    """Modèle SentenceTransformers chargé une fois, sur CPU."""

    def __init__(self, modele: str, revision: str | None = None, taille_lot: int = 64):
        import sentence_transformers

        self._modele = sentence_transformers.SentenceTransformer(
            modele, revision=revision, device="cpu"
        )
        self._taille_lot = taille_lot
        self.nom = modele if revision is None else f"{modele}@{revision}"
        self.version = (
            f"sentence-transformers {sentence_transformers.__version__}, "
            f"revision {revision or 'non figée'}"
        )

    def encoder(self, textes: list[str]) -> np.ndarray:
        vecteurs = self._modele.encode(
            textes,
            batch_size=self._taille_lot,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vecteurs, dtype=np.float32)


def texte_article(article: ArticlePropre) -> str:
    """Le texte vectorisé : le titre, suivi de l'extrait s'il existe."""
    titre = article.titre.strip()
    resume = (article.resume or "").strip()
    return f"{titre}. {resume}" if resume else titre


def empreinte_texte(texte: str) -> str:
    return hashlib.sha256(texte.encode()).hexdigest()[:16]


def empreinte_entree(articles: Sequence[ArticlePropre]) -> str:
    """Empreinte des données d'entrée d'un run : mêmes articles, même texte, même empreinte."""
    lignes = sorted(f"{a.id}:{empreinte_texte(texte_article(a))}" for a in articles)
    return hashlib.sha256("\n".join(lignes).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Vectorisation:
    vecteurs: np.ndarray  # une ligne par article, dans l'ordre des articles
    calcules: int  # vecteurs calculés par le modèle
    reutilises: int  # vecteurs lus dans le cache


def vectoriser(
    articles: Sequence[ArticlePropre], encodeur: Encodeur, cache: CacheEmbeddings
) -> Vectorisation:
    textes = [texte_article(a) for a in articles]
    empreintes = [empreinte_texte(t) for t in textes]
    en_cache = cache.lire_embeddings(encodeur.nom, [a.id for a in articles])

    a_calculer = [
        i
        for i, (article, empreinte) in enumerate(zip(articles, empreintes, strict=True))
        if en_cache.get(article.id, ("", []))[0] != empreinte
    ]
    nouveaux: dict[str, list[float]] = {}
    if a_calculer:
        calcules = encodeur.encoder([textes[i] for i in a_calculer])
        lignes = []
        for i, vecteur in zip(a_calculer, calcules, strict=True):
            valeurs = [float(x) for x in vecteur]
            nouveaux[articles[i].id] = valeurs
            lignes.append((articles[i].id, empreintes[i], valeurs))
        cache.ecrire_embeddings(encodeur.nom, lignes)

    vecteurs = [nouveaux[a.id] if a.id in nouveaux else en_cache[a.id][1] for a in articles]
    return Vectorisation(
        vecteurs=np.asarray(vecteurs, dtype=np.float32).reshape(len(articles), -1),
        calcules=len(a_calculer),
        reutilises=len(articles) - len(a_calculer),
    )
