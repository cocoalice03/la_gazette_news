import threading
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gazette.depot import EtatSource, Passage

FIXTURES = Path(__file__).parent / "fixtures"


def lire(nom: str) -> bytes:
    return (FIXTURES / nom).read_bytes()


@dataclass
class Route:
    """Réponses successives d'un chemin ; la dernière est répétée."""

    reponses: list[tuple[int, bytes, dict]]
    appels: int = 0

    def suivante(self) -> tuple[int, bytes, dict]:
        reponse = self.reponses[min(self.appels, len(self.reponses) - 1)]
        self.appels += 1
        return reponse


@dataclass
class ServeurLocal:
    url: str
    routes: dict[str, Route] = field(default_factory=dict)
    entetes_recus: list[dict] = field(default_factory=list)
    appels: Counter = field(default_factory=Counter)

    def router(self, chemin: str, *reponses: tuple[int, bytes, dict]) -> str:
        self.routes[chemin] = Route(list(reponses))
        return self.url + chemin


@pytest.fixture
def serveur():
    """Serveur HTTP réel sur 127.0.0.1, pour simuler des éditeurs en bonne ou mauvaise santé."""
    etat = ServeurLocal(url="")

    class Gestionnaire(BaseHTTPRequestHandler):
        def do_GET(self):
            etat.appels[self.path] += 1
            etat.entetes_recus.append({"chemin": self.path, **dict(self.headers)})
            route = etat.routes.get(self.path)
            code, corps, entetes = route.suivante() if route else (404, b"", {})
            if (
                code == 200
                and entetes.get("ETag")
                and self.headers.get("If-None-Match") == entetes["ETag"]
            ):
                code, corps = 304, b""
            self.send_response(code)
            for cle, valeur in entetes.items():
                self.send_header(cle, valeur)
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
    etat.url = f"http://127.0.0.1:{httpd.server_address[1]}"
    fil = threading.Thread(target=httpd.serve_forever, daemon=True)
    fil.start()
    yield etat
    httpd.shutdown()
    httpd.server_close()


class DepotMemoire:
    """Même interface que DepotPostgres, en mémoire."""

    def __init__(self, *etats: EtatSource):
        self.etats = {e.nom: e for e in etats}
        self.passages: list[Passage] = []

    def lister(self, actives_seulement: bool = False) -> list[EtatSource]:
        return [e for e in self.etats.values() if e.actif or not actives_seulement]

    def noter_reussite(self, nom, etag, last_modified):
        e = self.etats[nom]
        e.echecs_consecutifs = 0
        e.etag, e.last_modified = etag, last_modified
        e.derniere_erreur = None
        e.derniere_reussite = "maintenant"

    def noter_echec(self, nom, erreur, seuil):
        e = self.etats[nom]
        e.echecs_consecutifs += 1
        e.derniere_erreur = erreur
        e.actif = e.echecs_consecutifs < seuil
        return not e.actif

    def noter_passage(self, passage):
        self.passages.append(passage)


# --- Regroupement par thèmes (TD 5) ---------------------------------------------------


def dix_articles():
    """Dix articles propres sur trois sujets : la tempête, les manifestations, le découvert."""
    import json
    from datetime import datetime

    from gazette.embeddings import ArticlePropre

    return [
        ArticlePropre(**{**a, "publie_le": datetime.fromisoformat(a["publie_le"])})
        for a in json.loads((FIXTURES / "dix_articles.json").read_text(encoding="utf-8"))
    ]


class EncodeurFactice:
    """Remplace SentenceTransformers dans les tests : un vecteur de mots hachés, normalisé.

    Deux textes qui partagent des mots ont des vecteurs proches, comme avec un vrai modèle.
    """

    nom = "factice"
    version = "factice 1"

    def __init__(self, dimensions: int = 64):
        self.dimensions = dimensions
        self.textes_encodes: list[str] = []

    def encoder(self, textes):
        import hashlib
        import re

        import numpy as np

        self.textes_encodes += textes
        vecteurs = np.zeros((len(textes), self.dimensions), dtype=np.float32)
        for i, texte in enumerate(textes):
            for mot in re.findall(r"\w{4,}", texte.lower()):
                case = int(hashlib.md5(mot.encode()).hexdigest(), 16) % self.dimensions
                vecteurs[i, case] += 1.0
        normes = np.linalg.norm(vecteurs, axis=1, keepdims=True)
        return vecteurs / np.where(normes == 0, 1, normes)


class DepotThemesMemoire:
    """Même interface que DepotThemesPostgres, en mémoire."""

    def __init__(self, articles=()):
        self.articles = list(articles)
        self.embeddings: dict[tuple[str, str], tuple[str, list[float]]] = {}
        self.runs = []

    def articles_fenetre(self, debut, fin):
        return sorted((a for a in self.articles if debut < a.publie_le <= fin), key=lambda a: a.id)

    def lire_embeddings(self, modele, ids):
        return {i: self.embeddings[(i, modele)] for i in ids if (i, modele) in self.embeddings}

    def ecrire_embeddings(self, modele, lignes):
        for article_id, empreinte, vecteur in lignes:
            self.embeddings[(article_id, modele)] = (empreinte, vecteur)

    def enregistrer_run(self, run):
        self.runs.append(run)


class RunMemoire:
    def __init__(self, run_id):
        self.id = run_id
        self.params, self.tags, self.mesures, self.artefacts = {}, {}, {}, {}
        self.statut = "RUNNING"

    def parametres(self, valeurs):
        self.params.update(valeurs)

    def etiquettes(self, valeurs):
        self.tags.update(valeurs)

    def metriques(self, valeurs):
        self.mesures.update(valeurs)

    def artefact_json(self, chemin, contenu):
        self.artefacts[chemin] = contenu

    def artefact_texte(self, chemin, contenu):
        self.artefacts[chemin] = contenu


class TraceurMemoire:
    """Remplace MLflow dans les tests : garde chaque run et son statut."""

    def __init__(self):
        self.runs: list[RunMemoire] = []

    def run(self, nom):
        from contextlib import contextmanager

        @contextmanager
        def gestionnaire():
            run = RunMemoire(f"run-{len(self.runs) + 1}")
            run.nom = nom
            self.runs.append(run)
            try:
                yield run
            except BaseException:
                run.statut = "FAILED"
                raise
            run.statut = "FINISHED"

        return gestionnaire()


def regrouper_par_mot(textes, vecteurs, params):
    """Remplace BERTopic dans les tests d'orchestration : un thème par mot repère."""
    from collections import Counter

    from gazette.themes import BRUIT, Regroupement, ThemeNomme

    reperes = [
        ("austen", ["tempête", "austen", "vents"]),
        ("manifest", ["manifestations", "interdites", "mobilisation"]),
        ("découvert", ["découvert", "ménages", "banques"]),
    ]
    etiquettes = [
        next((i for i, (mot, _) in enumerate(reperes) if mot in texte.lower()), BRUIT)
        for texte in textes
    ]
    tailles = Counter(etiquettes)
    themes = [
        ThemeNomme(i, " · ".join(mots), mots, tailles[i])
        for i, (_, mots) in enumerate(reperes)
        if tailles[i]
    ]
    return Regroupement(etiquettes, themes)
