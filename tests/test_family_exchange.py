"""What Atlas gives and takes, the changes it keeps apart, and the jobs whose steps do themselves through the Hub."""

import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

import pytest

from atlas_hoard import materials, proposals as proposed
from atlas_hoard.contracts import catalogue
from atlas_hoard.file_text import table_document, write_table
from atlas_hoard.project_catalogue import CatalogueWorkspace
from atlas_hoard.server import make_server
from atlas_hoard.store import StoreError

TABLE = "Faro;Desde;Visita\nPunta Candela;1998;\"14/12\"\nCabo Merla;1989;\nIsla Roya;2006;20/01\n"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HOARD_EVENTS", "0")
    store = CatalogueWorkspace(tmp_path / "metadata", tmp_path / "disk")
    yield store
    store.stop_workers()
    for worker in list(store._workers.values()):
        worker.join(5)
    store.close()


@pytest.fixture
def project(store):
    return store.dispatch("atlas_project_create", {"name": "La sal y el faro"})["project"]


def save(store, project, name, content):
    path = Path(project["shared_path"]) / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return store.dispatch("atlas_file_register", {"project_id": project["id"], "relative_path": "shared/" + name})["file"]


# ---- writing ---------------------------------------------------------------------------------------------------------
def test_a_write_keeps_what_there_was_and_the_way_it_was_written(store, project):
    file = save(store, project, "guion.txt", b"\xef\xbb\xbfUno.\r\nDos.\r\n")
    done = store.dispatch("atlas_file_write", {"file_id": file["id"], "text": "Uno.\nTres.\n", "revision": file["revision"]})
    path = Path(file["path"])
    assert path.read_bytes() == b"\xef\xbb\xbfUno.\r\nTres.\r\n" and done["changed"]
    assert store.dispatch("atlas_file_revision", {"file_id": file["id"], "revision": file["revision"]})["kept"]
    with pytest.raises(StoreError):
        store.dispatch("atlas_file_write", {"file_id": file["id"], "text": "Otra", "revision": file["revision"]})
    assert not store.dispatch("atlas_file_write", {"file_id": file["id"], "text": "Uno.\nTres.\n"})["changed"]


def test_only_the_rows_that_change_are_written_again():
    def change(table):
        table["rows"][1]["cells"]["Desde"] = "1991"
        table["rows"].insert(1, {"id": "La Mola", "cells": {"Faro": "La Mola", "Visita": "a; b"}})
    assert write_table(TABLE, ".csv", change) == \
        "Faro;Desde;Visita\nPunta Candela;1998;\"14/12\"\nLa Mola;;\"a; b\"\nCabo Merla;1991;\nIsla Roya;2006;20/01\n"
    assert [r["id"] for r in table_document("a,b\n1,2\n1,3\n", ".csv")["rows"]] == ["fila 1", "fila 2"]


# ---- proposals -------------------------------------------------------------------------------------------------------
def test_a_text_and_a_table_are_proposed_by_sentences_and_cells(store, project):
    text, table = save(store, project, "guion.md", "Quedan once fareros. La luz era vieja.\n"), save(store, project, "faros.csv", TABLE)
    proposals = proposed.build(store, catalogue(common=False))
    pid = proposals.open(f"hoard://atlas/file/{text['id']}", "Corrige", session="s")["id"]
    for file, new in ((text, "Quedan doce fareros. La luz era vieja.\n"), (table, TABLE.replace("1989", "1991").replace("20/01", "21/01"))):
        proposals.plan("atlas_file_write", {"file_id": file["id"], "text": new}, write=True, session="s")()
    changes = {c["path"]: c for c in proposals.get(pid)["changes"]}
    assert set(changes) == {"text", "rows/Cabo Merla/cells/Desde", "rows/Isla Roya/cells/Visita"}
    assert Path(text["path"]).read_text() == "Quedan once fareros. La luz era vieja.\n"
    proposals.decide(pid, keep=[changes["text"]["id"], changes["rows/Cabo Merla/cells/Desde"]["id"]], discard=[changes["rows/Isla Roya/cells/Visita"]["id"]])
    assert "doce" in Path(text["path"]).read_text()
    assert Path(table["path"]).read_text() == TABLE.replace("1989", "1991")
    proposals.undo(pid, [changes["rows/Cabo Merla/cells/Desde"]["id"]])
    assert Path(table["path"]).read_text() == TABLE
    proposals.close()


# ---- over HTTP -------------------------------------------------------------------------------------------------------
@pytest.fixture
def web(store):
    server = make_server(store, "secret")
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def ask(path, body=None, **headers):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}{path}", json.dumps(body).encode() if body is not None else None,
                                         {"Authorization": "Bearer secret", **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                return answer.status, answer.read(), answer.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    yield ask
    server.shutdown()
    server.server_close()


def test_what_an_agent_writes_at_once_is_taken_back_over_a_later_edit(store, project, web):
    file = save(store, project, "guion.md", "Quedan once fareros. La luz era vieja. El mar, no.\n")
    who = {"X-Agent-Id": "cursor", "X-Agent-Session": "s1"}
    ask = lambda path, body=None, **headers: json.loads(web(path, body, **headers)[1])  # noqa: E731
    call = lambda tool, **args: ask("/api/agent/call", {"name": tool, "caller": "hub", "arguments": args, "reason": "Corrige la cuenta"}, **who)  # noqa: E731
    assert call("atlas_file_write", file_id=file["id"], text="Quedan doce fareros. La luz era vieja. El mar, no.\n")["ok"]
    call("atlas_project_update", project_id=project["id"], goal="Doce fareros")
    call("atlas_projects")
    goal, line = ask("/api/agent/changes")["changes"]
    assert (line["agent"], line["session"], line["reason"], [(s["before"], s["after"]) for s in line["steps"]]) == \
        ("cursor", "s1", "Corrige la cuenta", [("Quedan once fareros.", "Quedan doce fareros.")])
    assert [(s["path"], s["after"]) for s in goal["steps"]] == [("goal", "Doce fareros")]
    assert {goal["undo"], line["undo"]} == {"yes"}
    store.dispatch("atlas_file_write", {"file_id": file["id"], "text": "Quedan doce fareros. La luz era vieja. El mar, tampoco.\n"}, "ui")
    select = {"session": "s1"}
    plan = ask("/api/agent/changes/plan", {"select": select})
    done = ask("/api/agent/changes/apply", {"op": "x", "select": select, "digest": plan["digest"]})
    assert done["complete"], done
    assert Path(file["path"]).read_text(encoding="utf-8") == "Quedan once fareros. La luz era vieja. El mar, tampoco.\n"
    assert store.project_get({"project_id": project["id"]}, "ui")["project"]["goal"] == ""
    assert web("/api/agent/changes", Authorization="Bearer nada")[0] in (401, 403)


def test_the_routes_of_the_family(store, project, web):
    image, audio = save(store, project, "a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 40), save(store, project, "b.mp3", bytes(range(200)))
    status, body, _ = web("/api/family/things?type=image")
    assert status == 200 and [t["title"] for t in json.loads(body)["things"]] == ["a.png"]
    status, body, _ = web(f"/api/family/material?uri=hoard://atlas/file/{image['id']}")
    assert json.loads(body)["type"] == "image/png" and json.loads(body)["path"] == image["path"]
    assert web(f"/api/family/material?uri=hoard://atlas/file/{image['id']}&type=audio/wav")[0] == 406
    assert web("/api/family/material?uri=hoard://atlas/file/none")[0] == 404
    status, body, headers = web(f"/api/family/material?uri=hoard://atlas/file/{audio['id']}&raw=1", Range="bytes=10-19")
    assert status == 206 and body == bytes(range(10, 20)) and headers["Content-Range"] == "bytes 10-19/200"
    assert json.loads(web(f"/api/family/things/preview?uri=hoard://atlas/project/{project['id']}")[1])["blocks"][0]["as"] == "gallery"
    status, body, _ = web("/api/agent/call", {"name": "atlas_project_update", "caller": "hub", "mode": "propose", "arguments": {"project_id": project["id"], "goal": "Once fareros"}})
    answer = json.loads(body)["result"]
    assert answer["proposal"]["pending"] == 1 and store.project_get({"project_id": project["id"]}, "ui")["project"]["goal"] == ""
    pid = answer["proposal"]["id"]
    assert json.loads(web(f"/api/family/proposals/{pid}/decide", {"keep": "all"})[1])["kept"]
    assert store.project_get({"project_id": project["id"]}, "ui")["project"]["goal"] == "Once fareros"
    assert web("/api/family/proposals.js")[0] == 200


# ---- receiving -------------------------------------------------------------------------------------------------------
def test_what_arrives_keeps_its_origin_and_is_not_saved_twice(store, project, tmp_path):
    source = tmp_path / "informe.pdf"
    source.write_bytes(b"%PDF-1.4 x")
    args = {"project_id": project["id"], "path": str(source), "title": "Informe", "origin": {"uri": "hoard://coase/report/7", "revision": "r-1"}}
    file = store.dispatch("atlas_material_save", args)["file"]
    assert file["relative_path"] == "shared/Informe.pdf"
    assert store.dispatch("atlas_file_deliveries", {"file_id": file["id"]})["deliveries"][0]["details"]["origin"]["uri"] == "hoard://coase/report/7"
    assert store.dispatch("atlas_material_save", args)["already"]
    source.write_bytes(b"%PDF-1.4 y")
    assert store.dispatch("atlas_material_save", args)["file"]["relative_path"] == "shared/Informe (2).pdf"
    link = store.dispatch("atlas_material_save", {"project_id": project["id"], "url": "https://faros.example/1"})["file"]
    ref = materials.fm.Ref("atlas", "file", link["id"])
    assert materials.Materials(store).export(ref, "link/url")["url"] == "https://faros.example/1"


# ---- steps that do themselves ----------------------------------------------------------------------------------------
class FakeHub:
    """Turns any text into upper case, one step per conversion."""

    def __init__(self, store, folder):
        self.store, self.folder, self.calls, self.fail = store, folder, [], ""

    def __call__(self, path, body=None, timeout=60):
        if path == "/api/materials/convert":
            if body.get("route") == "gone":
                return False, "no such route"
            self.calls.append(body)
            return True, {"ok": True, "id": f"mat-{len(self.calls)}", "state": "running"}
        if path.startswith("/api/materials/convert?id="):
            if self.fail:
                return True, {"ok": True, "state": "failed", "error": self.fail}
            body = self.calls[int(path.rsplit("-", 1)[1]) - 1]
            file = self.store.file_text({"file_id": body["uri"].rsplit("/", 1)[1]}, "ui")
            out = self.folder / "resultado.txt"
            out.write_text(file["text"].upper())
            return True, {"ok": True, "state": "done", "result": {"path": str(out), "type": "text/plain", "title": "Resultado"}}
        raise AssertionError(path)


@pytest.fixture
def job(store, project, tmp_path, monkeypatch):
    monkeypatch.setattr("atlas_hoard.run_worker.POLL_S", 0.01)
    hub = FakeHub(store, tmp_path)
    monkeypatch.setattr(store, "hub", hub)
    notes = save(store, project, "notas.txt", "se empieza por zaragoza\n")
    playbook = store.dispatch("atlas_playbook_save", {"project_id": project["id"], "name": "Acta", "inputs": [{"key": "notas", "label": "Notas"}], "steps": [
        {"key": "grande", "title": "Pasar a mayúsculas", "make": {"to": "text/plain", "route": "gone"}, "checks": {"contains": ["ZARAGOZA"]}},
        {"key": "copia", "title": "Otra vez", "make": "text/plain"},
        {"key": "mirar", "title": "Mirarlo"}]})["playbook"]
    return hub, notes, playbook


def test_a_job_does_its_steps_and_stops_where_a_person_is_needed(store, job):
    hub, notes, playbook = job
    run = store.dispatch("atlas_playbook_start", {"id": playbook["id"], "inputs": {"notas": notes["id"]}})["run"]
    run = store.dispatch("atlas_run_work", {"id": run["id"], "wait_s": 10})["run"]
    assert [s["state"] for s in run["steps"]] == ["done", "done", "ready"] and run["work"]["state"] == "person"
    assert Path(run["steps"][1]["result"]["path"]).read_text() == "SE EMPIEZA POR ZARAGOZA\n"
    # The first input changes: both steps are done again, over the same files, and what there was is kept.
    first = run["steps"][0]["result"]
    Path(notes["path"]).write_text("se empieza por zaragoza y getafe\n")
    run = store.dispatch("atlas_run_work", {"id": run["id"], "wait_s": 10})["run"]
    again = run["steps"][0]["result"]
    assert again["file_id"] == first["file_id"] and again["revision"] != first["revision"] and len(hub.calls) == 4
    assert store.dispatch("atlas_file_revision", {"file_id": first["file_id"], "revision": first["revision"]})["kept"]


def test_a_problem_is_said_and_the_job_goes_on_from_there(store, job):
    hub, notes, playbook = job
    hub.fail = "Cicero no se ha podido arrancar"
    run = store.dispatch("atlas_playbook_start", {"id": playbook["id"], "inputs": {"notas": notes["id"]}})["run"]
    run = store.dispatch("atlas_run_work", {"id": run["id"], "wait_s": 10})["run"]
    assert run["work"] == {"state": "failed", "step": "grande", "error": hub.fail, "since": run["work"]["since"]}
    hub.fail = ""
    assert store.dispatch("atlas_run_work", {"id": run["id"], "wait_s": 10})["run"]["work"]["state"] == "person"


def test_a_followed_job_does_itself_again_when_the_input_changes(store, job, monkeypatch):
    monkeypatch.setattr("atlas_hoard.run_worker.FOLLOW_S", 0.05)
    hub, notes, playbook = job
    run = store.dispatch("atlas_playbook_start", {"id": playbook["id"], "inputs": {"notas": notes["id"]}, "follow": True})["run"]
    store.dispatch("atlas_run_work", {"id": run["id"], "wait_s": 10})
    monkeypatch.setattr(store._closing, "wait", lambda seconds, wait=store._closing.wait: wait(min(seconds, 0.05)))
    store.resume_runs()
    time.sleep(0.3)
    Path(notes["path"]).write_text("se empieza por zaragoza y vitoria\n")
    for _ in range(100):
        time.sleep(0.05)
        run = store.dispatch("atlas_run", {"id": run["id"]})["run"]
        if run["steps"][1]["state"] == "done" and "VITORIA" in Path(run["steps"][1]["result"]["path"]).read_text():
            break
    assert "VITORIA" in Path(run["steps"][1]["result"]["path"]).read_text() and run["work"]["follow"]


def test_the_manifest_declares_only_tools_that_exist():
    manifest = json.loads(materials.MANIFEST.read_text(encoding="utf-8"))["x-family"]
    tools = {t["name"]: t["inputSchema"].get("properties", {}) for t in catalogue()}
    found = materials.fm.read_declaration(manifest, app="atlas")
    assert not found["errors"]
    for entry in [*found["accepts"], *found["delivers"]]:
        assert set(entry["args"]) <= set(tools[entry["tool"]]), entry["tool"]
