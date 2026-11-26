"""Lecture des articles propres et écriture des thèmes, dans PostgreSQL.

Le regroupement lit la table articles_propres du TD 4 (migration 003) et n'utilise que
cinq de ses colonnes : id, source_id, title, summary, published_at. Elles sont renommées
dans la requête pour correspondre à ArticlePropre.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import psycopg
from psycopg.rows import class_row

from gazette.embeddings import ArticlePropre
from gazette.themes import ThemeNomme


@dataclass(frozen=True)
class RunThemes:
    run_id: str
    fenetre_debut: datetime
    fenetre_fin: datetime
    nb_articles: int
    empreinte_entree: str
    modele: str
    parametres: dict[str, object]
    metriques: dict[str, object]
    themes: list[ThemeNomme]
    affectations: list[tuple[str, int | None]]  # (article_id, numéro du thème ou None)


class DepotThemesPostgres:
    def __init__(self, connexion: psycopg.Connection):
        self.connexion = connexion

    def articles_fenetre(self, debut: datetime, fin: datetime) -> list[ArticlePropre]:
        """Articles propres publiés dans ]debut, fin], triés par id pour un ordre stable."""
        with self.connexion.cursor(row_factory=class_row(ArticlePropre)) as curseur:
            return curseur.execute(
                """
                SELECT id,
                       source_id    AS source,
                       title        AS titre,
                       summary      AS resume,
                       published_at AS publie_le
                FROM articles_propres
                WHERE published_at > %s AND published_at <= %s
                ORDER BY id
                """,
                (debut, fin),
            ).fetchall()

    def lire_embeddings(
        self, modele: str, ids: Sequence[str]
    ) -> dict[str, tuple[str, list[float]]]:
        lignes = self.connexion.execute(
            """
            SELECT article_id, empreinte_texte, vecteur FROM embeddings
            WHERE modele = %s AND article_id = ANY(%s)
            """,
            (modele, list(ids)),
        ).fetchall()
        return {article_id: (empreinte, vecteur) for article_id, empreinte, vecteur in lignes}

    def ecrire_embeddings(
        self, modele: str, lignes: Sequence[tuple[str, str, list[float]]]
    ) -> None:
        with self.connexion.transaction(), self.connexion.cursor() as curseur:
            curseur.executemany(
                """
                INSERT INTO embeddings (article_id, modele, empreinte_texte, vecteur)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (article_id, modele) DO UPDATE SET
                    empreinte_texte = EXCLUDED.empreinte_texte,
                    vecteur = EXCLUDED.vecteur,
                    calcule_le = now()
                """,
                [
                    (article_id, modele, empreinte, vecteur)
                    for article_id, empreinte, vecteur in lignes
                ],
            )

    def enregistrer_run(self, run: RunThemes) -> None:
        """Le run, ses thèmes et les affectations, en une seule transaction."""
        with self.connexion.transaction(), self.connexion.cursor() as curseur:
            curseur.execute(
                """
                INSERT INTO runs (run_id, fenetre_debut, fenetre_fin, nb_articles,
                                  empreinte_entree, modele, parametres, metriques)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    run.run_id,
                    run.fenetre_debut,
                    run.fenetre_fin,
                    run.nb_articles,
                    run.empreinte_entree,
                    run.modele,
                    json.dumps(run.parametres, default=str),
                    json.dumps(run.metriques),
                ),
            )
            ids_themes = {}
            for theme in run.themes:
                (ids_themes[theme.numero],) = curseur.execute(
                    """
                    INSERT INTO themes (run_id, numero, nom, mots_cles, taille)
                    VALUES (%s, %s, %s, %s, %s) RETURNING id
                    """,
                    (run.run_id, theme.numero, theme.nom, theme.mots_cles, theme.taille),
                ).fetchone()
            curseur.executemany(
                "INSERT INTO articles_themes (run_id, article_id, theme_id) VALUES (%s, %s, %s)",
                [
                    (run.run_id, article_id, ids_themes.get(numero))
                    for article_id, numero in run.affectations
                ],
            )

    def themes_du_jour(self) -> list[tuple]:
        return self.connexion.execute(
            """
            SELECT run_id, fenetre_debut, fenetre_fin, numero, nom, mots_cles, taille
            FROM themes_du_jour ORDER BY taille DESC, numero
            """
        ).fetchall()
