from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import threading
import urllib.error
import urllib.request
import pytest

from atlas_hoard.contracts import catalogue
from atlas_hoard.store import Workspace
from atlas_hoard.server import make_server
from atlas_hoard.hoard_link import family
from atlas_hoard.hoard_link import where
from atlas_hoard.hoard_link.copilot_stdlib import CopilotRelay


def http(base, path, body=None, headers=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers or {})
    try:
        response = opener.open(request, timeout=3)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read()
        return response.status, raw, response.headers


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setitem(family._state, "enabled", False)
    store = Workspace(tmp_path / "private", tmp_path / "disk")
    server = make_server(store, "operator-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", store
    server.shutdown()
    server.server_close()
    thread.join(3)
    store.close()


def test_health_is_public_catalogue_and_calls_are_authenticated(app):
    base, store = app
    health = json.loads(http(base, "/api/health")[1])
    assert health["service"] == "atlas-hoard" and health["version"] == "0.1.0"
    assert http(base, "/api/agent/tools")[0] == 401
    assert http(base, "/api/agent/call", {"name": "atlas_projects"})[0] == 401
    code, body, _ = http(base, "/api/agent/tools", headers={"Authorization": "Bearer operator-token"})
    tools = json.loads(body)["tools"]
    assert code == 200
    assert tools == catalogue()
    linked = next(tool for tool in tools if tool["name"] == "atlas_file_link_source")
    assert linked["inputSchema"]["required"] == ["project_id", "source_path"]


def test_link_health_does_not_dispatch_to_workspace(app, monkeypatch):
    from atlas_hoard import __version__

    base, store = app

    def forbidden(*args, **kwargs):
        pytest.fail("Health must not access the workspace")

    monkeypatch.setattr(store, "dispatch", forbidden)
    headers = {"Authorization": "Bearer operator-token"}
    code, raw, _ = http(base, "/api/agent/tools", headers=headers)
    assert code == 200
    probe = next(row for row in json.loads(raw)["tools"] if row["name"] == "atlas_link_health")
    assert probe["annotations"]["readOnlyHint"] is True
    assert not probe["inputSchema"].get("required")
    code, raw, _ = http(base, "/api/agent/call", {
        "name": probe["name"], "arguments": {}, "caller": "hub-link-check",
    }, headers)
    assert code == 200
    assert json.loads(raw)["result"] == {"ok": True, "app": "atlas", "version": __version__}


def test_completed_ui_registration_uses_new_receipt_and_reads_changed_original(app, monkeypatch):
    import hashlib
    from pathlib import Path
    import shutil
    import subprocess
    from atlas_hoard import store as storage

    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the shipping registration helper")
    base, store = app
    project = store.dispatch("atlas_project_create", {"name": "Two explicit registrations", "owner": "writer"})["project"]
    path = Path(project["path"]) / "shared/original.txt"
    path.write_text("first fixture revision", encoding="utf-8")
    reads = []
    digest = storage.digest
    def counted(candidate):
        if candidate == path:
            reads.append(str(candidate))
        return digest(candidate)
    monkeypatch.setattr(storage, "digest", counted)
    script = r'''
const fs=require('node:fs'),assert=require('node:assert/strict');
const [base,projectId,path,helper]=process.argv.slice(1),CC=require(helper);
const draft=CC.fileDraft(),ids=[];let sequence=0;
CC.editFileDraft(draft,'relative_path','shared/original.txt');CC.editFileDraft(draft,'title','Same descriptive title');
const send=async(values,requestId)=>{
  ids.push(requestId);
  const response=await fetch(base+'/api/agent/call',{method:'POST',headers:{Authorization:'Bearer operator-token','Content-Type':'application/json'},body:JSON.stringify({name:'atlas_file_register',caller:'hub',arguments:{project_id:projectId,...values,request_id:requestId}})});
  const body=await response.json();assert.equal(response.status,200);return body.result;
};
(async()=>{
  assert.equal(await CC.saveFileDraft(draft,send,()=>`explicit-${++sequence}`),true);
  const first=draft.receipt;
  fs.writeFileSync(path,'second fixture revision','utf8');
  assert.equal(await CC.saveFileDraft(draft,send,()=>`explicit-${++sequence}`),true);
  assert.notEqual(ids[0],ids[1]);assert.equal(first.id,draft.receipt.id);
  assert.notEqual(first.revision,draft.receipt.revision);assert.equal(draft.requestId,null);
  assert.equal(draft.values.title,'Same descriptive title');
})().catch(error=>{console.error(error);process.exitCode=1;});
'''
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([node, "-e", script, base, project["id"], str(path), str(root / "atlas_hoard/ui/copilot-context.js")], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(reads) == 2
    assert store.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] == 2
    assert store.db.execute("SELECT revision FROM files").fetchone()[0] == "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def test_external_file_link_and_resolve_are_available_through_agent_mcp_endpoint(app, tmp_path):
    base, store = app
    project = store.dispatch("atlas_project_create", {"name": "External refs", "owner": "writer"})["project"]
    source = tmp_path / "outside-reference.pdf"
    source.write_bytes(b"fixture pdf")
    headers = {"Authorization": "Bearer operator-token"}
    create = {"name": "atlas_file_link_source", "caller": "hub", "arguments": {
        "project_id": project["id"], "source_path": str(source)}}
    code, raw, _ = http(base, "/api/agent/call", create, headers)
    assert code == 200, raw
    result = json.loads(raw)["result"]
    assert result["input_readonly"] is True and result["file"]["external"] is True
    file_id = result["file"]["id"]
    code, raw, _ = http(base, "/api/agent/call", {"name": "atlas_file_resolve", "caller": "writer",
        "arguments": {"file_id": file_id}}, headers)
    assert code == 200 and json.loads(raw)["result"]["file"]["path"] == str(source.resolve())
    assert source.read_bytes() == b"fixture pdf"


def test_browser_session_uses_same_origin_and_cannot_choose_another_caller(app):
    base, store = app
    code, html, headers = http(base, "/")
    cookie = headers["Set-Cookie"].split(";", 1)[0]
    assert code == 200 and b"<title>Atlas</title>" in html
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    body = {"name": "atlas_project_create", "caller": "outsider", "arguments": {"name": "Synthetic", "owner": "writer"}}
    assert http(base, "/api/agent/call", body, {"Cookie": cookie})[0] == 200
    assert http(base, "/api/agent/call", body, {"Cookie": cookie, "Origin": "https://untrusted.example"})[0] == 403
    assert http(base, "/api/status", headers={"Cookie": cookie})[0] == 200


def test_shared_contract_carries_attested_caller_and_enforces_membership(app):
    base, store = app
    project = store.dispatch("atlas_project_create", {"name": "Private", "owner": "writer"})["project"]
    headers = {"Authorization": "Bearer operator-token"}
    code, raw, _ = http(base, "/api/agent/call", {"name": "atlas_project", "arguments": {"project_id": project["id"]}, "caller": "lumiere"}, headers)
    assert code == 403 and "not a member" in json.loads(raw)["error"]
    # An old Hub must fail closed rather than silently elevating a sibling to
    # the Atlas operator when it omits the authenticated caller's identity.
    assert http(base, "/api/agent/call", {"name": "atlas_projects"}, headers)[0] == 400


def test_copilot_context_script_is_served_and_wired_into_the_page(app):
    base, _ = app
    code, raw, headers = http(base, "/copilot-context.js")
    assert code == 200 and b"atlasCopilotContext" in raw
    assert headers["Content-Type"].startswith("text/javascript")
    page = http(base, "/")[1].decode()
    assert page.index("/copilot-context.js") < page.index("/app.js")
    code, raw, _ = http(base, "/derived-results.js")
    assert code == 200 and b"atlasDerivedResults" in raw
    assert page.index("/derived-results.js") < page.index("/app.js")
    code, raw, headers = http(base, "/external-references.js")
    assert code == 200 and b"atlasExternalReferences" in raw
    assert headers["Content-Type"].startswith("text/javascript")
    assert page.index("/external-references.js") < page.index("/app.js")

def test_shared_assistant_launcher_is_injected_and_its_routes_are_guarded(app):
    base, store = app
    code, raw, headers = http(base, "/")
    assert code == 200 and b"/api/copilot/launcher.js" in raw
    code, raw, _ = http(base, "/api/copilot/launcher.js")
    assert code == 200 and b"faustus-chat" in raw
    assert http(base, "/api/copilot/info")[0] == 401
    assert http(base, "/api/copilot/proxy", {"path": "/api/chat/x"})[0] == 401


def test_copilot_info_reads_cached_metadata_without_discovery(app, monkeypatch):
    base, _ = app
    discovery = []

    def no_candidates(*args, **kwargs):
        discovery.append(True)
        return []

    monkeypatch.setattr(where, "faustus_urls", no_candidates)
    auth = {"Authorization": "Bearer operator-token"}
    code, raw, _ = http(base, "/api/copilot/info", headers=auth)
    assert discovery == []
    assert code == 200 and json.loads(raw)["settings_url"] is None
    assert json.loads(raw)["destination"] == "unknown"
    assert json.loads(raw)["tool_server_id"] == "atlas"

    code, raw, _ = http(base, "/api/copilot/info?recheck=1", headers=auth)
    assert discovery == [True]
    assert code == 503 and json.loads(raw)["code"] == "copilot_unavailable"
    code, launcher, _ = http(base, "/api/copilot/launcher.js")
    assert code == 200 and b"/api/copilot/info?recheck=1" in launcher


@pytest.mark.parametrize("completion_order", [(1, 0), (0, 1)])
def test_overlapping_copilot_checks_publish_the_newest_success(tmp_path, monkeypatch, completion_order):
    urls = ("http://127.0.0.1:6974", "http://127.0.0.1:6975")
    candidates = iter((urls[:1], urls[1:]))
    relay = CopilotRelay("atlas", tmp_path, token="", env={}, candidates=lambda: next(candidates))
    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]

    def probe(request, timeout):
        index = urls.index(f"http://{request.host}")
        entered[index].set()
        assert release[index].wait(30)
        response = BytesIO(b'{"contract_version":1}')
        response.status = 200
        return response

    monkeypatch.setattr(relay._opener, "open", probe)
    with ThreadPoolExecutor(max_workers=2) as pool:
        try:
            checks = []
            for started in entered:
                checks.append(pool.submit(relay.info, recheck=True))
                assert started.wait(30)
            assert relay.info()["settings_url"] is None

            for index in completion_order:
                release[index].set()
                checks[index].result(timeout=30)
                expected = urls[1] if release[1].is_set() else urls[0]
                assert relay.info()["settings_url"] == expected + "/studio/settings"
        finally:
            for event in release:
                event.set()


@pytest.mark.parametrize(("headers", "expected"), [
    ({}, 401),
    ({"Authorization": "Bearer operator-token", "Origin": "https://untrusted.example"}, 403),
])
def test_rejected_post_delivers_json_while_closing_the_upload(app, headers, expected):
    base, _ = app
    body = {"path": "/api/chat/x", "padding": "x" * (255 * 1024)}
    status, raw, _ = http(base, "/api/copilot/proxy", body, headers)
    assert status == expected
    assert json.loads(raw) == {"ok": False, "error": "request refused"}


def test_anchor_rest_calls_and_ui_script(app):
    base, store = app
    auth = {"Authorization": "Bearer operator-token"}
    p = store.dispatch("atlas_project_create", {"name": "Anclas", "owner": "writer"})["project"]
    from pathlib import Path
    target = Path(p["path"]) / "shared" / "n.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("uno\ndos\ntres\n", encoding="utf-8")
    f = store.dispatch("atlas_file_register", {"project_id": p["id"], "relative_path": "shared/n.txt"}, "ui")["file"]
    def call(name, arguments):
        code, raw, _ = http(base, "/api/agent/call", {"name": name, "arguments": arguments, "caller": "hub"}, auth)
        return code, json.loads(raw)
    code, body = call("atlas_anchor_create", {"file_id": f["id"], "kind": "text", "selector": {"quote": "dos"}, "label": "Dos"})
    assert code == 200 and body["result"]["anchor"]["selector"]["line_start"] == 2
    anchor_id = body["result"]["anchor"]["id"]
    target.write_text("cero\nuno\ndos\ntres\n", encoding="utf-8")
    code, body = call("atlas_anchor_resolve", {"anchor_id": anchor_id})
    assert code == 200 and body["result"]["status"] == "moved" and body["result"]["open"]["line_start"] == 3
    code, body = call("atlas_anchor_get", {"anchor_id": "nope"})
    assert code == 404
    code, raw, headers = http(base, "/anchors.js")
    assert code == 200 and b"atlasAnchors" in raw and "javascript" in headers["Content-Type"]
