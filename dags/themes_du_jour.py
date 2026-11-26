"""Thèmes du jour : un run de regroupement chaque matin, avant l'édition de 7 h.

Il lit articles_propres, remplie par le nettoyage du TD 4. Le nettoyage doit tourner
dans le DAG collecte_flux, juste après chaque collecte : le passage de 5 h 30 se termine
au plus tard à 5 h 55 (dagrun_timeout de 25 min), donc à 6 h les articles propres de la
nuit sont en base.
"""

from datetime import timedelta

import pendulum
from airflow.sdk import dag, task


@dag(
    dag_id="themes_du_jour",
    schedule="0 6 * * *",
    start_date=pendulum.datetime(2026, 10, 23, tz="Europe/Paris"),
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=45),
    default_args={"retries": 1, "retry_delay": timedelta(minutes=5)},
    tags=["themes", "mlops"],
)
def themes_du_jour():
    @task
    def regrouper() -> dict:
        from gazette.journal import configurer
        from gazette.regroupement import executer_depuis_environnement

        configurer()
        return executer_depuis_environnement()

    @task(retries=0)
    def verifier(bilan: dict) -> None:
        """Rougit l'exécution s'il n'y a pas eu de thèmes : quelqu'un doit le voir."""
        if bilan["statut"] != "ok":
            raise RuntimeError(
                f"Pas de thèmes aujourd'hui ({bilan['statut']}) : "
                f"{bilan['nb_articles']} articles propres dans la fenêtre"
            )
        if bilan["nb_themes"] == 0:
            raise RuntimeError("Regroupement sans aucun thème : tout est classé en bruit")

    verifier(regrouper())


themes_du_jour()
