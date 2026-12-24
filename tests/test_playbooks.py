"""A finished job becomes a recipe, and the recipe runs again with other files, checks its outputs and resumes."""

from pathlib import Path

import pytest

from atlas_hoard.project_catalogue import CatalogueWorkspace
from atlas_hoard.store import StoreError


@pytest.fixture
def store(tmp_path):
    store = CatalogueWorkspace(tmp_path / "metadata", tmp_path / "disk")
    yield store
    store.close()


def save(store, project, relative, content):
    path = Path(project["shared_path"]).parent / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return store.dispatch("atlas_file_register", {"project_id": project["id"], "relative_path": relative})["file"]


def finished_job(store):
    project = store.dispatch("atlas_project_create", {"name": "Synthetic January", "goal": "Monthly summary"})["project"]
    sales = save(store, project, "shared/sales.csv", "id,units\n1,5\n")
    clean = save(store, project, "shared/clean.csv", "id,units,checked\n1,5,yes\n")
    report = save(store, project, "shared/report.txt", "Total: 5")
    for source, output, operation in ((sales, clean, "Clean rows"), (clean, report, "Write summary")):
        store.dispatch("atlas_derived_publish", {
            "project_id": project["id"], "source_ids": [source["id"]], "source_revisions": {source["id"]: source["revision"]},
            "output_id": output["id"], "recipe": {"operation": operation, "version": "1", "tone": "plain"}})
    return project


def test_a_finished_job_runs_again_with_other_data_and_resumes(store):
    playbook = store.dispatch("atlas_playbook_from_project", {"project_id": finished_job(store)["id"]})["playbook"]
    entry, = playbook["inputs"]
    first, second = playbook["steps"]
    assert [first["title"], second["title"]] == ["Clean rows", "Write summary"] and second["uses"] == [first["key"]]
    assert first["checks"]["columns"] == ["id", "units", "checked"] and entry["checks"]["columns"] == ["id", "units"]

    project = store.dispatch("atlas_project_create", {"name": "Synthetic February"})["project"]
    wrong = save(store, project, "shared/other.csv", "id,price\n1,5\n")
    args = {"id": playbook["id"], "project_id": project["id"], "name": "February"}
    refused = store.dispatch("atlas_playbook_start", {**args, "inputs": {entry["key"]: wrong["id"]}})
    assert refused["state"] == "input_rejected" and refused["problems"][0]["expected"] == ["units"]
    sales = save(store, project, "shared/sales.csv", "id,units\n1,8\n")
    run = store.dispatch("atlas_playbook_start", {**args, "inputs": {entry["key"]: sales["id"]}})["run"]
    assert [step["state"] for step in run["steps"]] == ["ready", "waiting"]
    with pytest.raises(StoreError, match="finish the earlier steps"):
        store.dispatch("atlas_run_step_done", {"id": run["id"], "step": second["key"]})

    output = Path(run["steps"][0]["folder"]) / "clean.csv"
    output.write_text("id,units\n1,8\n", encoding="utf-8")
    run = store.dispatch("atlas_run_step_done", {"id": run["id"]})["run"]
    assert run["steps"][0]["state"] == "failed" and run["steps"][0]["problems"][0]["expected"] == ["checked"]
    output.write_text("id,units,checked\n1,8,yes\n", encoding="utf-8")
    run = store.dispatch("atlas_run_step_done", {"id": run["id"]})["run"]
    assert [step["state"] for step in run["steps"]] == ["done", "ready"] and run["next"] == second["key"]
    guide = (Path(run["folder"]) / "ENCARGO.md").read_text(encoding="utf-8")
    assert "[x] **1. Clean rows**" in guide and "[ ] **2. Write summary**" in guide

    (Path(run["steps"][1]["folder"]) / "report.txt").write_text("Total: 8", encoding="utf-8")
    finished = store.dispatch("atlas_run_step_done", {"id": run["id"]})
    assert finished["state"] == "finished"
    impact = store.dispatch("atlas_file_impact", {"file_id": sales["id"]})
    assert [(item["detail"], item["state"]) for item in impact["items"]] == [("Clean rows", "current")]

    Path(sales["path"]).write_text("id,units\n1,9\n", encoding="utf-8")
    again = store.dispatch("atlas_run", {"id": run["id"]})["run"]
    assert [step["state"] for step in again["steps"]] == ["stale", "stale"] and again["next"] == first["key"]
    listed, = store.dispatch("atlas_runs", {"project_id": project["id"]})["runs"]
    assert (listed["done"], listed["total"]) == (0, 2)


def test_a_recipe_written_by_hand_only_uses_what_comes_before(store):
    project = store.dispatch("atlas_project_create", {"name": "Synthetic"})["project"]
    recipe = {"project_id": project["id"], "name": "Letter", "inputs": [{"label": "Notes"}],
              "steps": [{"title": "Draft", "uses": ["review"]}, {"title": "Review"}]}
    with pytest.raises(StoreError, match="comes later"):
        store.dispatch("atlas_playbook_save", recipe)
    recipe["steps"][0].pop("uses")
    saved = store.dispatch("atlas_playbook_save", recipe)["playbook"]
    assert [step["uses"] for step in saved["steps"]] == [["notes"], ["draft"]]


def test_a_recipe_can_be_saved_again_as_it_was_read(store):
    project = finished_job(store)
    made = store.dispatch("atlas_playbook_save", {"project_id": project["id"], "name": "Two steps", "inputs": [{"label": "Notes"}], "steps": [{"title": "Review"}, {"title": "Choose"}]})["playbook"]
    store.dispatch("atlas_playbook_remove", {"id": made["id"]})
    again = store.dispatch("atlas_playbook_save", {"project_id": project["id"], **{k: made[k] for k in ("name", "goal", "inputs", "steps")}})["playbook"]
    assert again["steps"] == made["steps"] and again["inputs"] == made["inputs"]
