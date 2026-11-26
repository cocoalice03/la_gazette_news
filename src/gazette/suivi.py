"""Traçage des runs dans MLflow : données, paramètres, métriques, artefacts.

Le serveur MLflow est donné par la variable MLFLOW_TRACKING_URI (http://mlflow:5000
dans docker-compose). L'interface est sur http://localhost:5001.
"""

import json
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Protocol

EXPERIENCE = "themes-du-jour"


class Run(Protocol):
    id: str

    def parametres(self, valeurs: dict[str, object]) -> None: ...

    def etiquettes(self, valeurs: dict[str, str]) -> None: ...

    def metriques(self, valeurs: dict[str, float | int | None]) -> None: ...

    def artefact_json(self, chemin: str, contenu: object) -> None: ...

    def artefact_texte(self, chemin: str, contenu: str) -> None: ...


class Traceur(Protocol):
    def run(self, nom: str) -> AbstractContextManager[Run]: ...


class RunMlflow:
    def __init__(self, run_id: str):
        self.id = run_id

    def parametres(self, valeurs):
        import mlflow

        mlflow.log_params({cle: str(valeur) for cle, valeur in valeurs.items()})

    def etiquettes(self, valeurs):
        import mlflow

        mlflow.set_tags(valeurs)

    def metriques(self, valeurs):
        import mlflow

        mlflow.log_metrics({cle: float(v) for cle, v in valeurs.items() if v is not None})

    def artefact_json(self, chemin, contenu):
        import mlflow

        mlflow.log_text(json.dumps(contenu, ensure_ascii=False, indent=2, default=str), chemin)

    def artefact_texte(self, chemin, contenu):
        import mlflow

        mlflow.log_text(contenu, chemin)


class TraceurMlflow:
    def __init__(self, experience: str = EXPERIENCE):
        self.experience = experience

    @contextmanager
    def run(self, nom: str) -> Iterator[RunMlflow]:
        """Un run MLflow. S'il lève une exception, MLflow le marque FAILED."""
        import mlflow

        mlflow.set_experiment(self.experience)
        with mlflow.start_run(run_name=nom) as actif:
            yield RunMlflow(actif.info.run_id)
