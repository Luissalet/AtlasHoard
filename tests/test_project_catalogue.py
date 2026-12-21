"""Cover project catalogue features through the same HTTP and MCP handlers as the UI."""

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

import pytest

from atlas_hoard.hoard_link import family, fam_related
from atlas_hoard.project_catalogue import CatalogueWorkspace
from atlas_hoard.file_delivery import make_server


@pytest.fixture
def catalogue(tmp_path, monkeypatch):
    monkeypatch.setitem(family._state, "enabled", False)
    monkeypatch.setattr(fam_related, "related", lambda **args: {"ok": True, "apps": []})
    data = tmp_path / "metadata"
    store = CatalogueWorkspace(data, tmp_path / "disk")
    server = make_server(store, "fixture-token")
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    base = f"http://localhost:{server.server_port}"
    token = data / "test-token"
    token.write_text("fixture-token", encoding="utf-8")
    try:
        yield store, base, token
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        store.close()


def mcp_call(base, token, name, arguments):
    message = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": arguments}})
    bridge = Path(__file__).resolve().parents[1] / "mcp_server.py"
    completed = subprocess.run(
        [sys.executable, str(bridge)], input=message + "\n", encoding="utf-8", capture_output=True,
        check=True, timeout=15, env={**os.environ, "ATLAS_URL": base, "ATLAS_TOKEN_FILE": str(token)},
    )
    reply = json.loads(completed.stdout)["result"]
    assert not reply["isError"], reply
    return json.loads(reply["content"][0]["text"])


@pytest.fixture
def headless():
    api = pytest.importorskip("playwright.sync_api")
    with api.sync_playwright() as playwright:
        options = {"headless": True}
        if os.environ.get("ATLAS_TEST_CHROMIUM"):
            options["executable_path"] = os.environ["ATLAS_TEST_CHROMIUM"]
        elif not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Playwright Chromium is not installed")
        browser = playwright.chromium.launch(**options)
        try:
            yield browser
        finally:
            browser.close()


def test_discover_and_register_files_from_the_folder(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example collection"})["project"]
    for name in ("alpha.txt", "beta.txt"):
        (Path(project["shared_path"]) / name).write_text("Example", encoding="utf-8")
    args = {"project_id": project["id"]}
    assert mcp_call(base, token, "atlas_files_discover", args)["relative_paths"] == [
        "shared/alpha.txt", "shared/beta.txt",
    ]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_role("button", name="Buscar archivos sin registrar").click()
    page.get_by_role("checkbox", name="shared/alpha.txt", exact=True).check()
    page.get_by_role("button", name="Registrar seleccionados").click()
    page.get_by_text("Archivos registrados: 1.", exact=True).wait_for()
    files = mcp_call(base, token, "atlas_files_search", args)["files"]
    assert [file["relative_path"] for file in files] == ["shared/alpha.txt"]
    assert mcp_call(base, token, "atlas_files_discover", args)["relative_paths"] == ["shared/beta.txt"]

    retry = mcp_call(base, token, "atlas_files_register_batch", {
        **args, "relative_paths": ["shared/alpha.txt", "shared/vanished.txt"],
    })
    assert retry["files"][0]["id"] == files[0]["id"]
    assert [error["relative_path"] for error in retry["errors"]] == ["shared/vanished.txt"]


def test_search_files_across_projects_and_open_the_exact_hit(catalogue, headless):
    store, base, token = catalogue
    for sphere, name in (("personal", "Paper models"), ("work", "Office models")):
        project = store.dispatch("atlas_project_create", {"name": name, "sphere": sphere})["project"]
        path = Path(project["shared_path"]) / "sketch.txt"
        path.write_text("Example", encoding="utf-8")
        store.dispatch("atlas_file_register", {
            "project_id": project["id"], "relative_path": "shared/sketch.txt", "title": name + " sketch",
        })

    assert mcp_call(base, token, "atlas_catalogue_search", {"query": "SKETCH", "sphere": "work"})["total"] == 1
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("sketch")
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_text("Results: 2.", exact=True).wait_for()
    assert not page.get_by_label("Scope", exact=True).is_visible()
    page.get_by_text("Filters", exact=True).click()
    page.get_by_label("Scope", exact=True).select_option("work")
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_text("Results: 1.", exact=True).wait_for()
    office_link = page.get_by_role("link", name="Office models sketch")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    office_link.locator("..").get_by_role("button", name="Copy address", exact=True).click()
    page.get_by_text("Address copied.", exact=True).wait_for()
    expected = "hoard://atlas/file/" + office_link.get_attribute("href").split("=")[1]
    assert page.evaluate("navigator.clipboard.readText()") == expected
    office_link.click()
    page.locator("#file-details").get_by_role("heading", name="Office models sketch").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_family_links_persist_and_keep_the_exact_locator(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example collection"})["project"]
    args = {"project_id": project["id"]}
    address = "hoard://example/note/design#page%3A2"
    opened = []

    monkeypatch.setattr(fam_open, "open_target", lambda *args, **kwargs: {
        "ok": True, "url": base, "action": "open", "app": "example", "app_name": "Example", "exact": True,
    })
    monkeypatch.setattr(fam_open, "open_in_app", lambda uri, locator, **kwargs: (
        opened.append((uri, locator)) or {"ok": True, "opened": True, "status": 200}
    ))
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Enlaces guardados de la familia", exact=True).click()
    page.get_by_label("Dirección de la familia").fill(address)
    page.get_by_label("Título del enlace (opcional)").fill("Example design")
    page.get_by_role("button", name="Guardar enlace").click()
    page.get_by_text("Enlace guardado.", exact=True).wait_for()

    result = mcp_call(base, token, "atlas_family_reference_save", {**args, "uri": address})
    assert result["reference"]["title"] == "Example design"
    assert mcp_call(base, token, "atlas_family_references", args)["references"] == [result["reference"]]

    page.reload()
    page.get_by_text("Enlaces guardados de la familia", exact=True).click()
    link = page.get_by_role("link", name="Example design")
    link.click()
    page.wait_for_function("() => !document.querySelector('a.hoard-uri[aria-busy=true]')")
    assert opened == [("hoard://example/note/design", "page:2")]


def test_publish_atlas_references_without_replacing_existing_cards(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example collection"})["project"]
    (Path(project["shared_path"]) / "sketch.txt").write_text("Example", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/sketch.txt",
    })["file"]
    saved = {}
    monkeypatch.setattr(fam_know, "get", lambda uri, **opts: {
        "ok": True, "result": {"items": [saved[uri]] if uri in saved else []},
    })
    monkeypatch.setattr(fam_know, "remember", lambda item, **opts: (
        saved.setdefault(item["uri"], item) and {"ok": True}
    ))

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Memoria central", exact=True).click()
    page.get_by_role("button", name="Publicar referencia").click()
    page.get_by_text("La referencia está en la memoria central.", exact=True).wait_for()
    project_uri = "hoard://atlas/project/" + project["id"]
    assert saved[project_uri]["title"] == "Example collection"

    args = {"project_id": project["id"], "file_id": file["id"]}
    assert mcp_call(base, token, "atlas_memory_publish", args)["state"] == "available"
    saved[file["uri"]]["title"] = "Already catalogued"
    assert mcp_call(base, token, "atlas_memory_publish", args)["title"] == "Already catalogued"
    assert mcp_call(base, token, "atlas_memory_status", args)["uri"] == file["uri"]
    assert saved[file["uri"]]["scope"]["project"] == project["id"]
    anchor = store.dispatch("atlas_anchor_create", {
        "file_id": file["id"], "kind": "text", "selector": {"quote": "Example"}, "label": "Example place",
    })["anchor"]
    page.reload()
    page.get_by_text("Memoria central", exact=True).click()
    page.get_by_label("Elemento que se va a compartir").select_option("anchor:" + anchor["id"])
    page.get_by_role("button", name="Publicar referencia").click()
    page.get_by_text("La referencia está en la memoria central.", exact=True).wait_for()
    assert saved[anchor["uri"]]["title"] == "Example place"


def test_recently_opened_recovers_a_file_after_returning_to_the_project(catalogue, headless):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example collection"})["project"]
    (Path(project["shared_path"]) / "sketch.txt").write_text("Example", encoding="utf-8")
    store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/sketch.txt",
    })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.locator("#files tbody tr").first.click()
    page.locator("#file-details").get_by_role("heading", name="sketch.txt").wait_for()
    page.goto(base)
    page.get_by_text("Abiertos recientemente", exact=True).click()
    page.get_by_role("link", name="sketch.txt", exact=True).click()
    page.locator("#file-details").get_by_role("heading", name="sketch.txt").wait_for()


def test_create_study_card_with_a_link_back_to_atlas(catalogue, headless, monkeypatch):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example collection"})["project"]
    deliveries = []

    def accept(app, tool, args, **opts):
        deliveries.append((app, tool, args))
        return {"ok": True, "result": {"created": 1}}

    monkeypatch.setattr(family, "call", accept)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Crear una tarjeta de estudio", exact=True).click()
    page.get_by_label("Pregunta", exact=True).fill("Example front")
    page.get_by_label("Respuesta", exact=True).fill("Example back")
    page.get_by_role("button", name="Crear tarjeta en Hypatia").click()
    page.get_by_text("Tarjeta creada en Hypatia.", exact=True).wait_for()
    expected = "hoard://atlas/project/" + project["id"]
    assert deliveries == [("hypatia", "cards_add", {
        "deck": "Example collection", "cards": [{
            "front": "Example front", "back": "Example back",
            "source": "Example collection", "source_ref": expected,
        }],
    })]
    response = mcp_call(base, token, "atlas_study_card_create", {
        "project_id": project["id"], "deck": "Example subject", "front": "One", "back": "Two",
    })
    assert response["state"] == "created" and response["source_ref"] == expected


def test_relink_moved_file_from_its_card(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    original = Path(project["shared_path"]) / "sketch.txt"
    original.write_text("Example line", encoding="utf-8")
    initial = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/sketch.txt",
    })["file"]
    anchor = store.dispatch("atlas_anchor_create", {
        "file_id": initial["id"], "kind": "text", "selector": {"quote": "Example line"},
    })["anchor"]
    original.rename(original.with_name("relocated.txt"))

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?file=" + initial["id"])
    page.get_by_text("Recuperar archivo movido", exact=True).click()
    page.locator("#atlas-relink-paths option[value='shared/relocated.txt']").wait_for(state="attached")
    page.get_by_label("Nueva ruta dentro del proyecto").fill("shared/relocated.txt")
    page.get_by_role("button", name="Actualizar ubicación").click()
    page.get_by_text("Ubicación actualizada.", exact=True).wait_for()

    resolved = mcp_call(base, token, "atlas_file_resolve", {"file_id": initial["id"]})["file"]
    assert resolved["id"] == initial["id"]
    assert resolved["uri"] == initial["uri"]
    assert resolved["revision"] == initial["revision"]
    assert resolved["relative_path"] == "shared/relocated.txt"
    still_open = mcp_call(base, token, "atlas_anchor_resolve", {"anchor_id": anchor["id"]})
    assert still_open["open"]["viewable"]
    assert still_open["open"]["path"] == resolved["path"]


def test_find_a_family_item_and_save_its_exact_address(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know, fam_open

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory", "sphere": "work"})["project"]
    args = {"project_id": project["id"]}
    recalled, opened = [], []

    def recall(query, **options):
        recalled.append((query, options["scope"]))
        return {"ok": True, "result": {"hits": [{
            "uri": "hoard://example/note/design", "title": "Example design",
            "locator": "section:overview", "snippet": "An invented reference for the catalogue.",
        }]}}

    monkeypatch.setattr(fam_know, "recall", recall)
    monkeypatch.setattr(fam_open, "open_target", lambda *args, **kwargs: {
        "ok": True, "url": base, "action": "open", "app": "example", "app_name": "Example", "exact": True,
    })
    monkeypatch.setattr(fam_open, "open_in_app", lambda uri, locator, **kwargs: (
        opened.append((uri, locator)) or {"ok": True, "opened": True, "status": 200}
    ))
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Enlaces guardados de la familia", exact=True).click()
    page.get_by_label("Buscar en la familia").fill("design")
    page.get_by_role("button", name="Buscar en la memoria").click()
    page.get_by_text("An invented reference for the catalogue.", exact=True).wait_for()
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.endswith("/api/family/open")):
        page.get_by_role("link", name="Example design").click()
    page.get_by_role("button", name="Guardar en el proyecto").click()
    page.get_by_text("Enlace guardado desde la búsqueda.", exact=True).wait_for()

    expected = {"uri": "hoard://example/note/design", "locator": "section:overview", "title": "Example design"}
    assert mcp_call(base, token, "atlas_family_references", args)["references"] == [expected]
    assert mcp_call(base, token, "atlas_family_search", {**args, "query": "design"})["items"][0]["locator"] == expected["locator"]
    assert recalled == [("design", {"sphere": "work"})] * 2
    assert opened == [(expected["uri"], expected["locator"])]


def test_project_shortcuts_open_and_focus_the_destination_at_390px(catalogue, headless):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    page = headless.new_page(viewport={"width": 390, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.locator("#project-review").wait_for(state="attached")
    page.get_by_role("button", name="Buscar o hacer").click()
    page.keyboard.type("buscar en la familia")
    page.get_by_text("Buscar en la familia", exact=True).last.click()
    page.wait_for_function("document.querySelector('#atlas-family-links').open")
    assert page.locator("#atlas-family-links").evaluate("(el) => el.contains(document.activeElement)")
    page.get_by_role("button", name="Volver").click()
    assert not page.locator("#inspector").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_project_shortcut_focuses_the_saved_sets_search(catalogue, headless):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic selection"})["project"]
    args = {"project_id": project["id"]}
    (Path(project["shared_path"]) / "notes.txt").write_bytes(b"Example notes")
    file = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/notes.txt"})["file"]
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Example set", "file_ids": [file["id"]],
    })["set"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    address = base + "/?" + urlencode({"project": project["id"]})
    page.goto(address)
    nav = page.get_by_role("navigation", name="Project shortcuts", exact=True)
    nav.get_by_role("button", name="Open saved sets", exact=True).click()
    search = page.get_by_role("searchbox", name="Search saved sets", exact=True)
    search.wait_for()
    assert search.evaluate("(input) => input === document.activeElement")
    page.get_by_text(saved["name"], exact=True).wait_for()
    assert page.url == address
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_project_attention_links_missing_files_and_affected_results(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    files = {}
    for name in ("source.txt", "render.txt", "missing.txt"):
        (folder / name).write_text("Example", encoding="utf-8")
        files[name] = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/" + name})["file"]
    source = files["source.txt"]
    output = files["render.txt"]
    store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"]], "source_revisions": {source["id"]: source["revision"]},
        "output_id": output["id"], "recipe": {"operation": "example", "version": "1"},
    })
    (folder / "missing.txt").unlink()
    (folder / "source.txt").write_text("A different example", encoding="utf-8")
    store.dispatch("atlas_file_resolve", {"file_id": source["id"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Pendientes del proyecto", exact=True).click()
    panel = page.locator("details").filter(has=page.get_by_text("Pendientes del proyecto", exact=True))
    assert panel.get_by_role("link", name="missing.txt").get_attribute("href") == "/?file=" + files["missing.txt"]["id"]
    panel.get_by_text("Origen con una revisión distinta", exact=False).wait_for()
    report = mcp_call(base, token, "atlas_project_attention", args)
    assert [file["id"] for file in report["missing_files"]] == [files["missing.txt"]["id"]]
    result, = report["results_to_review"]
    assert [file["id"] for file in result["changed_inputs"]] == [source["id"]]
    assert result["output"]["id"] == output["id"]
    panel.get_by_role("link", name="render.txt").click()
    page.locator("#file-details").get_by_role("heading", name="render.txt").wait_for()


def test_project_attention_opens_the_recorded_input_and_output_revisions(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic provenance"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    originals = {}
    for name in ("source.txt", "report.txt", "context.txt"):
        (folder / name).write_text(f"First version of {name}", encoding="utf-8")
        file = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
        originals[name] = file
        store.dispatch("atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    source, output, context = originals.values()
    store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"], context["id"]],
        "source_revisions": {file["id"]: file["revision"] for file in (source, context)},
        "output_id": output["id"], "recipe": {"operation": "summary", "version": "1"},
    })
    for name in ("source.txt", "report.txt"):
        (folder / name).write_text(f"Second version of {name}", encoding="utf-8")
        store.dispatch("atlas_file_resolve", {"file_id": originals[name]["id"]})

    report = mcp_call(base, token, "atlas_project_attention", args)
    review, = report["results_to_review"]
    inputs = {entry["id"]: entry for entry in review["inputs"]}
    assert inputs[source["id"]]["state"] == "changed"
    assert inputs[context["id"]]["state"] == "recorded"
    assert review["output_state"] == "changed"
    for entry in [*inputs.values(), review["output"]]:
        assert entry["revision"] == originals[entry["title"]]["revision"]
        assert entry["view_url"] == "/?" + urlencode({"file": entry["id"], "revision": entry["revision"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Pendientes del proyecto", exact=True)
    summary.click()
    panel = summary.locator("..")
    assert panel.get_by_role("link", name="context.txt").get_attribute("href") == inputs[context["id"]]["view_url"]
    assert panel.get_by_role("link", name="report.txt").get_attribute("href") == review["output"]["view_url"]
    panel.get_by_role("link", name="source.txt").click()
    revisions = page.get_by_text("Revisiones y sus derivados", exact=True).locator("..")
    revisions.get_by_text("Revisión conservada en Atlas.", exact=True).wait_for()
    assert revisions.get_by_role("combobox", name="Revisión", exact=True).input_value() == "1"
    revisions.get_by_role("link", name="report.txt").click()
    page.wait_for_url(base + review["output"]["view_url"])
    revisions.get_by_text("Revisión conservada en Atlas.", exact=True).wait_for()
    assert revisions.get_by_role("combobox", name="Revisión", exact=True).input_value() == "1"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_save_related_suggestion_with_its_locator(catalogue, headless, monkeypatch):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    first = {"uri": "hoard://example/note/design", "title": "Synthetic design",
             "locator": None, "app": "example", "kind": "note"}
    second = {"uri": "hoard://example/note/assembly", "title": "Synthetic assembly",
              "locator": "section:overview", "app": "example", "kind": "note"}
    monkeypatch.setattr(fam_related, "related", lambda **args: {
        "ok": True, "apps": [{"app": "example", "name": "Example"}], "items": [first, second],
    })
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.locator("hoard-related").scroll_into_view_if_needed()
    choices = page.get_by_label("Relacionado que se va a guardar")
    choices.select_option(label="Synthetic assembly")
    with page.expect_response(lambda response: response.request.method == "POST"
                              and "family_reference_save" in (response.request.post_data or "")) as saved:
        page.get_by_role("button", name="Guardar relacionado en el proyecto").click()
    assert saved.value.ok, saved.value.json()
    page.get_by_text("Relacionado guardado en el proyecto.", exact=True).wait_for(timeout=3000)
    expected = {key: second[key] for key in ("uri", "title", "locator")}
    assert mcp_call(base, token, "atlas_family_references", {"project_id": project["id"]})["references"] == [expected]


def test_catalogue_search_address_restores_the_results_on_back(catalogue, headless):
    store, base, _ = catalogue
    for sphere, title in (("personal", "Home sketch"), ("work", "Office sketch")):
        project = store.dispatch("atlas_project_create", {"name": title, "sphere": sphere})["project"]
        path = Path(project["shared_path"]) / "sketch.txt"
        path.write_text("Example", encoding="utf-8")
        store.dispatch("atlas_file_register", {
            "project_id": project["id"], "relative_path": "shared/sketch.txt", "title": title,
        })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("sketch")
    page.get_by_text("Filters", exact=True).click()
    page.get_by_label("Scope", exact=True).select_option("work")
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_text("Results: 1.", exact=True).wait_for()
    search_url = page.url
    assert "catalogue=sketch" in search_url and "catalogue_scope=work" in search_url
    page.get_by_role("link", name="Office sketch").click()
    page.locator("#file-details").get_by_role("heading", name="Office sketch").wait_for()
    page.go_back()
    page.get_by_role("link", name="Office sketch").wait_for()
    assert page.get_by_label("Title or path").input_value() == "sketch"
    assert page.get_by_role("link", name="Home sketch").count() == 0
    assert page.url == search_url


def test_text_preview_opens_inside_the_search_result(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    text = "Invented inventory note"
    path = Path(project["shared_path"]) / "sketch.txt"
    path.write_text(text, encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/sketch.txt",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("sketch")
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_text("Text preview", exact=True).click()
    page.get_by_text(text, exact=True).wait_for()
    assert page.locator("#file-details").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    result = mcp_call(base, token, "atlas_file_preview", {"file_id": file["id"]})
    assert result == {"ok": True, "state": "ready", "text": text, "truncated": False}


def test_publish_saved_link_as_a_relation_in_central_memory(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory", "sphere": "work"})["project"]
    project_uri = "hoard://atlas/project/" + project["id"]
    target_uri = "hoard://example/note/design"
    args = {"project_id": project["id"], "uri": target_uri + "#page%3A2"}
    store.dispatch("atlas_family_reference_save", {**args, "title": "Synthetic design"})
    cards, published = {}, []

    def memory_get(uri, **opts):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    def memory_remember(item, **opts):
        cards[item["uri"]] = item
        return {"ok": True}

    def publish_relation(app, tool, arguments, **opts):
        assert (app, tool) == ("mopple", "mopple_relate")
        published.append(arguments)
        return {"ok": True, "result": {"ok": True}}

    monkeypatch.setattr(fam_know, "get", memory_get)
    monkeypatch.setattr(fam_know, "remember", memory_remember)
    monkeypatch.setattr(family, "call", publish_relation)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Enlaces guardados de la familia", exact=True).click()
    page.get_by_role("button", name="Vincular en la memoria").click()
    page.get_by_text("Relación guardada en la memoria central.", exact=True).wait_for()

    result = mcp_call(base, token, "atlas_family_reference_publish", args)
    assert result == {"ok": True, "state": "linked", "from_uri": project_uri,
                      "to_uri": target_uri, "locator": "page:2"}
    assert cards[project_uri]["title"] == "Example inventory"
    assert published[0] == published[1]
    assert published[0]["to_label"] == "Synthetic design · page:2"
    assert published[0]["scope"] == {"sphere": "work", "project": project["id"]}


def test_pinned_catalogue_search_reopens_its_filters(catalogue, headless):
    store, base, token = catalogue
    for sphere, title in (("personal", "Home sketch"), ("work", "Office sketch")):
        project = store.dispatch("atlas_project_create", {"name": title, "sphere": sphere})["project"]
        path = Path(project["shared_path"]) / "sketch.txt"
        path.write_text("Example", encoding="utf-8")
        store.dispatch("atlas_file_register", {
            "project_id": project["id"], "relative_path": "shared/sketch.txt", "title": title,
        })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("sketch")
    page.get_by_text("Filters", exact=True).click()
    page.get_by_label("Scope", exact=True).select_option("work")
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_text("Results: 1.", exact=True).wait_for()
    page.get_by_role("button", name="Pin search").click()
    page.get_by_text("Search pinned.", exact=True).wait_for()
    pin, = mcp_call(base, token, "atlas_catalogue_pins", {})["pins"]
    assert pin["query"] == "sketch" and pin["sphere"] == "work"
    assert mcp_call(base, token, "atlas_catalogue_pin", {"query": "sketch", "sphere": "work"})["pin"] == pin

    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_text("Pinned searches", exact=True).click()
    page.get_by_role("link", name="sketch", exact=True).click()
    page.get_by_role("link", name="Office sketch", exact=True).wait_for()
    assert page.get_by_role("link", name="Home sketch", exact=True).count() == 0
    page.get_by_text("Pinned searches", exact=True).click()
    page.get_by_role("button", name="Unpin search").click()
    page.get_by_text("No pinned searches yet.", exact=True).wait_for()
    assert mcp_call(base, token, "atlas_catalogue_pins", {})["pins"] == []


def test_upload_from_browser_registers_a_multichunk_file(catalogue, headless):
    import base64
    import hashlib

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    folder = Path(project["shared_path"])
    original = folder / "sketch.txt"
    original.write_text("Existing example", encoding="utf-8")
    payload = b"An invented example line\n" * 14000

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    with page.expect_file_chooser() as chooser:
        page.locator("#project-title").get_by_role("button", name="Upload files", exact=True).click()
    chooser.value.set_files({"name": "sketch.txt", "mimeType": "text/plain", "buffer": payload})
    page.get_by_text("Files uploaded: 1", exact=True).wait_for()
    page.get_by_text("Upload files to Shared", exact=True).click()
    page.get_by_text("Files registered: 1.", exact=True).wait_for()
    page.get_by_role("link", name="sketch (2).txt", exact=True).click()
    page.locator("#file-details").get_by_role("heading", name="sketch (2).txt").wait_for()
    result = mcp_call(base, token, "atlas_files_search", {"project_id": project["id"]})
    file, = result["files"]
    assert file["relative_path"] == "shared/sketch (2).txt"
    assert file["revision"] == "sha256:" + hashlib.sha256(payload).hexdigest()
    assert original.read_text(encoding="utf-8") == "Existing example"

    args = {"project_id": project["id"], "name": "sample.txt", "upload_id": "invented-upload",
            "size": 1, "offset": 0, "data": base64.b64encode(b"a").decode("ascii")}
    first = mcp_call(base, token, "atlas_file_upload", args)
    assert mcp_call(base, token, "atlas_file_upload", args)["file"]["id"] == first["file"]["id"]


def test_send_atlas_file_to_a_hypatia_notebook_in_place(catalogue, headless, monkeypatch):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "sketch.txt"
    path.write_text("Invented study notes", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/sketch.txt",
    })["file"]
    calls = []

    def accept(app, tool, args, **opts):
        calls.append((app, tool, args))
        return {"ok": True, "result": {"indexed": False}}

    monkeypatch.setattr(family, "call", accept)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?file=" + file["id"])
    page.get_by_text("Add notebook source", exact=True).click()
    page.get_by_label("Notebook subject", exact=True).fill("Example study")
    page.get_by_role("button", name="Send source to Hypatia").click()
    page.get_by_text("Hypatia accepted the source.", exact=True).wait_for()

    result = mcp_call(base, token, "atlas_study_source_add", {"file_id": file["id"], "subject": "Example study"})
    assert result["state"] == "registered" and result["source_ref"] == file["uri"]
    assert calls == [("hypatia", "source_add", {
        "subject": "Example study", "path": str(path), "wait_s": 0,
    })] * 2


def test_add_cross_project_search_result_as_a_reference(catalogue, headless):
    store, base, token = catalogue
    destination = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    project = store.dispatch("atlas_project_create", {"name": "Example library"})["project"]
    path = Path(project["shared_path"]) / "sketch.txt"
    path.write_text("Invented inventory note", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/sketch.txt",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + destination["id"])
    page.get_by_role("heading", name="Example inventory", exact=True).wait_for()
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("sketch")
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_role("button", name="Add link to open project").click()
    page.get_by_text("Link added to Example inventory.", exact=True).wait_for()
    page.get_by_text("Saved family links", exact=True).click()
    saved = page.locator("#atlas-family-links").get_by_role("link", name="sketch.txt", exact=True)
    assert saved.get_attribute("href") == file["uri"]

    expected = {"uri": file["uri"], "title": "sketch.txt", "locator": ""}
    args = {"project_id": destination["id"]}
    assert mcp_call(base, token, "atlas_family_references", args)["references"] == [expected]
    assert mcp_call(base, token, "atlas_files_search", args)["files"] == []


def test_file_lineage_opens_sources_and_derived_outputs(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    for name in ("source.txt", "render.txt"):
        (folder / name).write_text("Example input or result", encoding="utf-8")
    source = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/source.txt"})["file"]
    output = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/render.txt"})["file"]
    result = store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"]], "source_revisions": {source["id"]: source["revision"]},
        "output_id": output["id"], "recipe": {"operation": "example", "version": "1"},
    })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?file=" + output["id"])
    page.get_by_text("Sources and derived files", exact=True).click()
    panel = page.locator("details").filter(has=page.get_by_text("Sources and derived files", exact=True))
    panel.get_by_role("heading", name="Source files").wait_for()
    panel.get_by_role("link", name="source.txt").click()
    page.locator("#file-details").get_by_role("heading", name="source.txt").wait_for()
    page.get_by_text("Sources and derived files", exact=True).click()
    panel.get_by_role("heading", name="Derived files").wait_for()
    assert panel.get_by_role("link", name="render.txt").get_attribute("href") == "/?file=" + output["id"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    lineage = mcp_call(base, token, "atlas_file_lineage", {"file_id": output["id"]})
    edge, = lineage["origins"]
    assert edge["result_id"] == result["id"]
    assert edge["source_revision"] == source["revision"] and edge["output_revision"] == output["revision"]


def test_publish_file_dependency_to_central_memory(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory", "sphere": "work"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    for name in ("source.txt", "render.txt"):
        (folder / name).write_text("Example input or result", encoding="utf-8")
    source = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/source.txt"})["file"]
    output = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/render.txt"})["file"]
    result = store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"]], "source_revisions": {source["id"]: source["revision"]},
        "output_id": output["id"], "recipe": {"operation": "example", "version": "1"},
    })
    cards, published = {}, []

    def memory_get(uri, **opts):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    def memory_remember(item, **opts):
        cards[item["uri"]] = item
        return {"ok": True}

    def publish_relation(app, tool, arguments, **opts):
        assert (app, tool) == ("mopple", "mopple_relate")
        published.append(arguments)
        return {"ok": True, "result": {"ok": True}}

    monkeypatch.setattr(fam_know, "get", memory_get)
    monkeypatch.setattr(fam_know, "remember", memory_remember)
    monkeypatch.setattr(family, "call", publish_relation)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?file=" + output["id"])
    page.get_by_text("Sources and derived files", exact=True).click()
    page.get_by_role("button", name="Publish dependency", exact=True).click()
    page.get_by_text("Dependency published in central memory.", exact=True).wait_for()

    reply = mcp_call(base, token, "atlas_file_lineage_publish", {
        "result_id": result["id"], "source_id": source["id"],
    })
    assert reply == {"ok": True, "state": "linked", "from_uri": output["uri"], "to_uri": source["uri"]}
    assert set(cards) == {output["uri"], source["uri"]}
    assert published[0] == published[1]
    assert published[0]["rel"] == "derived_from"
    assert published[0]["scope"] == {"sphere": "work", "project": project["id"]}


def test_publish_all_result_links_with_their_exact_revisions(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic lineage", "sphere": "work"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    files = {}
    for name in ("source.txt", "notes.txt", "report.txt"):
        (folder / name).write_bytes(f"Initial {name}".encode())
        files[name] = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
    source, notes, output = files.values()
    result = store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"], notes["id"]],
        "source_revisions": {file["id"]: file["revision"] for file in (source, notes)},
        "output_id": output["id"], "recipe": {"operation": "summary", "version": "1"},
    })
    for name, file in files.items():
        (folder / name).write_bytes(f"Revised {name}".encode())
        store.dispatch("atlas_file_resolve", {"file_id": file["id"]})

    cards, published = {}, []
    unavailable = {notes["uri"]}

    def memory_get(uri, **opts):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    def memory_remember(item, **opts):
        cards[item["uri"]] = item
        return {"ok": True}

    def publish_relation(app, tool, arguments, **opts):
        assert (app, tool) == ("mopple", "mopple_relate")
        published.append(arguments)
        return {"ok": arguments["to_uri"] not in unavailable, "result": {"ok": True}}

    monkeypatch.setattr(fam_know, "get", memory_get)
    monkeypatch.setattr(fam_know, "remember", memory_remember)
    monkeypatch.setattr(family, "call", publish_relation)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Project items to review", exact=True).click()
    with page.expect_response(lambda response: response.request.method == "POST"
                              and "result_lineage_publish" in (response.request.post_data or "")) as publication:
        page.get_by_role("button", name="Publish result links", exact=True).click()
    assert publication.value.ok, publication.value.json()
    by_uri = {link["uri"]: link["state"] for link in publication.value.json()["result"]["links"]}
    assert by_uri == {source["uri"]: "linked", notes["uri"]: "unavailable"}
    page.get_by_text("Links published: 1 of 2. Awaiting confirmation: notes.txt.", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()

    unavailable.clear()
    response = mcp_call(base, token, "atlas_result_lineage_publish", {"result_id": result["id"]})
    assert {link["uri"]: link["state"] for link in response["links"]} == {source["uri"]: "linked", notes["uri"]: "linked"}
    assert set(cards) == {file["uri"] for file in files.values()}
    assert len(published) == 4
    first = {arguments["to_uri"]: arguments for arguments in published[:2]}
    assert first == {arguments["to_uri"]: arguments for arguments in published[2:]}
    for file in (source, notes):
        relation = first[file["uri"]]
        assert relation["rel"] == "derived_from"
        assert relation["scope"] == {"sphere": "work", "project": project["id"]}
        provenance = relation["source"]
        assert provenance["result_uri"] == result["uri"]
        for key, registered in (("origin", file), ("result", output)):
            assert provenance[key] == {
                "uri": registered["uri"], "revision": registered["revision"],
                "view_url": "/?" + urlencode({"file": registered["id"], "revision": registered["revision"]}),
            }


def test_pinned_project_reopens_from_the_sidebar(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    store.dispatch("atlas_project_create", {"name": "Example library"})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_role("button", name="Pin project", exact=True).click()
    page.get_by_text("Project pinned.", exact=True).wait_for()
    expected = {"id": project["id"], "name": "Example inventory", "uri": "hoard://atlas/project/" + project["id"]}
    assert mcp_call(base, token, "atlas_project_pins", {})["projects"] == [expected]

    page.set_viewport_size({"width": 1360, "height": 900})
    page.goto(base)
    pinned = page.get_by_role("navigation", name="Pinned projects", exact=True)
    pinned.get_by_role("link", name="Example inventory", exact=True).click()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#project-title").get_by_role("heading", name="Example inventory", exact=True).wait_for()
    page.get_by_role("button", name="Unpin project", exact=True).click()
    pinned.wait_for(state="hidden")
    assert mcp_call(base, token, "atlas_project_pins", {})["projects"] == []


def test_download_original_from_search_and_its_file_card(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    filename = "sketch-café.bin"
    content = bytes(range(256)) * 300
    (Path(project["shared_path"]) / filename).write_bytes(content)
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": f"shared/{filename}", "title": "Synthetic sketch",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("sketch")
    page.get_by_role("button", name="Search files", exact=True).click()
    with page.expect_download() as downloaded:
        page.get_by_role("link", name="Download original").click()
    assert downloaded.value.suggested_filename == filename
    assert downloaded.value.path().read_bytes() == content

    descriptor = mcp_call(base, token, "atlas_file_download", {"file_id": file["id"]})
    assert descriptor["filename"] == filename
    page.goto(base + "/?file=" + file["id"])
    link = page.locator("#file-details").get_by_role("link", name="Download original")
    assert link.get_attribute("href") == descriptor["download_url"].partition("?")[0]
    page.close()


def test_create_dataset_from_atlas_and_save_the_exact_destination(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    path.write_text("item,quantity\nblue,2\n", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]

    def accept(app, tool, args, **opts):
        assert (app, tool) == ("nightingale", "data_ingest")
        assert args == {"kind": "file", "path": str(path), "name": f"atlas_{file['id']}_synthetic"}
        return {"ok": True, "result": {"id": 31, "name": "inventory", "row_count": 1}}

    opened = []
    monkeypatch.setattr(family, "call", accept)
    monkeypatch.setattr(fam_open, "open_target", lambda *args, **kwargs: {
        "ok": True, "url": base, "action": "open", "app": "nightingale", "app_name": "Nightingale", "exact": True,
    })
    monkeypatch.setattr(fam_open, "open_in_app", lambda uri, locator, **kwargs: (
        opened.append(uri) or {"ok": True, "opened": True, "status": 200}
    ))
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    page.get_by_role("button", name="Create dataset in Nightingale").click()
    link = page.get_by_role("link", name="Open dataset in Nightingale")
    link.wait_for()
    uri = "hoard://nightingale/dataset/31"
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.endswith("/api/family/open")):
        link.click()
    assert opened == [uri]
    refs = mcp_call(base, token, "atlas_family_references", {"project_id": project["id"]})
    assert refs["references"] == [{"uri": uri, "locator": "", "title": "inventory"}]
    path.unlink()
    assert mcp_call(base, token, "atlas_file_dataset_create", {"file_id": file["id"]})["state"] == "missing"
    page.close()


def test_preview_the_exact_selected_image_revision(catalogue, headless):
    import base64

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic image revisions"})["project"]
    first = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
    )
    second = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAIAAAABCAYAAAD0In+KAAAAEUlEQVR4nGNwaDjwf0GCwn8AE+MEnwtFSv8AAAAASUVORK5CYII="
    )
    path = Path(project["shared_path"]) / "synthetic.png"
    path.write_bytes(first)
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.png", "title": "Synthetic preview",
    })["file"]
    args = {"file_id": file["id"]}
    store.dispatch("atlas_file_revision_keep", {**args, "revision": file["revision"]})
    path.write_bytes(second)
    current = store.dispatch("atlas_file_resolve", args)["file"]
    older = mcp_call(base, token, "atlas_file_revision", {**args, "revision": file["revision"]})
    old_preview = base + older["image_preview_url"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + older["view_url"])
    revisions = page.get_by_text("Revisiones y sus derivados", exact=True).locator("..")
    summary = revisions.get_by_text("Vista previa de imagen de esta revisión", exact=True)
    image = summary.locator("..").get_by_role("img", name="Synthetic preview", include_hidden=True)
    assert image.get_attribute("src") is None
    with page.expect_response(lambda response: response.url == old_preview) as preview:
        summary.click()
    assert preview.value.ok and preview.value.body() == first
    image.wait_for()
    assert image.evaluate("image => image.naturalWidth") == 1

    revisions.get_by_role("combobox", name="Revisión", exact=True).select_option("2")
    current_preview = base + f"/api/files/{file['id']}/image?" + urlencode({"revision": current["revision"]})
    with page.expect_response(lambda response: response.url == current_preview) as preview:
        summary.click()
    assert preview.value.ok and preview.value.body() == second
    image.wait_for()
    assert image.evaluate("image => image.naturalWidth") == 2
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_image_preview_loads_on_demand_from_search_and_the_file_card(catalogue, headless):
    import base64

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    pixels = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
    )
    (Path(project["shared_path"]) / "synthetic.png").write_bytes(pixels)
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.png", "title": "Synthetic image",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill("synthetic image")
    page.get_by_role("button", name="Search files", exact=True).click()
    preview = page.get_by_text("Image preview", exact=True)
    preview.wait_for()
    image = page.get_by_alt_text("Synthetic image")
    assert image.get_attribute("src") is None
    preview.click()
    image.wait_for()
    assert image.evaluate("(image) => image.naturalWidth") == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    result = mcp_call(base, token, "atlas_catalogue_search", {"query": "synthetic image"})
    image_path = result["files"][0]["image_preview_url"]
    assert image.get_attribute("src") == image_path
    page.close()

    page = headless.new_page(viewport={"width": 1360, "height": 900}, locale="es-ES")
    page.goto(base + "/?file=" + file["id"])
    page.get_by_text("Vista previa de imagen", exact=True).click()
    image = page.locator("#file-details .file-slot").get_by_alt_text("Synthetic image")
    image.wait_for()
    assert image.get_attribute("src") == image_path
    page.close()


def test_preview_delimited_table_before_opening_a_file(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    data = 'item;quantity\n"blue;green";2\n' + "red;1\n" * 25
    (Path(project["shared_path"]) / "synthetic.csv").write_text(data, encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv", "title": "Synthetic table",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill(file["title"])
    page.get_by_role("button", name="Search files", exact=True).click()
    page.get_by_text("Table preview", exact=True).click()
    table = page.get_by_role("table", name=file["title"])
    table.get_by_role("columnheader", name="quantity").wait_for()
    table.get_by_role("cell", name="blue;green").wait_for()
    page.get_by_text("Showing the first rows.", exact=True).wait_for()
    assert page.get_by_text("Text preview", exact=True).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    result = mcp_call(base, token, "atlas_file_table_preview", {"file_id": file["id"]})
    assert result["rows"][0] == ["blue;green", "2"]
    assert result["truncated"] and len(result["rows"]) == 12

    page.goto(base + "/?file=" + file["id"])
    page.locator("#file-details").get_by_text("Table preview", exact=True).click()
    page.get_by_role("table", name=file["title"]).get_by_role("cell", name="blue;green").wait_for()
    page.close()


def test_publish_dataset_lineage_from_the_reopened_source_card(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know, fam_open

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory", "sphere": "work"})["project"]
    (Path(project["shared_path"]) / "synthetic.csv").write_text("item,quantity\nblue,2\n", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]

    dataset_uri = "hoard://nightingale/dataset/31"
    cards, relations = {}, []

    def memory_get(uri, **opts):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    def remember(item, **opts):
        cards[item["uri"]] = item
        return {"ok": True}

    def family_call(app, tool, args, **opts):
        if (app, tool) == ("nightingale", "data_ingest"):
            return {"ok": True, "result": {"id": 31, "name": "inventory"}}
        assert (app, tool) == ("mopple", "mopple_relate")
        relations.append(args)
        return {"ok": True}

    monkeypatch.setattr(family, "call", family_call)
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    monkeypatch.setattr(fam_know, "get", memory_get)
    monkeypatch.setattr(fam_know, "remember", remember)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    page.get_by_role("button", name="Create dataset in Nightingale").click()
    page.get_by_role("link", name="Open dataset in Nightingale").wait_for()
    page.reload()
    link = page.locator("#file-details").get_by_role("link", name="Open dataset in Nightingale")
    link.wait_for()
    assert page.get_by_role("button", name="Create dataset in Nightingale").is_enabled()
    page.get_by_role("button", name="Publish source link for inventory").click()
    page.get_by_text("Source link published to central memory.", exact=True).wait_for()

    result = mcp_call(base, token, "atlas_file_dataset_list", {"file_id": file["id"]})
    assert result["datasets"] == [{"uri": dataset_uri, "title": "inventory"}]
    assert set(cards) == {dataset_uri, file["uri"]}
    assert len(relations) == 1
    assert (relations[0]["from_uri"], relations[0]["to_uri"], relations[0]["rel"]) == (
        dataset_uri, file["uri"], "derived_from",
    )
    assert relations[0]["scope"] == {"sphere": "work", "project": project["id"]}
    page.close()


def test_open_the_catalogue_from_a_project_and_with_the_global_shortcut(catalogue, headless):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    (Path(project["shared_path"]) / "synthetic.txt").write_text("Example catalogue entry", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt", "title": "Synthetic entry",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.goto(base + "/?project=" + project["id"])
    query = page.get_by_label("Título o ruta")
    page.locator("#project-review").wait_for()
    assert not query.is_visible()

    page.keyboard.press("Control+k")
    page.keyboard.type("todos los proyectos")
    page.get_by_text("Buscar archivos en todos los proyectos", exact=True).last.click()
    query.wait_for()
    page.wait_for_function("document.activeElement?.type === 'search' && document.activeElement.closest('details')")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    query.fill(file["title"])
    query.press("Enter")
    link = page.get_by_role("link", name=file["title"])
    link.wait_for()
    assert link.get_attribute("href") == "/?file=" + file["id"]
    page.close()


def test_resolve_an_exact_revision_and_open_its_older_output(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    folder = Path(project["shared_path"])
    path = folder / "source.txt"
    path.write_bytes(b"synthetic first input")
    (folder / "report.txt").write_bytes(b"synthetic output")
    args = {"project_id": project["id"]}
    origin = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/source.txt"})["file"]
    output = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/report.txt"})["file"]
    store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [origin["id"]], "source_revisions": {origin["id"]: origin["revision"]},
        "output_id": output["id"], "recipe": {"operation": "example report", "version": "1"},
    })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + origin["id"])
    summary = page.get_by_text("Revisions and their outputs", exact=True)
    summary.click()
    panel = summary.locator("..")
    download = panel.get_by_role("link", name="Download this revision")
    available = base + download.get_attribute("href")
    assert page.request.get(available).body() == b"synthetic first input"

    path.write_bytes(b"synthetic replacement")
    changed = page.request.get(available)
    assert changed.status == 409 and changed.json()["code"] == "revision_unavailable"
    historical = mcp_call(base, token, "atlas_file_revision", {"file_id": origin["id"], "revision": origin["revision"]})
    assert historical["ref"]["revision"] == origin["revision"] and historical["state"] == "revision_unavailable"
    assert historical["current"] != origin["revision"] and historical["derived"][0]["output"]["uri"] == output["uri"]

    page.reload()
    summary.click()
    panel.get_by_label("Revision").select_option("1")
    panel.get_by_text("The bytes for this revision are no longer available in Atlas.", exact=True).wait_for()
    assert not panel.get_by_role("link", name="Download this revision").count()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    panel.get_by_role("link", name="report.txt").click()
    page.locator("#file-details").get_by_role("heading", name="report.txt", exact=True).wait_for()
    page.close()


def test_confirm_an_uploaded_file_and_recover_its_family_receipt(catalogue, headless, monkeypatch):
    import base64
    import hashlib
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    content = b"synthetic work file"
    fingerprint = hashlib.sha256(content).hexdigest()
    upload = mcp_call(base, token, "atlas_file_upload", {
        "project_id": project["id"], "upload_id": "example-upload", "name": "example.txt",
        "size": len(content), "offset": 0, "data": base64.b64encode(content).decode(),
    })
    file = upload["file"]
    origin = {"uri": "hoard://example/note/demo", "locator": "section:overview", "revision": "1"}
    envelope = {
        "v": 1, "request_id": "example-work-receipt", "flow_id": "example-flow", "origin": origin,
        "project": {"uri": f"hoard://atlas/project/{project['id']}", "revision": "1"},
        "scope": {"sphere": "personal", "project": project["id"]},
        "payload": {"upload_id": "example-upload", "mime": "text/plain", "sha256": fingerprint,
                    "size_bytes": len(content), "label": "Synthetic delivery"},
    }

    receipt = mcp_call(base, token, "register_work_file", envelope)
    assert receipt["status"] == "done"
    assert receipt["result"] == {"uri": file["uri"], "revision": file["revision"]}
    assert mcp_call(base, token, "register_work_file", envelope) == receipt
    assert mcp_call(base, token, "family_delivery_get", {"request_id": envelope["request_id"]}) == receipt
    mismatched = mcp_call(base, token, "register_work_file", {
        **envelope, "payload": {**envelope["payload"], "label": "Different label"},
    })
    assert mismatched["status"] == "failed" and mismatched["code"] == "request_mismatch"

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    page.get_by_text("Deliveries from other apps", exact=True).click()
    page.get_by_text("Synthetic delivery", exact=True).wait_for()
    link = page.get_by_role("link", name="Open delivery source")
    exact = origin["uri"] + "#section%3Aoverview"
    assert exact in [link.get_attribute("href"), link.get_attribute("data-hoard-uri")] or (
        link.get_attribute("data-hoard-uri") == origin["uri"] and
        link.get_attribute("data-hoard-locator") == origin["locator"]
    )
    page.close()


def test_receive_a_design_table_with_its_design_and_exact_revision(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    path.write_bytes(b"part,length\nblue,2\n")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]

    design = {"uri": "hoard://example/design/demo", "locator": "part:blue", "revision": "design-rev-2"}
    table_ref = {"uri": file["uri"], "locator": "range:A1:B2", "revision": file["revision"]}
    envelope = {
        "v": 1, "request_id": "example-design-receipt", "flow_id": "example-flow", "origin": design,
        "project": {"uri": f"hoard://atlas/project/{project['id']}", "revision": "1"},
        "scope": {"sphere": "personal", "project": project["id"]},
        "payload": {
            "table": {"file": table_ref, "mime": "text/csv", "sha256": file["revision"].removeprefix("sha256:"),
                      "size_bytes": file["size"]},
            "design": design, "columns": [{"name": "length", "type": "number", "unit": "mm"}],
        },
    }
    receipt = mcp_call(base, token, "register_design_table", envelope)
    assert receipt["status"] == "done" and receipt["result"] == table_ref
    assert receipt["details"]["design"] == design
    path.write_bytes(b"part,length\nblue,8\n")
    stale = mcp_call(base, token, "register_design_table", {**envelope, "request_id": "new-design-receipt"})
    assert stale["status"] == "failed" and stale["code"] == "revision_unavailable"
    assert mcp_call(base, token, "register_design_table", envelope) == receipt

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    page.get_by_text("Deliveries from other apps", exact=True).click()
    page.get_by_text("design-rev-2", exact=True).wait_for()
    page.get_by_text("length (mm)", exact=True).wait_for()
    design_link = page.get_by_role("link", name="Open linked design")
    assert design_link.is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def _synthetic_design_receipt(store, project, name, request_id, origin):
    path = Path(project["shared_path"]) / name
    path.write_bytes(b"part,length\nblue,2\n")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": f"shared/{name}",
    })["file"]
    receipt = store.dispatch("register_design_table", {
        "v": 1, "request_id": request_id, "flow_id": "synthetic-flow", "origin": origin,
        "project": {"uri": f"hoard://atlas/project/{project['id']}"},
        "scope": {"sphere": project["sphere"], "project": project["id"]},
        "payload": {
            "table": {"file": {"uri": file["uri"], "revision": file["revision"]}, "mime": "text/csv",
                      "sha256": file["revision"].removeprefix("sha256:"), "size_bytes": file["size"]},
            "design": origin, "columns": [{"name": "length", "type": "number"}],
        },
    })
    assert receipt["status"] == "done"
    return file, receipt


def test_save_a_received_source_with_its_locator(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic dispatch"})["project"]
    args = {"project_id": project["id"]}
    origin = {"uri": "hoard://example/design/sample", "locator": "part:blue panel", "revision": "design-rev-2"}
    file, receipt = _synthetic_design_receipt(store, project, "synthetic.csv", "synthetic-receipt", origin)

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    family_links = page.get_by_text("Enlaces guardados de la familia", exact=True)
    family_links.click()
    handoffs = page.get_by_text("Intercambios del proyecto", exact=True)
    handoffs.click()
    handoffs.locator("..").get_by_role("button", name="Guardar origen en el proyecto", exact=True).click()
    handoffs.locator("..").get_by_text("Origen guardado en el proyecto.", exact=True).wait_for()
    family_links.locator("..").get_by_role("link", name="synthetic.csv", exact=True).wait_for()
    expected = {"uri": origin["uri"], "locator": origin["locator"], "title": file["title"]}
    assert mcp_call(base, token, "atlas_family_references", args)["references"] == [expected]
    assert mcp_call(base, token, "atlas_delivery_origin_save", {"request_id": receipt["request_id"]})["reference"] == expected

    store.dispatch("atlas_family_reference_save", {
        **args, "uri": origin["uri"] + "#part%3Ablue%20panel", "title": "Synthetic assembly",
    })
    page.goto(base + "/?file=" + file["id"])
    deliveries = page.get_by_text("Entregas de otras aplicaciones", exact=True)
    deliveries.click()
    deliveries.locator("..").get_by_role("button", name="Guardar origen en el proyecto", exact=True).click()
    deliveries.locator("..").get_by_text("Origen guardado en el proyecto.", exact=True).wait_for()
    assert mcp_call(base, token, "atlas_family_references", args)["references"] == [
        {**expected, "title": "Synthetic assembly"},
    ]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_publish_the_received_revision_and_its_family_origin(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know, fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic delivery provenance", "sphere": "work"})["project"]
    origin = {"uri": "hoard://example/design/assembly", "locator": "part:blue panel", "revision": "design-rev-2"}
    file, receipt = _synthetic_design_receipt(store, project, "synthetic.csv", "synthetic-published-receipt", origin)
    (Path(project["shared_path"]) / "synthetic.csv").write_bytes(b"Changed after receiving")
    store.dispatch("atlas_file_resolve", {"file_id": file["id"]})
    cards, published = {}, []

    def memory_get(uri, **opts):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    def memory_remember(item, **opts):
        cards[item["uri"]] = item
        return {"ok": True}

    def publish_relation(app, tool, arguments, **opts):
        assert (app, tool) == ("mopple", "mopple_relate")
        published.append(arguments)
        return {"ok": True, "result": {"ok": True}}

    monkeypatch.setattr(fam_know, "get", memory_get)
    monkeypatch.setattr(fam_know, "remember", memory_remember)
    monkeypatch.setattr(family, "call", publish_relation)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    handoffs = page.get_by_text("Intercambios del proyecto", exact=True)
    handoffs.click()
    handoffs.locator("..").get_by_role("button", name="Publicar origen en la memoria", exact=True).click()
    handoffs.locator("..").get_by_text("Origen publicado en la memoria central.", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    reply = mcp_call(base, token, "atlas_delivery_origin_publish", {"request_id": receipt["request_id"]})
    assert reply == {"ok": True, "state": "linked", "from_uri": file["uri"], "to_uri": origin["uri"]}
    assert len(published) == 2 and published[0] == published[1]
    assert set(cards) == {file["uri"]}
    relation = published[0]
    assert relation["rel"] == "references" and relation["scope"] == {"sphere": "work", "project": project["id"]}
    assert relation["source"] == {
        "operation": "register_design_table", "origin": origin,
        "result": {**receipt["result"], "view_url": "/?" + urlencode({
            "file": file["id"], "revision": file["revision"],
        })},
    }
    page.close()


def test_keep_a_revision_and_download_it_after_the_original_changes(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_bytes(b"synthetic first input")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    summary = page.get_by_text("Revisions and their outputs", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("button", name="Keep revision").click()
    panel.get_by_text("Revision kept in Atlas.", exact=True).wait_for()

    path.write_bytes(b"synthetic replacement")
    page.reload()
    summary.click()
    panel.get_by_label("Revision").select_option("1")
    panel.get_by_text("Revision kept in Atlas.", exact=True).wait_for()
    with page.expect_download() as downloaded:
        panel.get_by_role("link", name="Download this revision").click()
    assert downloaded.value.suggested_filename == path.name
    assert downloaded.value.path().read_bytes() == b"synthetic first input"
    result = mcp_call(base, token, "atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    assert result["kept"] and result["ref"]["revision"] == file["revision"]
    assert path.read_bytes() == b"synthetic replacement"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_another_app_reads_an_exact_revision_with_the_link_it_was_given(catalogue):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    path.write_bytes(b"id,units\n1,5\n")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]
    exact = {"file_id": file["id"], "revision": file["revision"]}

    given = store.dispatch("atlas_file_download", exact, "nightingale")
    with urlopen(base + given["download_url"], timeout=10) as response:
        assert response.read() == b"id,units\n1,5\n"
    for url in (given["download_url"].partition("&ticket")[0], given["download_url"] + "0"):
        with pytest.raises(HTTPError) as refused:
            urlopen(base + url, timeout=10)
        assert refused.value.code == 401


def test_send_a_kept_table_revision_and_reopen_its_confirmed_dataset(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    first = b"item,quantity\nblue,2\n"
    path.write_bytes(first)
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]
    store.dispatch("atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    path.write_bytes(b"item,changed\nblue,4\n")
    calls = []
    destination = {"uri": "hoard://nightingale/dataset/31", "locator": "row:blue", "revision": "dataset-rev-1"}

    def accept(app, tool, args, **opts):
        assert (app, tool) == ("nightingale", "dataset_from_revision")
        calls.append(args)
        return {"ok": True, "result": {"status": "done", "request_id": args["request_id"],
                                       "result": destination, "outputs": [], "details": {}}}

    monkeypatch.setattr(family, "call", accept)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    summary = page.get_by_text("Revisions and their outputs", exact=True)
    summary.click()
    pane = summary.locator("..")
    pane.get_by_label("Revision").select_option("1")
    pane.get_by_text("Send table revision", exact=True).click()
    pane.get_by_label("Row key column").select_option("item")
    pane.get_by_role("button", name="Send to Nightingale").click()
    pane.get_by_role("link", name="Open dataset from this revision").wait_for()

    ref = {"uri": file["uri"], "revision": file["revision"]}
    columns = [{"name": "item", "type": "text"}, {"name": "quantity", "type": "integer"}]
    assert calls[0]["origin"] == ref and calls[0]["v"] == 1
    assert calls[0]["payload"] == {
        "table": {"file": ref, "mime": "text/csv", "sha256": file["revision"].removeprefix("sha256:"),
                  "size_bytes": len(first)},
        "columns": columns, "row_key": "item",
    }
    receipt = mcp_call(base, token, "atlas_file_dataset_send_revision", {
        "file_id": file["id"], "revision": file["revision"], "row_key": "item", "columns": columns,
    })
    assert receipt["result"] == destination and len(calls) == 1
    page.reload()
    summary.click()
    pane.get_by_label("Revision").select_option("1")
    link = pane.get_by_role("link", name="Open dataset from this revision")
    link.wait_for()
    expected = destination["uri"] + "#row%3Ablue"
    assert expected in [link.get_attribute("href"), link.get_attribute("data-hoard-uri")] or (
        link.get_attribute("data-hoard-uri") == destination["uri"] and
        link.get_attribute("data-hoard-locator") == destination["locator"]
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_a_changed_table_names_the_concrete_results_it_outdates(catalogue, headless, monkeypatch):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    other = store.dispatch("atlas_project_create", {"name": "Other inventory"})["project"]
    files = {}
    for owner in (project, other):
        path = Path(owner["shared_path"]) / "synthetic.csv"
        path.write_bytes(b"id,region,units\n1,north,5\n2,south,20\n")
        files[owner["id"]] = store.dispatch("atlas_file_register", {
            "project_id": owner["id"], "relative_path": "shared/synthetic.csv"})["file"]
    file, revisions = files[project["id"]], []
    figure = lambda name, state, **more: {
        "kind": "figure", "title": name, "ref": {"uri": f"hoard://nightingale/figure/{name}", "revision": name},
        "version": 0, "state": state, "table": {"uri": file["uri"], "revision": file["revision"]},
        "sent": [{"app": "cicero", "project": f"hoard://atlas/project/{owner['id']}",
                  "ref": {"uri": f"hoard://cicero/deck/{owner['name'][:5].lower()}", "revision": "1"}}
                 for owner in (project, other)], **more}

    def answer(app, tool, args, **opts):
        if tool == "dataset_from_revision":
            revisions.append(args["payload"]["table"]["file"]["revision"])
            number = {file["uri"]: 31}.get(args["origin"]["uri"], 32)
            return {"ok": True, "result": {"status": "done", "request_id": args["request_id"], "outputs": [], "details": {},
                                           "result": {"uri": f"hoard://nightingale/dataset/{number}", "revision": str(len(revisions))}}}
        assert (tool, args) == ("data_derivatives", {"sources": ["hoard://nightingale/dataset/31"]})
        updated = len(set(revisions)) > 1
        return {"ok": True, "result": {"datasets": [{
            "name": "synthetic", "version": int(updated), "ref": {"uri": "hoard://nightingale/dataset/31", "revision": "2"},
            "items": [figure("north", "outdated" if updated else "current", added=1, removed=1),
                      figure("south", "unaffected" if updated else "current")]}]}}

    monkeypatch.setattr(family, "call", answer)
    schema = {"row_key": "id", "columns": [{"name": "id", "type": "integer"}, {"name": "region", "type": "text"},
                                           {"name": "units", "type": "integer"}]}
    for sent in files.values():
        store.dispatch("atlas_file_dataset_send_revision", {"file_id": sent["id"], **schema})
    revisions.clear()
    revisions.append(file["revision"])
    Path(file["path"]).write_bytes(b"id,region,units\n1,north,6\n2,south,20\n")

    states = lambda: {item["title"]: item["state"] for item in
                      mcp_call(base, token, "atlas_file_impact", {"file_id": file["id"]})["items"]}
    assert states() == {"synthetic": "outdated", "north": "unchecked", "south": "unchecked"}
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.goto(base + "/?file=" + file["id"])
    summary = page.get_by_text("Qué depende de este archivo", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("button", name="Enviar la revisión actual a Nightingale").click()
    panel.get_by_text("1 por revisar de 3.", exact=True).wait_for()
    assert states() == {"synthetic": "current", "north": "outdated", "south": "unaffected"}
    assert panel.get_by_role("link", name="Cicero").count() == 2
    report = mcp_call(base, token, "atlas_project_attention", {"project_id": project["id"]})
    late, = report["derivatives_to_review"]
    assert late["title"] == "north" and late["file"]["id"] == file["id"]
    assert late["sent"] == [{"app": "cicero", "uri": "hoard://cicero/deck/examp"}]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()

    newer = {"replaced_by": "hoard://nightingale/figure/north-2"}
    tables = [{"name": "synthetic", "version": 1, "ref": {"uri": "hoard://nightingale/dataset/31"}, "items": [
        figure("north", "outdated", **newer), {**figure("north-2", "current"), "sent": []}]}]
    items = {item["title"]: item for item in store._made_from_tables(tables, project["id"], {}, {})}
    assert items["north"]["sent_before"] and "sent_before" not in items["north-2"]


def test_send_a_set_as_one_ordered_study_handoff(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic study collection"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    files, anchors = [], []
    for name in ("first", "second"):
        quote = f"Synthetic passage {name}."
        (folder / f"{name}.txt").write_text(quote, encoding="utf-8")
        file = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}.txt"})["file"]
        files.append(file)
        anchors.append(store.dispatch("atlas_anchor_create", {
            "file_id": file["id"], "kind": "text", "label": name, "selector": {"quote": quote},
        })["anchor"])
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Conjunto sintético", "file_ids": [file["id"] for file in reversed(files)],
    })["set"]
    (folder / "first.txt").write_text("Later revision.", encoding="utf-8")
    store.dispatch("atlas_file_resolve", {"file_id": files[0]["id"]})
    store.dispatch("atlas_anchor_create", {
        "file_id": files[0]["id"], "kind": "text", "label": "later", "selector": {"quote": "Later revision."},
    })

    notebook = {"uri": "hoard://hypatia/subject/synthetic-study", "revision": "current"}
    result = {**notebook, "revision": "confirmed-notebook", "locator": "section:evidence"}
    sent = []

    def receiver(app, tool, arguments, **opts):
        assert app == "hypatia"
        if tool == "subjects_list":
            return {"ok": True, "result": {"subjects": [{"id": "synthetic-study", "name": "Cuaderno sintético"}]}}
        assert tool == "study_import_passages"
        sent.append(arguments)
        return {"ok": True, "result": {"status": "done", "request_id": arguments["request_id"],
                                       "result": result, "outputs": [], "details": {}}}

    monkeypatch.setattr(family, "call", receiver)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + saved["view_url"])
    summary = page.get_by_text("Enviar pasajes del conjunto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_text("Pasajes anclados del conjunto (2)", exact=True).wait_for()
    panel.get_by_role("button", name="Enviar a Hypatia", exact=True).click()
    panel.get_by_role("link", name="Abrir resultado del envío", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    replay = mcp_call(base, token, "atlas_reference_set_study_send", {**args, "id": saved["id"], "notebook": notebook})
    assert replay["result"] == result and len(sent) == 1
    assert sent[0]["payload"] == {"notebook": notebook, "passages": [{
        "source": {"uri": anchor["uri"], "revision": file["revision"]},
        "excerpt": f"Synthetic passage {anchor['label']}.",
    } for file, anchor in reversed(list(zip(files, anchors, strict=True)))]}
    history = mcp_call(base, token, "atlas_reference_set_study_passages", {**args, "id": saved["id"]})
    assert history["passage_count"] == 2 and history["deliveries"][0]["receipt"] == replay
    page.reload()
    summary.click()
    panel.get_by_role("link", name="Abrir resultado del envío", exact=True).wait_for()
    page.close()


def test_send_only_the_selected_revisions_passages(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic study revisions"})["project"]
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_text("Earlier synthetic passage.", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt",
    })["file"]
    args = {"file_id": file["id"]}
    earlier = store.dispatch("atlas_anchor_create", {
        **args, "kind": "text", "label": "Pasaje anterior", "selector": {"quote": "Earlier synthetic passage."},
    })["anchor"]
    path.write_text("Current synthetic passage.", encoding="utf-8")
    current = store.dispatch("atlas_file_resolve", args)["file"]
    later = store.dispatch("atlas_anchor_create", {
        **args, "kind": "text", "label": "Pasaje actual", "selector": {"quote": "Current synthetic passage."},
    })["anchor"]
    calls = []
    notebook = {"uri": "hoard://hypatia/subject/61", "revision": "current"}
    result = {**notebook, "revision": "notebook-revision", "locator": "section:evidence"}

    def receiver(app, tool, arguments, **opts):
        assert app == "hypatia"
        if tool == "subjects_list":
            return {"ok": True, "result": {"subjects": [{"id": 61, "name": "Cuaderno sintético"}]}}
        assert tool == "study_import_passages"
        calls.append(arguments)
        return {"ok": True, "result": {"status": "done", "request_id": arguments["request_id"],
                                       "result": result, "outputs": [], "details": {}}}

    monkeypatch.setattr(family, "call", receiver)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?" + urlencode({"file": file["id"], "revision": file["revision"]}))
    summary = page.get_by_text("Enviar pasajes de esta revisión", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("checkbox", name="Pasaje anterior").check()
    assert panel.get_by_role("checkbox", name="Pasaje actual").count() == 0
    panel.get_by_role("button", name="Enviar a Hypatia", exact=True).click()
    panel.get_by_role("link", name="Abrir cuaderno con los pasajes", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    assert len(calls) == 1
    assert calls[0]["payload"] == {"notebook": notebook, "passages": [{
        "source": {"uri": earlier["uri"], "revision": file["revision"]}, "excerpt": "Earlier synthetic passage.",
    }]}
    old_passages = mcp_call(base, token, "atlas_file_study_passages", {**args, "revision": file["revision"]})
    current_passages = mcp_call(base, token, "atlas_file_study_passages", {**args, "revision": current["revision"]})
    assert [passage["id"] for passage in old_passages["passages"]] == [earlier["id"]]
    assert [receipt["result"] for receipt in old_passages["notebooks"]] == [result]
    assert [passage["id"] for passage in current_passages["passages"]] == [later["id"]]
    assert current_passages["notebooks"] == []
    page.close()


def test_send_ordered_anchored_passages_and_reopen_the_confirmed_notebook(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_text("synthetic red sentence\nsynthetic blue sentence", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt",
    })["file"]
    anchors = [store.dispatch("atlas_anchor_create", {
        "file_id": file["id"], "kind": "text", "label": f"{color.capitalize()} anchor",
        "selector": {"quote": f"synthetic {color} sentence"},
    })["anchor"] for color in ("red", "blue")]
    calls = []
    notebook = {"uri": "hoard://hypatia/subject/synthetic-notebook", "revision": "current"}
    result = {**notebook, "locator": "section:passages", "revision": "notebook-rev-2"}

    def accept(app, tool, args, **opts):
        assert app == "hypatia"
        if tool == "subjects_list":
            return {"ok": True, "result": {"subjects": [{"id": "synthetic-notebook", "name": "Synthetic notebook"}]}}
        assert tool == "study_import_passages"
        calls.append(args)
        return {"ok": True, "result": {"status": "done", "request_id": args["request_id"],
                                       "result": result, "outputs": [], "details": {}}}

    monkeypatch.setattr(family, "call", accept)
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    summary = page.get_by_text("Send anchored passages", exact=True)
    summary.click()
    pane = summary.locator("..")
    pane.get_by_label("Destination notebook").select_option(label="Synthetic notebook")
    pane.get_by_role("checkbox", name="Blue anchor", exact=False).check()
    pane.get_by_role("checkbox", name="Red anchor", exact=False).check()
    pane.get_by_role("button", name="Send to Hypatia").click()
    pane.get_by_role("link", name="Open notebook with the passages").wait_for()

    expected = [
        {"source": {"uri": anchor["uri"], "revision": anchor["revision"]},
         "excerpt": f"synthetic {color} sentence"}
        for anchor, color in zip(reversed(anchors), ("blue", "red"))
    ]
    assert calls[0]["origin"] == expected[0]["source"] and calls[0]["v"] == 1
    assert calls[0]["payload"] == {"passages": expected, "notebook": notebook}
    saved = mcp_call(base, token, "atlas_file_study_passages", {"file_id": file["id"]})
    assert saved["notebooks"][0]["result"] == result
    page.reload()
    summary.click()
    link = pane.get_by_role("link", name="Open notebook with the passages")
    link.wait_for()
    exact = result["uri"] + "#section%3Apassages"
    assert exact in [link.get_attribute("href"), link.get_attribute("data-hoard-uri")] or (
        link.get_attribute("data-hoard-uri") == result["uri"] and
        link.get_attribute("data-hoard-locator") == result["locator"]
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_resume_a_saved_family_handoff_after_reopening_the_file(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    path.write_bytes(b"item,quantity\nblue,2\n")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]

    seen = []
    destination = {"uri": "hoard://nightingale/dataset/31", "locator": "row:blue", "revision": "dataset-rev-1"}

    def remote(app, tool, args, **opts):
        assert app == "nightingale"
        seen.append((tool, args))
        request_id = args["request_id"]
        if tool == "family_delivery_get":
            receipt = {"status": "missing", "request_id": request_id}
        elif len(seen) == 1:
            receipt = {"status": "pending", "request_id": request_id, "job_id": "synthetic-job"}
        else:
            assert tool == "dataset_from_revision"
            receipt = {"status": "done", "request_id": request_id, "result": destination, "outputs": [], "details": {}}
        return {"ok": True, "result": receipt}

    monkeypatch.setattr(family, "call", remote)
    settings = {"file_id": file["id"], "revision": file["revision"], "row_key": "item",
                "columns": [{"name": "item", "type": "text"}, {"name": "quantity", "type": "integer"}]}
    initial = mcp_call(base, token, "atlas_file_dataset_send_revision", settings)
    assert initial["status"] == "pending"
    path.write_bytes(b"item,replacement\nblue,5\n")

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    page.reload()
    panel = page.get_by_text("Family handoffs", exact=True)
    panel.click()
    status = panel.locator("..")
    status.get_by_text("Awaiting confirmation.", exact=True).wait_for()
    status.get_by_role("button", name="Check or resume handoff").click()
    status.get_by_role("link", name="Open handoff result").wait_for()
    assert [operation for operation, _ in seen] == [
        "dataset_from_revision", "family_delivery_get", "dataset_from_revision",
    ]
    assert seen[0][1] == seen[2][1]
    result = mcp_call(base, token, "atlas_file_delivery_resume", {"request_id": initial["request_id"]})
    assert result["result"] == destination and len(seen) == 3
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_a_revision_link_opens_the_exact_historical_view(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    folder = Path(project["shared_path"])
    path = folder / "table.csv"
    path.write_bytes(b"item,quantity\nblue,2\n")
    (folder / "report.txt").write_bytes(b"synthetic report")
    args = {"project_id": project["id"]}
    origin = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/table.csv"})["file"]
    output = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/report.txt"})["file"]
    store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [origin["id"]], "source_revisions": {origin["id"]: origin["revision"]},
        "output_id": output["id"], "recipe": {"operation": "example report", "version": "1"},
    })
    path.write_bytes(b"item,quantity\nblue,4\n")
    historical = mcp_call(base, token, "atlas_file_revision", {"file_id": origin["id"], "revision": "1"})
    address = base + historical["view_url"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(address)
    summary = page.get_by_text("Revisions and their outputs", exact=True)
    panel = summary.locator("..")
    link = panel.get_by_role("link", name="report.txt", exact=True)
    link.wait_for()
    assert panel.get_by_role("combobox", name="Revision", exact=True).input_value() == "1"
    assert link.get_attribute("href") == "/?" + urlencode({"file": output["id"], "revision": output["revision"]})
    panel.get_by_text("The bytes for this revision are no longer available in Atlas.", exact=True).wait_for()
    panel.get_by_role("button", name="Copy revision link").click()
    panel.get_by_text("Address copied.", exact=True).wait_for()
    assert page.evaluate("navigator.clipboard.readText()") == address
    page.close()


def test_preview_a_table_from_the_selected_revision(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic inventory table"})["project"]
    path = Path(project["shared_path"]) / "synthetic.tsv"
    old_rows = [f"Original {index}\t{index}" for index in range(1, 15)]
    path.write_bytes(("item\tcantidad\n" + "\n".join(old_rows) + "\n").encode())
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.tsv",
    })["file"]
    args = {"file_id": file["id"]}
    store.dispatch("atlas_file_revision_keep", {**args, "revision": file["revision"]})
    path.write_bytes(b"item\tcantidad\nCurrent only\t99\n")
    store.dispatch("atlas_file_resolve", args)

    sample = mcp_call(base, token, "atlas_file_table_preview", {**args, "revision": "1"})
    assert sample["revision"] == file["revision"]
    assert sample["columns"] == ["item", "cantidad"]
    assert sample["rows"] == [row.split("\t") for row in old_rows[:12]]
    assert sample["truncated"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?" + urlencode({"file": file["id"], "revision": file["revision"]}))
    revisions = page.get_by_text("Revisiones y sus derivados", exact=True).locator("..")
    preview = revisions.get_by_text("Vista previa de tabla de esta revisión", exact=True)
    preview.click()
    table = revisions.get_by_role("table", name="synthetic.tsv")
    table.get_by_role("cell", name="Original 12", exact=True).wait_for()
    revisions.get_by_text("Se muestran las primeras filas.", exact=True).wait_for()
    assert table.get_by_role("row").count() == 13
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    revisions.get_by_role("combobox", name="Revisión", exact=True).select_option("2")
    preview.click()
    table.get_by_role("cell", name="Current only", exact=True).wait_for()
    assert table.get_by_role("row").count() == 2
    page.close()


def test_line_limit_excludes_final_newline():
    from atlas_hoard.project_catalogue import LinePreview

    sample = LinePreview(1, 2)
    sample.write(b"x" * 8192 + b"\n")
    result = sample.result()
    assert result["lines"] == ["x" * 8192] and not result["truncated"]


def test_exact_lines_across_chunks_and_revisions(catalogue):
    from atlas_hoard.store import StoreError

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Lines"})["project"]
    path = Path(project["shared_path"]) / "lines.txt"
    path.write_bytes(("a" * 32766 + "\r\ná🌿\r\n\nfinal").encode("utf-16"))
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/lines.txt",
    })["file"]
    args = {"file_id": file["id"], "revision": file["revision"], "first_line": 2, "last_line": 4}
    result = mcp_call(base, token, "atlas_file_lines", args)
    assert result["lines"] == ["á🌿", "", "final"] and result["total_lines"] == 4
    assert result["revision"] == file["revision"] and not result["truncated"]
    assert store.dispatch("atlas_file_lines", {**args, "first_line": 1})["truncated"]
    assert store.dispatch("atlas_file_lines", {**args, "first_line": 5, "last_line": 6})["state"] == "out_of_range"
    for first in (0, True, 5):
        with pytest.raises(StoreError):
            store.dispatch("atlas_file_lines", {**args, "first_line": first})
    data = path.read_bytes()
    path.write_bytes(b"x" * len(data))
    assert mcp_call(base, token, "atlas_file_lines", args)["state"] == "revision_unavailable"
    path.write_bytes(data)
    store.dispatch("atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    path.unlink()
    assert mcp_call(base, token, "atlas_file_lines", args) == {**result, "kept": True}


def test_preview_exact_text_from_the_selected_revision(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic draft"})["project"]
    path = Path(project["shared_path"]) / "synthetic.txt"
    original = "Borrador original\n" + "Línea de ejemplo\n" * 550
    path.write_bytes(original.encode("utf-8"))
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt",
    })["file"]
    args = {"file_id": file["id"]}
    store.dispatch("atlas_file_revision_keep", {**args, "revision": file["revision"]})
    path.write_bytes("Edición intermedia".encode("utf-8"))
    store.dispatch("atlas_file_resolve", args)
    path.write_bytes("Última edición".encode("utf-8"))
    store.dispatch("atlas_file_resolve", args)

    preview = mcp_call(base, token, "atlas_file_preview", {**args, "revision": file["revision"]})
    assert preview["revision"] == file["revision"] and preview["truncated"]
    assert preview["text"].startswith("Borrador original")
    unavailable = mcp_call(base, token, "atlas_file_preview", {**args, "revision": "2"})
    assert unavailable["state"] == "revision_unavailable" and "text" not in unavailable

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?" + urlencode({"file": file["id"], "revision": file["revision"]}))
    revisions = page.get_by_text("Revisiones y sus derivados", exact=True).locator("..")
    summary = revisions.get_by_text("Vista previa de esta revisión", exact=True)
    summary.click()
    excerpt = summary.locator("..")
    excerpt.get_by_text("Se muestra el comienzo del archivo.", exact=True).wait_for()
    assert excerpt.locator("pre").text_content() == preview["text"]
    excerpt.get_by_label("Primera línea").fill("550")
    excerpt.get_by_label("Última línea").fill("560")
    excerpt.get_by_role("button", name="Ver líneas").click()
    excerpt.get_by_text("Líneas 550–551 de 551", exact=True).wait_for()
    assert excerpt.locator("pre").text_content() == "550  Línea de ejemplo\n551  Línea de ejemplo"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    select = revisions.get_by_role("combobox", name="Revisión", exact=True)
    select.select_option("3")
    summary.click()
    excerpt.get_by_text("Última edición", exact=True).wait_for()
    page.close()


def test_compare_a_kept_text_revision_with_the_current_file(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_bytes(b"synthetic sample\nold value\nsame line\n")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt",
    })["file"]
    store.dispatch("atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    path.write_bytes(b"synthetic sample\nnew value\nsame line\n")

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + file["id"])
    page.get_by_text("Revisions and their outputs", exact=True).click()
    panel = page.get_by_text("Compare revisions", exact=True)
    panel.click()
    panel.locator("..").get_by_role("button", name="Show changes").click()
    changes = panel.locator("..").get_by_label("Text changes", exact=True)
    changes.wait_for()
    rendered = changes.text_content()
    assert "-old value" in rendered and "+new value" in rendered

    result = mcp_call(base, token, "atlas_file_revision_compare", {"file_id": file["id"], "before": "1", "after": "2"})
    assert result["state"] == "ready" and not result["truncated"]
    assert rendered == "\n".join(result["lines"])
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_create_and_open_a_working_copy_from_an_exact_revision(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    original_bytes = b"item,quantity\nblue,2\n"
    path.write_bytes(original_bytes)
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]
    saved = store.dispatch("atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    path.write_bytes(b"item,quantity\nblue,4\n")

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    address = base + saved["view_url"]
    page.goto(address)
    page.get_by_role("button", name="Create and open working copy").click()
    card = page.locator("#file-details")
    card.get_by_role("heading", name="synthetic - r1.csv", exact=True).wait_for()
    copy_id = page.url.rsplit("file=", 1)[1]
    copied = store.dispatch("atlas_file_resolve", {"file_id": copy_id})["file"]
    assert Path(copied["path"]).read_bytes() == original_bytes
    assert path.read_bytes() == b"item,quantity\nblue,4\n"
    lineage = mcp_call(base, token, "atlas_file_lineage", {"file_id": copy_id})
    assert lineage["copied_from"]["revision"] == file["revision"]

    card.get_by_text("Sources and derived files", exact=True).click()
    card.get_by_role("link", name="Open the copy's source revision").click()
    assert page.url == address
    page.get_by_role("link", name="Open working copy · synthetic - r1.csv").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_project_handoffs_open_file_revisions_and_resume_pending_sends(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    folder = Path(project["shared_path"])
    for filename in ("outgoing.csv", "received.csv"):
        (folder / filename).write_bytes(b"item,quantity\nblue,2\n")
    sent = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/outgoing.csv",
    })["file"]
    received = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/received.csv",
    })["file"]
    destination = {"uri": "hoard://nightingale/dataset/31", "locator": "row:blue", "revision": "confirmed"}
    origin = {"uri": "hoard://shannon/design/example", "revision": "1"}
    calls = []

    def remote(app, tool, args, **opts):
        assert app == "nightingale"
        calls.append(tool)
        receipt = {"request_id": args["request_id"]}
        if tool == "dataset_from_revision":
            receipt.update(status="pending", job_id="example")
        else:
            assert tool == "family_delivery_get"
            receipt.update(status="done", result=destination)
        return {"ok": True, "result": receipt}

    monkeypatch.setattr(family, "call", remote)
    store.dispatch("atlas_file_dataset_send_revision", {
        "file_id": sent["id"], "revision": sent["revision"], "row_key": "item",
        "columns": [{"name": "item", "type": "text"}, {"name": "quantity", "type": "integer"}],
    })
    store.dispatch("register_design_table", {
        "v": 1, "request_id": "project-fixture", "flow_id": "example", "origin": origin,
        "project": {"uri": f"hoard://atlas/project/{project['id']}", "revision": "1"}, "scope": {"sphere": "personal"},
        "payload": {"design": origin, "columns": [], "table": {
            "file": {"uri": received["uri"], "revision": received["revision"]}, "mime": "text/csv",
            "sha256": received["revision"].removeprefix("sha256:"), "size_bytes": received["size"],
        }},
    })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Project handoffs", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("link", name="Open delivery source").wait_for()
    panel.get_by_label("Show handoffs", exact=True).select_option("pending")
    panel.get_by_role("link", name="Open file · outgoing.csv").wait_for()
    assert not panel.get_by_role("link", name="Open file · received.csv").count()
    panel.get_by_role("button", name="Check or resume handoff").click()
    panel.get_by_text("No handoffs match.", exact=True).wait_for()
    panel.get_by_label("Show handoffs", exact=True).select_option("all")
    panel.get_by_role("link", name="Open handoff result").wait_for()

    result = mcp_call(base, token, "atlas_project_handoffs", {"project_id": project["id"]})
    assert result["outgoing"][0]["receipt"]["result"] == destination
    assert result["incoming"][0]["receipt"]["details"]["origin"] == origin
    assert panel.get_by_role("link", name="Open file · outgoing.csv").get_attribute("href") == result["outgoing"][0]["file"]["view_url"]
    assert calls == ["dataset_from_revision", "family_delivery_get"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_preview_the_exact_selected_pdf_revision(catalogue, headless):
    pymupdf = pytest.importorskip("pymupdf")

    def pdf_bytes(width, height):
        with pymupdf.open() as document:
            page = document.new_page(width=width, height=height)
            page.insert_text((20, 40), "Synthetic PDF", fontsize=10)
            return document.tobytes()

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic PDF revisions"})["project"]
    path = Path(project["shared_path"]) / "synthetic.pdf"
    first, second = pdf_bytes(200, 100), pdf_bytes(100, 200)
    path.write_bytes(first)
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.pdf", "title": "Synthetic PDF",
    })["file"]
    args = {"file_id": file["id"]}
    store.dispatch("atlas_file_revision_keep", {**args, "revision": file["revision"]})
    path.write_bytes(second)
    current_file = store.dispatch("atlas_file_resolve", args)["file"]
    older = mcp_call(base, token, "atlas_file_revision", {**args, "revision": file["revision"]})
    current = mcp_call(base, token, "atlas_file_revision", {**args, "revision": current_file["revision"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + older["view_url"])
    revisions = page.get_by_text("Revisiones y sus derivados", exact=True).locator("..")
    summary = revisions.get_by_text("Vista previa de PDF de esta revisión", exact=True)
    panel = summary.locator("..")
    image = panel.get_by_role("img", name="Primera página de Synthetic PDF")
    for record, content, dimensions in ((older, first, [840, 420]), (current, second, [540, 1080])):
        if record is current:
            revisions.get_by_role("combobox", name="Revisión", exact=True).select_option("2")
        preview_url = base + record["pdf_page_url"]
        with page.expect_response(lambda response: response.url == preview_url) as rendered:
            summary.click()
        assert rendered.value.ok and rendered.value.headers["content-type"] == "image/png"
        image.wait_for()
        assert image.evaluate("image => [image.naturalWidth, image.naturalHeight]") == dimensions
        link = panel.get_by_role("link", name="Abrir PDF en otra pestaña", exact=True)
        assert link.get_attribute("href") == record["pdf_preview_url"]
        response = page.request.get(base + record["pdf_preview_url"])
        assert response.ok and response.body() == content
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_pdf_preview_opens_on_demand_from_search_and_the_file_card(catalogue, headless):
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    pytest.importorskip("pymupdf")
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.pdf"
    sample = canvas.Canvas(str(path))
    sample.drawString(40, 750, "Synthetic preview")
    sample.save()
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.pdf", "title": "Synthetic PDF",
    })["file"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base)
    page.get_by_text("Find files across projects", exact=True).click()
    page.get_by_label("Title or path").fill(file["title"])
    page.get_by_role("button", name="Search files", exact=True).click()
    summary = page.get_by_text("PDF preview", exact=True)
    summary.wait_for()
    panel = summary.locator("..")
    assert not panel.locator("img").count()
    metadata = mcp_call(base, token, "atlas_catalogue_search", {"query": file["title"]})
    pdf_url = metadata["files"][0]["pdf_preview_url"]
    page_url = metadata["files"][0]["pdf_page_url"]
    with page.expect_response(base + page_url) as viewed:
        summary.click()
    assert viewed.value.headers["content-type"] == "image/png"
    picture = panel.get_by_alt_text("First page of Synthetic PDF")
    picture.wait_for()
    assert picture.evaluate("(image) => image.naturalWidth > 0")
    popout = panel.get_by_role("link", name="Open PDF in a new tab")
    assert popout.get_attribute("href") == pdf_url and popout.get_attribute("target") == "_blank"
    original = page.request.get(base + pdf_url)
    assert original.headers["content-type"] == "application/pdf" and original.body() == path.read_bytes()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    page.set_viewport_size({"width": 1360, "height": 900})
    page.goto(base + "/?file=" + file["id"])
    page.locator("#file-details").get_by_text("PDF preview", exact=True).click()
    page.locator("#file-details").get_by_alt_text("First page of Synthetic PDF").wait_for()
    page.close()


def test_publish_the_exact_working_copy_provenance(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_know

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory", "sphere": "work"})["project"]
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_bytes(b"synthetic baseline")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.txt",
    })["file"]
    created = store.dispatch("atlas_file_revision_copy", {"file_id": file["id"], "revision": file["revision"]})
    copy = created["file"]
    path.write_bytes(b"synthetic current source")
    Path(copy["path"]).write_bytes(b"synthetic current copy")
    for selected in (file, copy):
        store.dispatch("atlas_file_resolve", {"file_id": selected["id"]})

    cards, published = {}, []

    def memory_get(uri, **opts):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    def memory_remember(item, **opts):
        cards[item["uri"]] = item
        return {"ok": True}

    def publish_relation(app, tool, arguments, **opts):
        assert (app, tool) == ("mopple", "mopple_relate")
        published.append(arguments)
        return {"ok": True, "result": {"ok": True}}

    monkeypatch.setattr(fam_know, "get", memory_get)
    monkeypatch.setattr(fam_know, "remember", memory_remember)
    monkeypatch.setattr(family, "call", publish_relation)

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?file=" + copy["id"])
    page.get_by_text("Sources and derived files", exact=True).click()
    page.get_by_role("button", name="Publish copy origin").click()
    page.get_by_text("Dependency published in central memory.", exact=True).wait_for()

    result = mcp_call(base, token, "atlas_file_revision_origin_publish", {"file_id": copy["id"]})
    assert result["source_revision"] == file["revision"] and result["state"] == "linked"
    assert result["source_view_url"] == created["source"]["view_url"]
    assert published[0] == published[1]
    assert set(cards) == {file["uri"], copy["uri"]}
    relation = published[0]
    assert (relation["from_uri"], relation["to_uri"], relation["rel"]) == (copy["uri"], file["uri"], "derived_from")
    assert relation["source"]["origin"] == {
        "uri": file["uri"], "revision": file["revision"], "view_url": created["source"]["view_url"],
    }
    assert relation["source"]["result"]["revision"] == file["revision"]
    page.close()


def test_add_an_older_revision_to_an_existing_reference_set(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic version collection"})["project"]
    args = {"project_id": project["id"]}
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_bytes(b"Illustrative earlier version")
    first = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/synthetic.txt"})["file"]
    path.write_bytes(b"Illustrative current version")
    current = store.dispatch("atlas_file_resolve", {"file_id": first["id"]})["file"]
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Versiones sintéticas", "file_ids": [first["id"]],
    })["set"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?" + urlencode({"file": first["id"], "revision": first["revision"]}))
    revisions = page.get_by_text("Revisiones y sus derivados", exact=True).locator("..")
    summary = revisions.get_by_text("Añadir revisión a un conjunto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_label("Conjunto de destino").select_option(label=saved["name"])
    panel.get_by_role("button", name="Añadir revisión", exact=True).click()
    panel.get_by_text("Revisión guardada en el conjunto.", exact=True).wait_for()

    response = mcp_call(base, token, "atlas_reference_set_add_revision", {
        **args, "id": saved["id"], "file": {"uri": first["uri"], "revision": first["revision"]},
    })
    assert response["state"] == "saved"
    entries = response["set"]["files"]
    assert [entry["revision"] for entry in entries] == [current["revision"], first["revision"]]
    assert [entry["present_when_saved"] for entry in entries] == [True, False]
    panel.get_by_role("link", name="Abrir conjunto guardado", exact=True).click()
    opened = page.get_by_text(saved["name"], exact=True).locator("..")
    links = opened.locator("ol").get_by_role("link", name="synthetic.txt", exact=True)
    links.last.wait_for()
    assert [link.get_attribute("href") for link in links.all()] == [entry["view_url"] for entry in entries]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_reorder_and_remove_exact_entries_in_a_saved_set(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic editing"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    (folder / "main.txt").write_bytes(b"First original")
    (folder / "notes.txt").write_bytes(b"Notes for the project")
    first, notes = (store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
                    for name in ("main.txt", "notes.txt"))
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Conjunto sintético", "file_ids": [first["id"], notes["id"]],
    })["set"]
    (folder / "main.txt").write_bytes(b"New original")
    current = store.dispatch("atlas_file_resolve", {"file_id": first["id"]})["file"]
    old_ref = {"uri": first["uri"], "revision": first["revision"]}
    new_ref = {"uri": current["uri"], "revision": current["revision"]}
    set_args = {**args, "id": saved["id"]}
    store.dispatch("atlas_reference_set_add_revision", {**set_args, "file": new_ref})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + saved["view_url"])
    edit = page.get_by_text("Ordenar y editar referencias", exact=True)
    edit.click()
    editor = edit.locator("..")
    editor.get_by_text(current["revision"], exact=True).locator("..").get_by_role("button", name="Subir").click()
    editor.get_by_text("Orden actualizado.", exact=True).wait_for()
    editor.get_by_text(first["revision"], exact=True).locator("..").get_by_role("button", name="Quitar referencia").click()
    editor.get_by_text("Referencia quitada.", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    state = mcp_call(base, token, "atlas_reference_set_edit_entries", {
        **set_args, "file": new_ref, "action": "move", "position": 0,
    })["set"]
    assert [entry["revision"] for entry in state["files"]] == [current["revision"], notes["revision"]]
    repeated = mcp_call(base, token, "atlas_reference_set_edit_entries", {
        **set_args, "file": old_ref, "action": "remove",
    })["set"]
    assert repeated == state and repeated["view_url"] == saved["view_url"]
    assert (folder / "main.txt").read_bytes() == b"New original"
    page.reload()
    panel = page.get_by_text(saved["name"], exact=True).locator("..")
    panel.get_by_role("link", name="main.txt", exact=True).wait_for()
    assert panel.locator(":scope > ol").get_by_role("link").all_inner_texts() == ["main.txt", "notes.txt"]
    page.close()


def test_find_saved_sets_by_name_or_file_title(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic set search"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    cases = (("esquema.csv", "Diseño sintético"), ("Guía sintética.txt", "Proyecto de lectura"))
    for filename, name in cases:
        (folder / filename).write_bytes(b"Illustrative source")
        file = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{filename}"})["file"]
        store.dispatch("atlas_reference_set_save", {**args, "name": name, "file_ids": [file["id"]]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Preparar referencias", exact=True).click()
    search = page.get_by_role("searchbox", name="Buscar conjuntos")
    first = page.get_by_text(cases[0][1], exact=True)
    second = page.get_by_text(cases[1][1], exact=True)
    second.wait_for()
    search.fill("diseno esquema")
    first.wait_for()
    assert second.is_hidden()
    search.fill("GUIA")
    second.wait_for()
    assert first.is_hidden()
    search.fill("sin coincidencias")
    page.get_by_text("No hay conjuntos que coincidan.", exact=True).wait_for()
    search.fill("")
    first.wait_for()
    second.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    result = mcp_call(base, token, "atlas_reference_sets", args)
    assert {saved["name"] for saved in result["sets"]} == {name for _, name in cases}
    page.close()


def test_save_and_reopen_an_ordered_reference_set(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic selection"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    files = []
    for name in ("notes.txt", "inventory.csv"):
        (folder / name).write_bytes(f"First revision of {name}".encode())
        files.append(store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"])

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Preparar referencias", exact=True)
    summary.click()
    panel = summary.locator("..")
    for file in reversed(files):
        panel.get_by_label("Archivo registrado").select_option(file["id"])
        panel.get_by_role("button", name="Añadir a la selección", exact=True).click()
    panel.get_by_label("Nombre del conjunto").fill("Selección de revisión")
    panel.get_by_role("button", name="Guardar conjunto de referencias", exact=True).click()
    panel.get_by_text("Conjunto guardado.", exact=True).wait_for()

    (folder / "inventory.csv").write_bytes(b"Changed inventory")
    store.dispatch("atlas_file_resolve", {"file_id": files[1]["id"]})
    page.reload()
    summary.click()
    saved = panel.get_by_text("Selección de revisión", exact=True)
    saved.click()
    set_panel = saved.locator("..")
    references = mcp_call(base, token, "atlas_reference_sets", args)["sets"]
    assert len(references) == 1
    assert [entry["revision"] for entry in references[0]["files"]] == [file["revision"] for file in reversed(files)]
    links = set_panel.get_by_role("link")
    assert links.all_inner_texts() == ["inventory.csv", "notes.txt"]
    assert links.first.get_attribute("href") == "/?" + urlencode({
        "file": files[1]["id"], "revision": files[1]["revision"],
    })
    set_panel.get_by_role("button", name="Copiar conjunto en JSON", exact=True).click()
    panel.get_by_text("Conjunto copiado en JSON.", exact=True).wait_for()
    assert json.loads(page.evaluate("navigator.clipboard.readText()")) == references[0]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    set_panel.get_by_role("button", name="Quitar conjunto", exact=True).click()
    panel.get_by_text("Todavía no hay conjuntos guardados.", exact=True).wait_for()
    assert mcp_call(base, token, "atlas_reference_sets", args)["sets"] == []
    assert (folder / "inventory.csv").read_bytes() == b"Changed inventory"
    page.close()


def test_share_and_open_the_exact_reference_set(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic shared sets"})["project"]
    args = {"project_id": project["id"]}
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_bytes(b"Illustrative content")
    file = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/synthetic.txt"})["file"]
    saved, other = (store.dispatch("atlas_reference_set_save", {
        **args, "name": label, "file_ids": [file["id"]],
    })["set"] for label in ("Conjunto sintético", "Otro conjunto"))
    shared = base + "/?" + urlencode({"project": project["id"], "reference_set": saved["id"]})
    native = mcp_call(base, token, "atlas_reference_set_get", {**args, "id": saved["id"]})["set"]
    assert native == saved and base + native["view_url"] == shared

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(base + "/?project=" + project["id"])
    prepare = page.get_by_text("Preparar referencias", exact=True)
    prepare.click()
    target = page.get_by_text(saved["name"], exact=True)
    target.click()
    target.locator("..").get_by_role("button", name="Copiar enlace al conjunto", exact=True).click()
    prepare.locator("..").get_by_text("Dirección copiada.", exact=True).wait_for()
    assert page.evaluate("navigator.clipboard.readText()") == shared

    page.goto(shared)
    page.wait_for_function("(title) => document.activeElement?.textContent === title", arg=saved["name"])
    assert prepare.locator("..").evaluate("panel => panel.open")
    assert target.locator("..").evaluate("panel => panel.open")
    assert page.get_by_text(other["name"], exact=True).locator("..").evaluate("panel => !panel.open")
    assert target.locator("..").get_by_role("link", name="synthetic.txt", exact=True).is_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    mcp_call(base, token, "atlas_reference_set_remove", {**args, "id": saved["id"]})
    page.reload()
    prepare.locator("..").get_by_text("Este conjunto ya no está disponible.", exact=True).wait_for()
    assert page.get_by_text(other["name"], exact=True).is_visible()
    page.close()


def test_rename_a_saved_set_and_keep_its_direct_link(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic named set"})["project"]
    args = {"project_id": project["id"]}
    path = Path(project["shared_path"]) / "synthetic.txt"
    path.write_bytes(b"Illustrative report")
    file = store.dispatch("atlas_file_register", {**args, "relative_path": "shared/synthetic.txt"})["file"]
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Recepciones sintéticas", "file_ids": [file["id"]],
    })["set"]
    shared = base + saved["view_url"]

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(shared)
    panel = page.get_by_text(saved["name"], exact=True).locator("..")
    panel.get_by_text("Cambiar nombre del conjunto", exact=True).click()
    panel.get_by_label("Nuevo nombre").fill("Material para el cuaderno")
    panel.get_by_role("button", name="Guardar nombre", exact=True).click()
    page.get_by_text("Nombre del conjunto actualizado.", exact=True).wait_for()

    renamed = mcp_call(base, token, "atlas_reference_set_get", {**args, "id": saved["id"]})["set"]
    assert renamed == {**saved, "name": "Material para el cuaderno"}
    page.reload()
    summary = page.get_by_text(renamed["name"], exact=True)
    summary.locator("..").get_by_role("link", name="synthetic.txt", exact=True).wait_for()
    assert page.url == shared
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_duplicate_a_saved_set_with_its_exact_order(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic collection"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    files = []
    for name in ("notes.txt", "inventory.csv"):
        (folder / name).write_bytes(f"First revision of {name}".encode())
        files.append(store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"])
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Selección de revisión", "file_ids": [file["id"] for file in reversed(files)],
    })["set"]
    (folder / "inventory.csv").write_bytes(b"Changed inventory")
    store.dispatch("atlas_file_resolve", {"file_id": files[1]["id"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.goto(base + saved["view_url"])
    page.get_by_role("button", name="Duplicar conjunto", exact=True).click()
    copy_heading = page.get_by_text("Copia de Selección de revisión", exact=True)
    copy_heading.wait_for()
    copy, original = mcp_call(base, token, "atlas_reference_sets", args)["sets"]
    assert original == saved
    assert copy["id"] != saved["id"]
    assert copy["files"] == saved["files"]
    assert page.url == base + copy["view_url"]
    assert copy_heading.locator("..").get_by_role("link").all_inner_texts() == ["inventory.csv", "notes.txt"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_copy_a_saved_set_with_current_revisions(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic revised collection"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    files = []
    for name in ("notes.txt", "inventory.csv"):
        (folder / name).write_bytes(f"First revision of {name}".encode())
        files.append(store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"])
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Revisión de partida", "file_ids": [file["id"] for file in files],
    })["set"]
    (folder / "inventory.csv").write_bytes(b"Changed inventory")
    changed = store.dispatch("atlas_file_resolve", {"file_id": files[1]["id"]})["file"]
    (folder / "notes.txt").unlink()

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.goto(base + saved["view_url"])
    page.get_by_role("button", name="Crear copia con las revisiones actuales", exact=True).click()
    copy_heading = page.get_by_text("Revisiones actuales de Revisión de partida", exact=True)
    copy_heading.wait_for()
    copy, original = mcp_call(base, token, "atlas_reference_sets", args)["sets"]
    assert original == saved
    assert copy["id"] != saved["id"] and page.url == base + copy["view_url"]
    assert [(entry["revision"], entry["present_when_saved"]) for entry in copy["files"]] == [
        (files[0]["revision"], False), (changed["revision"], True),
    ]
    panel = copy_heading.locator("..")
    assert panel.get_by_role("link", name="inventory.csv").get_attribute("href") == "/?" + urlencode({
        "file": changed["id"], "revision": changed["revision"],
    })
    panel.get_by_text("Revisión no disponible al guardar.", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_check_a_reference_set_against_its_live_originals(catalogue, headless):
    import hashlib

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic original checks"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    originals = {}
    for name in ("changed.txt", "missing.txt", "same.txt"):
        (folder / name).write_bytes(f"Initial {name}".encode())
        originals[name] = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Comprobar conjunto sintético", "file_ids": [file["id"] for file in originals.values()],
    })["set"]
    new_bytes = b"New bytes in the original"
    (folder / "changed.txt").write_bytes(new_bytes)
    (folder / "missing.txt").unlink()
    current_hash = "sha256:" + hashlib.sha256(new_bytes).hexdigest()

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + saved["view_url"])
    panel = page.get_by_text(saved["name"], exact=True).locator("..")
    panel.get_by_role("button", name="Comprobar conjunto con los originales", exact=True).click()
    panel.get_by_text("Modificados (1) · Ausentes (1) · Sin cambios (1)", exact=True).wait_for()
    historical = panel.get_by_role("link", name="changed.txt", exact=True)
    assert historical.get_attribute("href") == saved["files"][0]["view_url"]
    assert historical.locator("..").get_by_role("link", name="Abrir revisión actual", exact=True).get_attribute("href") == (
        "/?" + urlencode({"file": originals["changed.txt"]["id"], "revision": current_hash})
    )
    panel.get_by_text("Original ausente.", exact=True).wait_for()
    panel.get_by_text("Original sin cambios.", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    checked = mcp_call(base, token, "atlas_reference_set_check", {**args, "id": saved["id"]})["files"]
    assert [entry["state"] for entry in checked] == ["changed", "missing", "unchanged"]
    assert checked[0]["current"]["revision"] == current_hash and checked[1]["current"] is None
    assert [entry["revision"] for entry in checked] == [file["revision"] for file in originals.values()]
    assert mcp_call(base, token, "atlas_reference_set_get", {**args, "id": saved["id"]})["set"] == saved
    page.close()


def test_keep_a_saved_sets_available_revisions_in_one_action(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic retained set"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    originals = {"notes.txt": b"First notes", "outline.txt": b"First outline", "changed.txt": b"Earlier example"}
    files = {}
    for name, content in originals.items():
        (folder / name).write_bytes(content)
        files[name] = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Conjunto sintético", "file_ids": [file["id"] for file in files.values()],
    })["set"]
    (folder / "changed.txt").write_bytes(b"Later example")
    store.dispatch("atlas_file_resolve", {"file_id": files["changed.txt"]["id"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + saved["view_url"])
    panel = page.get_by_text(saved["name"], exact=True).locator("..")
    panel.get_by_role("button", name="Conservar revisiones del conjunto", exact=True).click()
    panel.get_by_text("Revisiones conservadas: 2 de 3.", exact=True).wait_for()
    missing = panel.get_by_role("link", name="changed.txt", exact=True).locator("..")
    assert missing.get_by_text("Bytes de la revisión no disponibles.", exact=False).is_visible()

    for name in ("notes.txt", "outline.txt"):
        (folder / name).write_bytes(b"Later rewrite")
        store.dispatch("atlas_file_resolve", {"file_id": files[name]["id"]})
    retained = mcp_call(base, token, "atlas_reference_set_keep", {**args, "id": saved["id"]})
    assert [(file["title"], file["state"]) for file in retained["files"]] == [
        ("notes.txt", "kept"), ("outline.txt", "kept"), ("changed.txt", "revision_unavailable"),
    ]
    for name in ("notes.txt", "outline.txt"):
        file = files[name]
        revision = urlencode({"revision": file["revision"]})
        download = page.request.get(f"{base}/api/files/{file['id']}/download?{revision}")
        assert download.ok and download.body() == originals[name]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_download_a_saved_set_at_exact_revisions(catalogue, headless):
    from zipfile import ZipFile

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic exact selection"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    originals = {"current.txt": b"Current text", "unkept.csv": b"Original table", "kept.txt": b"Kept text"}
    files = {}
    for name, content in originals.items():
        (folder / name).write_bytes(content)
        files[name] = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
    ordered = ["kept.txt", "unkept.csv", "current.txt"]
    kept = files["kept.txt"]
    store.dispatch("atlas_file_revision_keep", {"file_id": kept["id"], "revision": kept["revision"]})
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Synthetic archive", "file_ids": [files[name]["id"] for name in ordered],
    })["set"]
    for name in ("kept.txt", "unkept.csv"):
        (folder / name).write_bytes(b"Changed original")
        store.dispatch("atlas_file_resolve", {"file_id": files[name]["id"]})

    descriptor = mcp_call(base, token, "atlas_reference_set_bundle", {**args, "id": saved["id"]})
    assert descriptor["file_count"] == 3
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES", accept_downloads=True)
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Preparar referencias", exact=True).click()
    page.get_by_text(saved["name"], exact=True).click()
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Descargar conjunto en ZIP", exact=True).click()
    download = downloaded.value
    assert download.url == base + descriptor["download_url"]
    assert download.suggested_filename == descriptor["filename"]
    with ZipFile(download.path()) as archive:
        manifest = json.loads(archive.read("atlas-manifest.json"))
        assert manifest["set"]["id"] == saved["id"] and manifest["set"]["name"] == saved["name"]
        assert [entry["title"] for entry in manifest["files"]] == ordered
        for expected, entry in zip(saved["files"], manifest["files"], strict=True):
            assert entry["revision"] == expected["revision"] and entry["view_url"] == expected["view_url"]
            if entry["title"] == "unkept.csv":
                assert entry["state"] == "revision_unavailable" and "entry" not in entry
            else:
                assert entry["state"] == "included"
                assert archive.read(entry["entry"]) == originals[entry["title"]]
        assert archive.namelist() == ["files/1/kept.txt", "files/3/current.txt", "atlas-manifest.json"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_download_the_reference_selection_as_a_zip_with_an_exact_manifest(catalogue, headless):
    import hashlib
    from zipfile import ZipFile

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    folder = Path(project["shared_path"])
    files = []
    for name in ("first.csv", "second.txt", "missing.txt"):
        (folder / name).write_bytes(name.encode())
        files.append(store.dispatch("atlas_file_register", {
            "project_id": project["id"], "relative_path": f"shared/{name}",
        })["file"])
    (folder / "missing.txt").unlink()
    current = b"synthetic new bytes"
    (folder / "first.csv").write_bytes(current)
    ordered = [files[1], files[0], files[2]]
    ids = [file["id"] for file in ordered]
    descriptor = mcp_call(base, token, "atlas_project_bundle", {"project_id": project["id"], "file_ids": ids})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Prepare references", exact=True).click()
    for file_id in ids:
        page.locator("#context-file").select_option(file_id)
        page.get_by_role("button", name="Add to the selection").click()
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Download selection as ZIP").click()
    assert downloaded.value.suggested_filename == descriptor["filename"]
    assert downloaded.value.url == base + descriptor["download_url"]
    with ZipFile(downloaded.value.path()) as archive:
        assert archive.namelist() == ["shared/second.txt", "shared/first.csv", "atlas-manifest.json"]
        assert archive.read("shared/first.csv") == current
        manifest = json.loads(archive.read("atlas-manifest.json"))
    assert [entry["uri"] for entry in manifest["files"]] == [file["uri"] for file in ordered]
    assert manifest["files"][1]["revision"] == "sha256:" + hashlib.sha256(current).hexdigest()
    assert manifest["files"][2]["state"] == "missing"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_keep_available_result_revisions_in_one_action(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic result versions"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    originals = {"report.txt": b"First report", "source.txt": b"Exact source", "notes.txt": b"Unkept notes"}
    files = {}
    for name, content in originals.items():
        (folder / name).write_bytes(content)
        files[name] = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
    result = store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [files[name]["id"] for name in ("source.txt", "notes.txt")],
        "source_revisions": {files[name]["id"]: files[name]["revision"] for name in ("source.txt", "notes.txt")},
        "output_id": files["report.txt"]["id"], "recipe": {"operation": "summary", "version": "1"},
    })
    (folder / "notes.txt").write_bytes(b"Revised notes")
    store.dispatch("atlas_file_resolve", {"file_id": files["notes.txt"]["id"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Pendientes del proyecto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("button", name="Conservar revisiones del resultado", exact=True).click()
    panel.get_by_text("Revisiones conservadas: 2 de 3.", exact=True).wait_for()
    notice = panel.get_by_text("Revisión sin bytes disponibles", exact=False)
    assert notice.get_by_role("link", name="notes.txt").get_attribute("href") == "/?" + urlencode({
        "file": files["notes.txt"]["id"], "revision": files["notes.txt"]["revision"],
    })

    for name in ("report.txt", "source.txt"):
        (folder / name).write_bytes(b"Updated original")
        store.dispatch("atlas_file_resolve", {"file_id": files[name]["id"]})
    kept = mcp_call(base, token, "atlas_result_keep", {"result_id": result["id"]})
    assert {file["title"]: file["state"] for file in kept["files"]} == {
        "report.txt": "kept", "source.txt": "kept", "notes.txt": "revision_unavailable",
    }
    for name in ("report.txt", "source.txt"):
        file = files[name]
        revision = urlencode({"revision": file["revision"]})
        download = page.request.get(f"{base}/api/files/{file['id']}/download?{revision}")
        assert download.ok and download.body() == originals[name]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_save_a_result_as_a_set_of_its_exact_revisions(catalogue, headless):
    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic result set"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    for name in ("source.txt", "report.txt"):
        (folder / name).write_bytes(name.encode())
    source, output = (store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
                      for name in ("source.txt", "report.txt"))
    store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"]], "source_revisions": {source["id"]: source["revision"]},
        "output_id": output["id"], "recipe": {"operation": "summary", "version": "1"},
    })
    (folder / "source.txt").write_bytes(b"Changed synthetic original")
    store.dispatch("atlas_file_resolve", {"file_id": source["id"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Pendientes del proyecto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("button", name="Guardar resultado como conjunto", exact=True).click()
    opened = panel.get_by_role("link", name="Abrir conjunto guardado", exact=True)
    opened.wait_for()
    saved, = mcp_call(base, token, "atlas_reference_sets", args)["sets"]
    assert [(file["revision"], file["present_when_saved"]) for file in saved["files"]] == [
        (output["revision"], True), (source["revision"], False),
    ]
    assert opened.get_attribute("href") == saved["view_url"]
    opened.click()
    references = page.get_by_text("Conjuntos guardados", exact=True).locator("..")
    source_link = references.get_by_role("link", name="source.txt", exact=True)
    assert source_link.get_attribute("href") == saved["files"][1]["view_url"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_download_a_result_with_its_recorded_output_and_source_revisions(catalogue, headless):
    from zipfile import ZipFile

    store, base, token = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic result"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    originals = {
        "report.txt": b"Historical report",
        "source.txt": b"Historical source",
        "notes.txt": b"Unpreserved notes",
    }
    files = {}
    for name, content in originals.items():
        (folder / name).write_bytes(content)
        files[name] = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
    output, source, notes = files.values()
    for file in (output, source):
        store.dispatch("atlas_file_revision_keep", {"file_id": file["id"], "revision": file["revision"]})
    recipe = {"operation": "summary", "version": "1"}
    result = store.dispatch("atlas_derived_publish", {
        **args, "source_ids": [source["id"], notes["id"]],
        "source_revisions": {file["id"]: file["revision"] for file in (source, notes)},
        "output_id": output["id"], "recipe": recipe,
    })
    for name in originals:
        (folder / name).write_bytes(b"New content at the same path")
        store.dispatch("atlas_file_resolve", {"file_id": files[name]["id"]})

    descriptor = mcp_call(base, token, "atlas_result_bundle", {"result_id": result["id"]})
    assert descriptor["result_uri"] == result["uri"]
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB", accept_downloads=True)
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    page.get_by_text("Project items to review", exact=True).click()
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Download result as ZIP", exact=True).click()
    download = downloaded.value
    assert download.url == base + descriptor["download_url"]
    assert download.suggested_filename == descriptor["filename"]
    with ZipFile(download.path()) as archive:
        manifest = json.loads(archive.read("atlas-manifest.json"))
        assert manifest["result"]["uri"] == result["uri"]
        assert {key: manifest["result"]["recipe"][key] for key in recipe} == recipe
        assert manifest["files"][0]["role"] == "output"
        entries = {entry["title"]: entry for entry in manifest["files"]}
        assert set(entries) == set(originals)
        for name, entry in entries.items():
            assert entry["revision"] == files[name]["revision"]
            if name == "notes.txt":
                assert entry["state"] == "revision_unavailable" and "entry" not in entry
            else:
                assert entry["state"] == "included"
                assert archive.read(entry["entry"]) == originals[name]
        assert len(archive.namelist()) == 3
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_resume_only_the_visible_project_handoffs(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic handoff results"})["project"]
    args = {"project_id": project["id"]}
    folder = Path(project["shared_path"])
    notebook = {"uri": "hoard://hypatia/subject/synthetic-review", "revision": "current"}
    imported, queried, ready = [], [], set()

    def receiver(app, tool, arguments, **opts):
        assert app == "hypatia"
        request = arguments["request_id"]
        receipt = {"request_id": request, "status": "pending"}
        if tool == "study_import_passages":
            imported.append(request)
        else:
            assert tool == "family_delivery_get"
            queried.append(request)
            if request in ready:
                receipt.update(status="done", result={**notebook, "revision": "confirmed-notebook"},
                               outputs=[], details={})
        return {"ok": True, "result": receipt}

    monkeypatch.setattr(family, "call", receiver)
    names = ("Lote rojo.txt", "Lote azul.txt", "Otro.txt")
    receipts = []
    for name in names:
        quote = f"Synthetic passage for {name}"
        (folder / name).write_text(quote, encoding="utf-8")
        file = store.dispatch("atlas_file_register", {**args, "relative_path": f"shared/{name}"})["file"]
        anchor = store.dispatch("atlas_anchor_create", {
            "file_id": file["id"], "kind": "text", "label": "Synthetic passage", "selector": {"quote": quote},
        })["anchor"]
        receipts.append(store.dispatch("atlas_study_passages_send", {
            "file_id": file["id"], "anchor_ids": [anchor["id"]], "notebook": notebook,
        }))
    visible_ids = [receipt["request_id"] for receipt in receipts[:2]]
    ready.add(visible_ids[0])

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Intercambios del proyecto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("searchbox", name="Buscar intercambios").fill("lote")
    panel.get_by_role("button", name="Retomar envíos visibles", exact=True).click()
    panel.get_by_text("Confirmados (1) · Sin confirmar (1)", exact=True).wait_for()
    panel.get_by_role("link", name="Abrir resultado del envío", exact=True).wait_for()
    assert set(queried) == set(visible_ids) and len(queried) == 2
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()

    ready.add(visible_ids[1])
    verified = mcp_call(base, token, "atlas_project_handoffs_resume", {**args, "request_ids": visible_ids})["receipts"]
    assert [(receipt["request_id"], receipt["status"]) for receipt in verified] == [
        (request, "done") for request in visible_ids
    ]
    assert len(imported) == 3 and queried.count(visible_ids[0]) == 1
    assert receipts[2]["request_id"] not in queried


def test_save_filtered_receipts_at_their_confirmed_revisions(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic received selection"})["project"]
    args = {"project_id": project["id"]}
    current, current_receipt = _synthetic_design_receipt(store, project, "rojo.csv", "red-receipt", {
        "uri": "hoard://example/design/red", "locator": "part:red",
    })
    older, older_receipt = _synthetic_design_receipt(store, project, "azul.csv", "blue-receipt", {
        "uri": "hoard://example/design/blue", "locator": "part:blue",
    })
    (Path(project["shared_path"]) / "azul.csv").write_bytes(b"Changed after receiving")
    store.dispatch("atlas_file_resolve", {"file_id": older["id"]})

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Intercambios del proyecto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("searchbox", name="Buscar intercambios").fill("azul")
    panel.get_by_role("link", name="Abrir archivo · azul.csv", exact=True).wait_for()
    panel.get_by_role("button", name="Guardar recepciones como conjunto", exact=True).click()
    opened = panel.get_by_role("link", name="Abrir conjunto guardado", exact=True)
    opened.wait_for()
    selected, = mcp_call(base, token, "atlas_reference_sets", args)["sets"]
    entry, = selected["files"]
    assert entry["revision"] == older_receipt["result"]["revision"] and not entry["present_when_saved"]
    assert opened.get_attribute("href") == selected["view_url"]
    opened.click()
    saved_panel = page.get_by_text(selected["name"], exact=True).locator("..")
    saved_panel.get_by_role("link", name="azul.csv", exact=True).wait_for()
    assert saved_panel.get_by_role("link", name="rojo.csv", exact=True).count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    saved = mcp_call(base, token, "atlas_reference_set_from_deliveries", {
        **args, "name": "Recepciones sintéticas", "request_ids": [current_receipt["request_id"],
                                                                older_receipt["request_id"]],
    })["set"]
    assert [(file["uri"], file["revision"], file["present_when_saved"]) for file in saved["files"]] == [
        (current["uri"], current["revision"], True), (older["uri"], older["revision"], False),
    ]
    page.close()


def test_append_visible_receipts_to_a_saved_set(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic received selection"})["project"]
    args = {"project_id": project["id"]}
    red, _ = _synthetic_design_receipt(store, project, "rojo.csv", "red-receipt", {
        "uri": "hoard://example/design/red",
    })
    blue, receipt = _synthetic_design_receipt(store, project, "azul.csv", "blue-receipt", {
        "uri": "hoard://example/design/blue",
    })
    saved = store.dispatch("atlas_reference_set_save", {
        **args, "name": "Selección de revisión", "file_ids": [red["id"]],
    })["set"]
    (Path(project["shared_path"]) / "azul.csv").write_bytes(b"Changed after receiving")

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.goto(base + "/?" + urlencode({"project": project["id"], "handoffs": "incoming", "handoff_query": "azul"}))
    panel = page.get_by_text("Intercambios del proyecto", exact=True).locator("..")
    panel.get_by_text("Añadir recepciones a un conjunto", exact=True).click()
    panel.get_by_role("combobox", name="Conjunto de destino").select_option(saved["id"])
    add = panel.get_by_role("button", name="Añadir recepciones visibles")
    add.click()
    panel.get_by_text("Recepciones añadidas: 1.", exact=True).wait_for()
    add.click()
    panel.get_by_text("Recepciones añadidas: 0.", exact=True).wait_for()

    updated, = mcp_call(base, token, "atlas_reference_sets", args)["sets"]
    assert updated["id"] == saved["id"]
    first, second = updated["files"]
    assert first == saved["files"][0]
    assert (second["uri"], second["revision"], second["present_when_saved"]) == (
        blue["uri"], receipt["result"]["revision"], False,
    )
    panel.get_by_role("link", name="Abrir conjunto guardado", exact=True).click()
    page.get_by_text(saved["name"], exact=True).locator("..").get_by_role("link", name="azul.csv").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_search_project_handoffs_and_reopen_the_shared_query(catalogue, headless, monkeypatch):
    from atlas_hoard.hoard_link import fam_open

    store, base, token = catalogue
    monkeypatch.setattr(fam_open, "describe", lambda uri: {"ok": False})
    project = store.dispatch("atlas_project_create", {"name": "Synthetic dispatch search"})["project"]
    names = ("Diseño azul.csv", "Inventario rojo.csv")
    for number, name in enumerate(names):
        _synthetic_design_receipt(store, project, name, f"sample-{number}", {
            "uri": f"hoard://example/design/part-{number}", "locator": "section:overview",
        })
    report = mcp_call(base, token, "atlas_project_handoffs", {"project_id": project["id"]})
    assert {item["file"]["title"] for item in report["incoming"]} == set(names)

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="es-ES")
    page.set_default_timeout(10000)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(base + "/?project=" + project["id"])
    summary = page.get_by_text("Intercambios del proyecto", exact=True)
    summary.click()
    panel = summary.locator("..")
    panel.get_by_role("link", name=f"Abrir archivo · {names[1]}", exact=True).wait_for()
    query = panel.get_by_role("searchbox", name="Buscar intercambios")
    mode = panel.get_by_role("combobox", name="Mostrar intercambios")
    mode.select_option("incoming")
    query.fill("sin coincidencias")
    panel.get_by_text("No hay intercambios que coincidan.", exact=True).wait_for()
    query.fill("diseno example")
    panel.get_by_role("link", name=f"Abrir archivo · {names[0]}", exact=True).wait_for()
    assert panel.get_by_role("link", name=f"Abrir archivo · {names[1]}", exact=True).count() == 0
    panel.get_by_role("button", name="Copiar enlace de intercambios", exact=True).click()
    panel.get_by_text("Dirección copiada.", exact=True).wait_for()
    shared = base + "/?" + urlencode({"project": project["id"], "handoffs": "incoming", "handoff_query": "diseno example"})
    assert page.evaluate("navigator.clipboard.readText()") == shared

    page.reload()
    panel.get_by_role("link", name=f"Abrir archivo · {names[0]}", exact=True).wait_for()
    assert page.url == shared
    assert query.input_value() == "diseno example" and mode.input_value() == "incoming"
    assert panel.get_by_role("link", name=f"Abrir archivo · {names[1]}", exact=True).count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_project_shortcut_opens_unconfirmed_handoffs(catalogue, headless):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Synthetic handoffs"})["project"]
    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    address = base + "/?" + urlencode({"project": project["id"]})
    page.goto(address)
    shortcuts = page.get_by_role("navigation", name="Project shortcuts", exact=True)
    shortcuts.get_by_role("link", name="Unconfirmed sends", exact=True).click()

    panel = page.get_by_text("Project handoffs", exact=True).locator("..")
    panel.get_by_text("No handoffs match.", exact=True).wait_for()
    selector = panel.get_by_role("combobox", name="Show handoffs")
    assert page.url == address + "&handoffs=pending"
    assert panel.evaluate("(panel) => panel.open")
    assert selector.input_value() == "pending"
    assert selector.evaluate("(filter) => filter === document.activeElement")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def test_project_handoff_filter_opens_and_survives_reload_from_its_link(catalogue, headless, monkeypatch):
    store, base, _ = catalogue
    project = store.dispatch("atlas_project_create", {"name": "Example inventory"})["project"]
    path = Path(project["shared_path"]) / "synthetic.csv"
    path.write_bytes(b"item,quantity\nblue,2\n")
    file = store.dispatch("atlas_file_register", {
        "project_id": project["id"], "relative_path": "shared/synthetic.csv",
    })["file"]

    def pending(app, tool, args, **opts):
        assert (app, tool) == ("nightingale", "dataset_from_revision")
        return {"ok": True, "result": {"status": "pending", "request_id": args["request_id"], "job_id": "example"}}

    monkeypatch.setattr(family, "call", pending)
    store.dispatch("atlas_file_dataset_send_revision", {
        "file_id": file["id"], "revision": file["revision"], "row_key": "item",
        "columns": [{"name": "item", "type": "text"}, {"name": "quantity", "type": "integer"}],
    })

    page = headless.new_page(viewport={"width": 1440, "height": 900}, locale="en-GB")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    address = base + "/?project=" + project["id"]
    page.goto(address + "&handoffs=pending")
    panel = page.get_by_text("Project handoffs", exact=True).locator("..")
    selector = panel.get_by_role("combobox", name="Show handoffs")
    panel.get_by_text("Awaiting confirmation.", exact=True).wait_for()
    assert selector.input_value() == "pending"
    selector.select_option("incoming")
    panel.get_by_text("No handoffs match.", exact=True).wait_for()
    assert page.url == address + "&handoffs=incoming"

    panel.get_by_role("button", name="Copy handoffs link").click()
    panel.get_by_text("Address copied.", exact=True).wait_for()
    assert page.evaluate("navigator.clipboard.readText()") == page.url
    page.reload()
    panel.get_by_text("No handoffs match.", exact=True).wait_for()
    assert selector.input_value() == "incoming"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()
