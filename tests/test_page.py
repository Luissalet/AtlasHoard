"""The page as a person uses it: the list, a file opened to read and write, a table by its cells, the jobs and the narrow layout."""

from pathlib import Path

import pytest

from tests.test_project_catalogue import catalogue, headless  # noqa: F401  (fixtures)

TABLE = "Lighthouse,Keeper,Since\nPunta Candela,Ines,1998\nCabo Merla,Damian,1989\n"


@pytest.fixture
def project(catalogue):
    store, _base, _token = catalogue
    made = store.dispatch("atlas_project_create", {"name": "Salt and light", "goal": "A report", "members": ["writer"]})["project"]
    folder = Path(made["shared_path"])
    (folder / "script.md").write_text("# Salt and light\n\nEleven keepers are left.\n\n- Call the port\n", encoding="utf-8")
    (folder / "keepers.csv").write_text(TABLE, encoding="utf-8")
    (folder / "notes.txt").write_text("Loose notes. " * 30, encoding="utf-8")
    files = {name: store.dispatch("atlas_file_register", {"project_id": made["id"], "relative_path": "shared/" + name, "title": title})["file"]
             for name, title in (("script.md", "Script"), ("keepers.csv", "Keepers"), ("notes.txt", "Notes"))}
    return {"store": store, "project": made, "files": files, "folder": folder}


def opened(headless, base, project, **options):
    page = headless.new_page(**{"viewport": {"width": 1440, "height": 900}, "locale": "en-GB", **options})
    page.set_default_timeout(8000)
    page.goto(base + "/?project=" + project["project"]["id"])
    page.locator("#files tbody tr").first.wait_for()
    return page


def titles(page):
    return page.locator("#files tbody .c-title").all_inner_texts()


def test_filter_sort_and_choose_a_file(catalogue, headless, project):
    page = opened(headless, catalogue[1], project)
    page.get_by_role("button", name="Size").click()
    assert titles(page)[0] == "Notes"
    page.locator("#files th button").first.click()
    assert titles(page) == ["Keepers", "Notes", "Script"]
    page.locator("#file-query").fill("scri")
    assert titles(page) == ["Script"]
    page.locator("#file-query").press("ArrowDown")
    page.keyboard.press("ArrowUp")
    page.locator("#files tbody tr").click()
    page.locator("#file-details").get_by_role("heading", name="Script").wait_for()
    assert page.locator('#files tr[aria-selected="true"]').count() == 1
    page.locator("#file-query").fill("nothing like it")
    page.get_by_role("button", name="Clear the filters").click()
    assert len(titles(page)) == 3
    page.close()


def test_read_write_and_take_back_a_text(catalogue, headless, project):
    page = opened(headless, catalogue[1], project)
    path = project["folder"] / "script.md"
    before = path.read_text(encoding="utf-8")
    page.locator("#files tbody tr", has_text="Script").dblclick()
    page.locator(".sheet h2", has_text="Salt and light").wait_for()
    page.get_by_role("button", name="Edit", exact=True).click()
    page.locator(".writing").fill(before.replace("Eleven", "Twelve"))
    page.keyboard.press("Control+s")
    page.locator(".sheet", has_text="Twelve keepers").wait_for()
    assert "Twelve keepers" in path.read_text(encoding="utf-8")
    page.locator("#message").get_by_role("button", name="Undo").click()
    page.locator(".sheet", has_text="Eleven keepers").wait_for()
    assert path.read_text(encoding="utf-8") == before
    page.get_by_role("button", name="Files", exact=True).click()
    assert len(titles(page)) == 3
    page.close()


def test_edit_a_table_by_its_cells(catalogue, headless, project):
    page = opened(headless, catalogue[1], project)
    path = project["folder"] / "keepers.csv"
    page.locator("#files tbody tr", has_text="Keepers").dblclick()
    page.locator(".grid td", has_text="1989").dblclick()
    page.keyboard.type("1991")
    page.keyboard.press("Enter")
    page.locator(".grid td", has_text="1991").wait_for()
    assert path.read_text(encoding="utf-8") == TABLE.replace("1989", "1991")
    page.get_by_role("button", name="Add row").click()
    page.locator(".grid td", has_text="New row").wait_for()
    page.locator(".grid td", has_text="Punta Candela").click()
    page.get_by_role("button", name="Remove row").click()
    page.locator(".grid td", has_text="Punta Candela").wait_for(state="detached")
    assert path.read_text(encoding="utf-8").splitlines()[1:] == ["Cabo Merla,Damian,1991", "New row,,"]
    page.close()


@pytest.mark.parametrize("first, text", [
    ("x1,uno\u2028dos\n", "a,b\n{}x2,tres\nx3,cuatro\n"), ("x1,uno\x0bdos\x0cy\x85\n", "a,b\n{}x2,tres\nx3,cuatro\n"),
    ('x1,"uno\n\ndos"\n', "a,b\n\n{}\nx2,tres\nx3,cuatro\n\n"), ("x1,1\n", "a,b\n{}\nx3,cuatro")])
def test_a_cell_edited_leaves_every_other_character_where_it_was(first, text):
    from atlas_hoard.file_text import write_table

    def one(table):
        table["rows"][-1]["cells"]["b"] = "cinco"

    whole = text.format(first)
    assert write_table(whole, ".csv", one) == whole.replace("cuatro", "cinco")
    assert write_table(whole, ".csv", lambda table: table["rows"].pop(0)) == text.format("")


def test_table_edit_names_what_is_missing(catalogue, project):
    store = catalogue[0]
    file_id = project["files"]["keepers.csv"]["id"]
    with pytest.raises(Exception, match="the columns are Lighthouse, Keeper, Since"):
        store.dispatch("atlas_table_edit", {"file_id": file_id, "set": [{"row": "Cabo Merla", "column": "Year", "value": "1"}]})
    with pytest.raises(Exception, match="no row"):
        store.dispatch("atlas_table_edit", {"file_id": file_id, "remove": ["Nobody"]})
    with pytest.raises(Exception, match="edited by cells"):
        store.dispatch("atlas_table_edit", {"file_id": project["files"]["script.md"]["id"], "remove": ["x"]})


def test_build_a_job_and_hand_in_its_step(catalogue, headless, project):
    store, base, _ = catalogue
    page = opened(headless, base, project)
    page.route("**/api/agent/call", lambda route: route.fulfill(json={"ok": True, "result": {"ok": True, "options": [
        {"to": "deck", "app": "cicero", "does": {"es": "montar la presentación", "en": "build the presentation"}, "time": "minutes"}]}})
        if "atlas_step_options" in (route.request.post_data or "") else route.continue_())
    page.get_by_role("tab", name="Jobs").click()
    page.get_by_role("button", name="New job").click()
    page.get_by_label("File it starts from").select_option(label="Script")
    page.get_by_role("button", name="build the presentation").click()
    page.get_by_role("button", name="Someone does it").click()
    page.get_by_role("button", name="Start", exact=True).click()
    page.get_by_text("Build the presentation", exact=True).wait_for()
    page.locator(".steps select").select_option(label="Notes")
    page.locator('.steps li[data-state="done"]').wait_for()
    assert page.locator('.steps li[data-state="ready"]').inner_text().startswith("Review")
    run = store.dispatch("atlas_runs", {"project_id": project["project"]["id"]})["runs"][0]
    assert (run["done"], run["total"]) == (1, 2)
    page.close()


def test_the_narrow_page_shows_one_panel_at_a_time(catalogue, headless, project):
    page = opened(headless, catalogue[1], project, viewport={"width": 390, "height": 844})
    fits = "document.documentElement.scrollWidth <= innerWidth"
    assert not page.locator("#inspector").is_visible() and not page.locator("#lateral").is_visible()
    page.get_by_role("button", name="Projects", exact=True).click()
    assert page.locator("#projects").is_visible() and page.evaluate(fits)
    page.locator("#projects button").first.click()
    page.locator("#files tbody tr", has_text="Notes").click()
    page.locator("#file-details").get_by_role("heading", name="Notes").wait_for()
    assert page.evaluate(fits)
    page.get_by_role("button", name="Back").click()
    assert page.locator("#files").is_visible()
    page.close()


def test_the_shared_look_and_gestures_are_served(catalogue, headless, project):
    page = opened(headless, catalogue[1], project)
    info = page.request.get(catalogue[1] + "/api/family/gestures/info").json()
    assert info["app"] == "atlas" and info["things"]
    assert "--hoard-deep" in page.request.get(catalogue[1] + "/api/family/theme.css").text()
    assert page.request.get(catalogue[1] + "/api/family/hub/api/config").status == 404
    assert page.request.get(catalogue[1] + "/api/family/faults/here?screen=%2F").status == 200      # what is told to be wrong here
    page.locator("#files tbody tr", has_text="Script").click()
    page.locator('#files tr[aria-selected="true"]').press("Space")
    page.get_by_role("dialog").get_by_text("Eleven keepers", exact=False).first.wait_for()
    page.close()
