"""Le traceur MLflow, sur un dossier local. Lancé en CI, où MLflow est installé."""

import pytest

mlflow = pytest.importorskip("mlflow")

from gazette.suivi import TraceurMlflow  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", (tmp_path / "mlruns").as_uri())
    return mlflow.tracking.MlflowClient()


def test_un_run_mlflow_garde_parametres_metriques_et_artefacts(client):
    with TraceurMlflow(experience="test").run("essai") as run:
        run.parametres({"umap.graine": 42, "donnees.nb_articles": 11})
        run.etiquettes({"modele.nom": "factice"})
        run.metriques({"nb_themes": 3, "silhouette": None})
        run.artefact_json("themes.json", [{"nom": "tempête · austen"}])
        run.artefact_texte("affectations.csv", "article_id,theme\na01,0\n")

    lu = client.get_run(run.id)
    assert lu.info.status == "FINISHED"
    assert lu.data.params == {"umap.graine": "42", "donnees.nb_articles": "11"}
    assert lu.data.metrics == {"nb_themes": 3.0}
    assert lu.data.tags["modele.nom"] == "factice"
    assert {f.path for f in client.list_artifacts(run.id)} == {"themes.json", "affectations.csv"}


def test_un_run_qui_plante_est_marque_failed(client):
    with pytest.raises(RuntimeError), TraceurMlflow(experience="test").run("essai") as run:
        raise RuntimeError("panne")

    assert client.get_run(run.id).info.status == "FAILED"
