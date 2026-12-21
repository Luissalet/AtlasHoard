"""«Enlaces de la familia» in Atlas's standard-library server: the script is public, resolve/describe/open sit behind
the session and the same-origin check, a malformed URI is refused before anyone is asked, and the page watches #main.
The hub and the memory are never reached: the shared package's calls are replaced by invented answers."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

import pytest

from atlas_hoard import family_links
from atlas_hoard.hoard_link import fam_open, family
from atlas_hoard.hoard_link.uri_links_element import URI_LINKS_JS
from atlas_hoard.server import make_server
from atlas_hoard.store import Workspace

ROOT = Path(__file__).resolve().parents[1]
URI = "hoard://kafka/document/41"


def http(base, path, headers=None, data=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(base + path, headers=headers or {}, data=data, method="POST" if data is not None else "GET")
    try:
        response = opener.open(request, timeout=5)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, response.read(), response.headers


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setitem(family._state, "enabled", False)
    monkeypatch.setitem(family._state, "app", "atlas")
    calls = []
    monkeypatch.setattr(fam_open, "open_target", lambda uri, locator=None, **kw: calls.append(("resolve", uri, locator, kw.get("full")))
                        or {"ok": True, "url": "http://127.0.0.1:5200/#/documentos/41", "app": "kafka", "exact": True})
    monkeypatch.setattr(fam_open, "describe", lambda uri, **kw: calls.append(("describe", uri))
                        or {"ok": True, "uri": uri, "app": "kafka", "title": "Contrato ficticio", "known": True})
    monkeypatch.setattr(fam_open, "open_in_app", lambda uri, locator=None, **kw: calls.append(("open", uri, locator, kw.get("start")))
                        or {"ok": False, "status": 409, "code": "not_running", "action": "start"})
    store = Workspace(tmp_path / "private", tmp_path / "disk")
    server = make_server(store, "operator-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    cookie = http(base, "/")[2]["Set-Cookie"].split(";")[0]
    yield {"base": base, "calls": calls, "ui": {"Cookie": cookie}}
    server.shutdown()
    server.server_close()
    thread.join(3)
    store.close()


def test_the_script_is_public_and_the_routes_need_the_session(app):
    base = app["base"]
    status, body, headers = http(base, family_links.SCRIPT_PATH)
    assert status == 200 and "javascript" in headers["Content-Type"] and body.decode("utf-8") == URI_LINKS_JS
    style_status, style, style_headers = http(base, family_links.STYLE_PATH)
    assert style_status == 200 and style_headers["Content-Type"].startswith("text/css")
    assert b".hoard-uri-ask" in style
    assert "unsafe-inline" not in style_headers["Content-Security-Policy"]
    assert http(base, family_links.OPEN_PATH + "?uri=" + quote(URI, safe=""))[0] == 401
    assert http(base, family_links.DESCRIBE_PATH + "?uri=" + quote(URI, safe=""))[0] == 401
    assert http(base, family_links.OPEN_PATH, {"Content-Type": "application/json"}, json.dumps({"uri": URI}).encode())[0] == 401
    foreign = {**app["ui"], "Origin": "http://evil.example"}
    assert http(base, family_links.OPEN_PATH + "?uri=" + quote(URI, safe=""), foreign)[0] == 403
    assert http(base, family_links.OPEN_PATH, {**foreign, "Content-Type": "application/json"}, json.dumps({"uri": URI}).encode())[0] == 403
    assert app["calls"] == []


def test_resolve_describe_and_open(app):
    base, ui = app["base"], app["ui"]
    status, body, headers = http(base, family_links.OPEN_PATH + "?uri=" + quote(URI, safe="") + "&locator=page%3A3", ui)
    assert status == 200 and json.loads(body)["exact"] is True and headers["Cache-Control"] == "no-store"
    status, body, _ = http(base, family_links.DESCRIBE_PATH + "?uri=" + quote(URI, safe=""), ui)
    assert status == 200 and json.loads(body)["title"] == "Contrato ficticio"
    status, body, _ = http(base, family_links.OPEN_PATH, {**ui, "Content-Type": "application/json"},
                           json.dumps({"uri": URI, "start": "yes"}).encode())
    assert status == 409 and json.loads(body)["code"] == "not_running"
    assert app["calls"] == [("resolve", URI, "page:3", True), ("describe", URI), ("open", URI, None, False)]


def test_a_malformed_uri_or_body_is_refused_before_anyone_is_asked(app):
    base, ui = app["base"], app["ui"]
    for path in (family_links.OPEN_PATH + "?uri=not%20a%20uri", family_links.DESCRIBE_PATH + "?uri=http%3A%2F%2Fx",
                 family_links.OPEN_PATH):
        status, body, _ = http(base, path, ui)
        assert status == 400 and json.loads(body) == {"ok": False, "reason": "bad_uri"}, path
    status, body, _ = http(base, family_links.OPEN_PATH, {**ui, "Content-Type": "application/json"}, b"[1, 2]")
    assert status == 400 and json.loads(body)["reason"] == "bad_request"
    assert app["calls"] == []


def test_the_page_links_main_once_and_leaves_the_identifiers_alone():
    js = (ROOT / "atlas_hoard" / "ui" / "app.js").read_text(encoding="utf-8")
    assert 'import("/api/family/uri-links.js")' in js and '.enhance(main)' in js
    assert js.count("familyLinks();") == 1 and js.index("familyLinks();") < js.rindex("refresh();")
    assert js.count('facts.dataset.hoardLinks = "off"') == 1  # the file card's identifiers and reference


@pytest.mark.parametrize("url", [
    "https://external.example/path",
    "http://localhost@external.example/",
    "http://localhost:invalid/",
    r"http://external.example\@localhost/",
])
def test_family_open_does_not_send_nonlocal_addresses_to_the_browser(app, monkeypatch, url):
    answer = {"ok": True, "url": url}
    monkeypatch.setattr(fam_open, "open_target", lambda *args, **kw: answer)
    status, body, _ = http(app["base"], family_links.OPEN_PATH + "?uri=" + quote(URI, safe=""), app["ui"])
    assert status == 200
    assert json.loads(body) == {"ok": False, "reason": "unavailable", "status": 422}
