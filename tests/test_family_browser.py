"""Exercise the shipped UI on an isolated server with synthetic records."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from atlas_hoard.hoard_link import fam_open

from test_family_related import app, hit


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        options = {"headless": True}
        if os.environ.get("ATLAS_TEST_CHROMIUM"):
            options["executable_path"] = os.environ["ATLAS_TEST_CHROMIUM"]
        chromium = playwright.chromium.launch(**options)
        try:
            yield chromium
        finally:
            chromium.close()


@pytest.fixture
def records(app):
    store, project = app["store"], app["project"]

    def register(name, title):
        (Path(project["shared_path"]) / name).write_text("Example line", encoding="utf-8")
        return store.dispatch("atlas_file_register", {"project_id": project["id"],
                              "relative_path": "shared/" + name, "app": "writer", "title": title}, "ui")["file"]

    file = register("example.txt", "Example <b>literal</b> " + "Example" * 20)
    output = register("output.txt", "Example output")
    anchor = store.dispatch("atlas_anchor_create", {"file_id": file["id"], "kind": "text",
                            "selector": {"quote": "Example line"}, "label": "Example anchor"}, "ui")["anchor"]
    result = store.dispatch("atlas_derived_publish", {"project_id": project["id"], "source_ids": [file["id"]],
                            "source_revisions": {file["id"]: file["revision"]}, "output_id": output["id"],
                            "recipe": {"operation": "example", "version": "1"}}, "ui")
    store.dispatch("atlas_project_update", {"project_id": project["id"],
                   "goal": "Example <b>literal</b> hoard://example/note/design"}, "ui")
    return {"project": project, "file": file, "anchor": anchor, "result": result}


@pytest.mark.parametrize(("width", "lang"), [(1440, "es"), (390, "en")])
def test_family_navigation_and_memory_states(browser, app, records, width, lang, monkeypatch):
    from playwright.sync_api import expect

    base = app["base"]
    uri = "hoard://example/note/design"
    opens = []
    resolution = {"action": "open"}
    monkeypatch.setattr(fam_open, "open_target", lambda *args, **kw: {
        "ok": True, "url": base, "app": "example", "app_name": "Example", "exact": True, **resolution})
    monkeypatch.setattr(fam_open, "open_in_app",
                        lambda uri, locator, **kw: opens.append((uri, locator, kw["start"])) or
                        {"ok": True, "opened": True, "status": 200})
    monkeypatch.setattr(fam_open, "describe", lambda uri, **kw: {
        "ok": True, "uri": uri, "app": "example", "title": "Synthetic related note", "known": True})

    context = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce",
                                  locale="es-ES" if lang == "es" else "en-US")
    page = context.new_page()
    # A slow response can finish between two Playwright assertion polls.
    # Record the live status while it is present, even on a busy browser.
    page.add_init_script("""
        window.relatedHints = [];
        new MutationObserver(() => {
            const hint = document.querySelector('.related-hint')?.textContent;
            if (hint && hint !== window.relatedHints.at(-1)) window.relatedHints.push(hint);
        }).observe(document, {childList: true, subtree: true, characterData: true});
    """)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    def log_console(event):
        if event.type != "error":
            return
        url = event.location.get("url", "")
        if "/api/locate?" in url and "404" in event.text:
            return  # The missing item is deliberately exercised below.
        if "/api/family/hub/" in url or ("/api/agent/call" in url and "404" in event.text):
            return  # No Hub runs here, and this store has no jobs.
        errors.append((url.removeprefix(base), event.text))

    page.on("console", log_console)
    if lang == "en":
        def english(route):
            response = route.fetch()
            route.fulfill(response=response, body=response.text().replace('<html lang="es"', '<html lang="en"'))
        page.route(lambda url: url.startswith(base + "/?"), english)

    def visit(kind, item_id):
        page.goto(base + "/?" + kind + "=" + item_id, wait_until="domcontentloaded")
        expect(page.locator("main")).not_to_have_attribute("aria-busy", "true")

    def fit():
        overflow = page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth ? [] :
            [...document.querySelectorAll('main *')].filter(e => e.getBoundingClientRect().right > innerWidth)
              .map(e => [e.tagName, e.className, Math.round(e.getBoundingClientRect().right)])""")
        assert not overflow, overflow

    try:
        # The deadline permits a slow but healthy response and renders the waiting state.
        def slow(query, **kwargs):
            time.sleep(2.5)
            return {"ok": True, "result": {"hits": [hit(uri, "Synthetic related note", locator="section:demo")]}}
        app["answers"]["recall"] = slow
        visit("project", records["project"]["id"])
        arrived = page.locator("#project-title[data-hoard-arrived]")
        expect(arrived).to_be_focused()
        expect(page.locator("#address-announcement")).to_contain_text(
            "Abierto desde la familia" if lang == "es" else "Opened from the family")
        expect(page.locator("#project-title p b")).to_have_count(0)
        expect(page.locator("#project-title a[data-hoard-uri]")).to_have_count(1)
        related = page.locator("hoard-related")
        if width < 760:
            page.locator(".project-title .only-narrow").click()
        expect(related).to_have_count(1)
        related.scroll_into_view_if_needed()
        page.wait_for_function("text => window.relatedHints.includes(text)",
                               arg="Sigue buscando…" if lang == "es" else "Still looking…", timeout=5000)
        link = related.get_by_role("link", name="Synthetic related note", exact=False)
        expect(link).to_be_visible(timeout=7000)
        expect(page.locator(".related-shortcut")).to_have_text("Relacionado (1)" if lang == "es" else "Related (1)")
        page.locator(".related-shortcut").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#project-related")).to_be_focused()
        link.focus()
        page.keyboard.press("Enter")
        expect(link).not_to_have_attribute("aria-busy", "true")
        assert opens == [(uri, "section:demo", False)]
        resolution["action"] = "start"
        link.press("Enter")
        dialog = page.get_by_role("alertdialog")
        expect(dialog).to_be_visible()
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        assert len(opens) == 1
        fit()

        app["answers"]["recall"] = lambda *args, **kwargs: {"ok": False, "kind": "app_down"}
        visit("file", records["file"]["id"])
        card = page.locator("#file-details[data-hoard-arrived]")
        expect(card).to_be_focused()
        expect(card.locator("h3 b")).to_have_count(0)
        expect(related).to_have_count(1)
        expect(related).to_have_attribute("uri", records["file"]["uri"])
        related.scroll_into_view_if_needed()
        expect(related).to_contain_text("memoria" if lang == "es" else "memory")
        fit()

        visit("anchor", records["anchor"]["id"])
        expect(page.locator(".anchor-item[data-hoard-arrived]")).to_be_focused()
        expect(page.locator(".anchor-item[data-hoard-arrived] h3")).to_have_text("Example anchor")
        if lang == "en":
            expect(page.get_by_role("button", name="Open place")).to_be_visible()
        fit()

        visit("result", records["result"]["id"])
        expect(page.locator(".derived-result[data-hoard-arrived]")).to_be_focused()
        expect(page.locator(".derived-result details[open]")).to_have_count(1)
        fit()

        visit("file", "missing-example")
        expect(page.get_by_role("heading", name="Este elemento ya no está" if lang == "es" else
                                                   "This item is no longer available")).to_be_focused()
        page.get_by_role("button", name="Ir a Proyectos" if lang == "es" else "Go to Projects").press("Enter")
        expect(page.locator("#projects button").first).to_be_focused()
        fit()

        # An archived project declines in the browser, even with its panel visible.
        app["store"].dispatch("atlas_project_update", {"project_id": records["project"]["id"],
                              "state": "archived"}, "ui")
        before = len(app["calls"])
        visit("project", records["project"]["id"])
        if width < 760:
            page.locator(".project-title .only-narrow").click()
        related.scroll_into_view_if_needed()
        expect(related).to_have_attribute("data-private", "")
        expect(related).to_contain_text("Elemento privado: no se consulta la memoria." if lang == "es" else
                                        "Private item: the memory is not asked.")
        assert len(app["calls"]) == before

        assert not errors, "\\n".join(str(error) for error in errors)
    finally:
        context.close()


def test_derived_result_address_is_exposed_through_stdio(app, records, tmp_path):
    token = tmp_path / "test-token"
    token.write_text("operator-token", encoding="utf-8")
    def request(method, **params):
        return json.dumps({"jsonrpc": "2.0", "id": method, "method": method, "params": params})

    messages = [request("initialize"), request("tools/call", name="atlas_derived_results",
                arguments={"project_id": records["project"]["id"]})]
    response = subprocess.run([sys.executable, "mcp_server.py"], input="\n".join(messages) + "\n",
                              encoding="utf-8", capture_output=True, check=True, timeout=30,
                              env={**os.environ, "ATLAS_URL": app["base"], "ATLAS_TOKEN_FILE": str(token)})
    hello, listing = map(json.loads, response.stdout.splitlines())
    assert hello["result"]["serverInfo"]["name"] == "atlas-hoard"
    assert not listing["result"]["isError"]
    body = json.loads(listing["result"]["content"][0]["text"])
    assert body["results"][0]["uri"] == records["result"]["uri"]
