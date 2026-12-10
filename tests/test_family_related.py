"""«Related across the family» on the project view: routes behind the session guard, the question built on the
server (title or name only), the imposed sphere, a memory that fails or hangs, the open relay, the served element
and the view mounting it. The memory is faked; every project here is invented."""
import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from atlas_hoard import family_related
from atlas_hoard.hoard_link import fam_related, family
from atlas_hoard.hoard_link.related_element import RELATED_JS
from atlas_hoard.server import make_server
from atlas_hoard.store import Workspace

ROOT = Path(__file__).resolve().parents[1]


def http(base, path, headers=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(base + path, headers=headers or {})
    try:
        response = opener.open(request, timeout=5)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, response.read(), response.headers


def hit(uri, title, sphere="work", **extra):
    return {"uri": uri, "title": title, "kind": "note", "snippet": f"{title} sobre el invernadero", "scope": {"sphere": sphere},
            **extra}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setitem(family._state, "enabled", False)
    monkeypatch.setitem(family._state, "app", "atlas")
    fam_related.forget()
    calls = []
    answers = {"recall": lambda query, **kw: {"ok": True, "result": {"hits": []}}}

    def recall(query, **kw):
        calls.append({"query": query, **kw})
        return answers["recall"](query, **kw)

    monkeypatch.setattr(fam_related._know, "recall", recall)
    monkeypatch.setattr(fam_related, "_apps", lambda timeout: {"links": {"name": "Links's Hoard", "url": "http://127.0.0.1:9"}})
    store = Workspace(tmp_path / "private", tmp_path / "disk")
    project = store.dispatch("atlas_project_create", {"name": "Invernadero Zebraquark", "owner": "writer", "members": ["writer"],
                             "sphere": "work", "goal": "Planificar el riego del invernadero comunitario ficticio"}, "ui")["project"]
    server = make_server(store, "operator-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    cookie = http(base, "/")[2]["Set-Cookie"].split(";")[0]
    yield {"base": base, "store": store, "project": project, "calls": calls, "answers": answers, "ui": {"Cookie": cookie}}
    server.shutdown()
    server.server_close()
    thread.join(3)
    store.close()
    fam_related.forget()


def related_path(project_id, **extra):
    from urllib.parse import urlencode
    return family_related.RELATED_PATH + "?" + urlencode({"uri": family_related.project_uri(project_id), **extra})


def test_related_query_is_name_and_the_project_sphere():
    q = family_related.related_query({"id": "p1", "name": "Caso A", "goal": "Objetivo B", "sphere": "freelance",
                                      "members": '["writer"]', "folder": "x"})
    assert q == {"uri": "hoard://atlas/project/p1", "title": "Caso A", "scope": {"sphere": "freelance"}}
    assert family_related.related_query({"id": "p 2", "name": "C", "goal": "", "sphere": ""})["title"] == "C"
    assert family_related.project_id_of(family_related.project_uri("p 2")) == "p 2"
    assert family_related.project_id_of("hoard://atlas/project/abc") == "abc"
    assert family_related.project_id_of("hoard://atlas/file/abc") is None


def test_routes_need_the_session_and_the_script_is_public(app):
    base, project = app["base"], app["project"]
    assert http(base, related_path(project["id"]))[0] == 401
    assert http(base, family_related.OPEN_PATH + "?uri=hoard%3A%2F%2Flinks%2Flink%2F1")[0] == 401
    status, body, headers = http(base, family_related.SCRIPT_PATH)
    assert status == 200 and "javascript" in headers["Content-Type"]
    assert body.decode("utf-8") == RELATED_JS
    assert http(base, related_path(project["id"]), {"Cookie": app["ui"]["Cookie"], "Origin": "http://evil.example"})[0] == 403
    assert app["calls"] == []


def test_the_question_is_built_on_the_server_in_the_project_sphere(app):
    project = app["project"]
    app["answers"]["recall"] = lambda query, **kw: {"ok": True, "result": {"hits": [
        hit(family_related.project_uri(project["id"]), "El propio caso"),
        hit("hoard://atlas/file/9", "Un archivo de Atlas"),
        hit("hoard://links/link/7", "Guía de riego"),
        hit("hoard://talos/minutes/3", "Acta del huerto", locator="t=30"),
        hit("hoard://kafka/document/5", "De otra esfera", sphere="personal"),
    ]}}
    path = related_path(project["id"], title="Texto que manda la página", text="nota secreta 600111222", scope="personal")
    status, body, _ = http(app["base"], path, app["ui"])
    data = json.loads(body)
    assert status == 200 and data["ok"] is True, data
    assert len(app["calls"]) == 1
    call = app["calls"][0]
    assert call["scope"] == {"sphere": "work"}
    assert call["query"] == "Invernadero Zebraquark"
    assert "secreta" not in call["query"] and "600111222" not in call["query"] and "página" not in call["query"]
    assert [item["uri"] for item in data["items"]] == ["hoard://links/link/7", "hoard://talos/minutes/3"]
    assert [(row["app"], row["name"], row["icon"]) for row in data["apps"]] == [("links", "Links's Hoard", ""), ("talos", "Talos", "")]


def test_unknown_or_foreign_uri_is_declined_and_asks_nothing(app):
    for path in (family_related.RELATED_PATH + "?title=Invernadero", related_path("nope"),
                 family_related.RELATED_PATH + "?uri=hoard%3A%2F%2Fpeople%2Fperson%2F1"):
        status, body, _ = http(app["base"], path, app["ui"])
        data = json.loads(body)
        assert status == 200 and (data["ok"], data["reason"], data["detail"]) == (False, "declined", "unknown_project")
    status, body, _ = http(app["base"], family_related.RELATED_PATH + "?uri=hoard%3A%2F%2Fatlas%2Ffile%2Fnope", app["ui"])
    assert status == 200 and json.loads(body)["detail"] == "unknown_file"
    assert app["calls"] == []


def test_a_memory_that_fails_or_hangs_answers_within_the_timeout(app, monkeypatch):
    app["answers"]["recall"] = lambda query, **kw: {"ok": False, "kind": "app_down", "error": "down"}
    status, body, _ = http(app["base"], related_path(app["project"]["id"]), app["ui"])
    assert status == 200 and json.loads(body)["reason"] == "memory_unavailable"
    fam_related.forget()

    monkeypatch.setattr(family_related, "TIMEOUT_S", 0.4)
    finish = threading.Event()
    entered = threading.Event()

    def slow(query, **kw):
        entered.set()
        finish.wait(10)
        return {"ok": True, "result": {"hits": []}}

    app["answers"]["recall"] = slow
    try:
        status, body, _ = http(app["base"], related_path(app["project"]["id"]), app["ui"])
        assert entered.is_set()
        assert status == 200 and json.loads(body)["reason"] == "timeout"
        assert http(app["base"], "/api/health")[0] == 200
    finally:
        finish.set()


def test_open_relays_the_hub(app, monkeypatch):
    seen = []

    def fake_fetch(url, timeout=None, headers=None):
        seen.append(url)
        return 200, {"url": "http://127.0.0.1:9/#/link/7", "app": "links", "state": "running", "exact": True}

    monkeypatch.setattr(fam_related, "_fetch", fake_fetch)
    status, body, _ = http(app["base"], family_related.OPEN_PATH + "?uri=hoard%3A%2F%2Flinks%2Flink%2F7&locator=p%3D2", app["ui"])
    data = json.loads(body)
    assert status == 200 and data["ok"] and data["url"] == "http://127.0.0.1:9/#/link/7" and data["exact"] is True
    assert seen and "/api/open?" in seen[0] and "locator=p%3D2" in seen[0]


def test_the_project_view_mounts_the_element_once_with_the_title():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to run the shipping JS")
    script = r'''
const vm = require('node:vm'), fs = require('node:fs'), assert = require('node:assert/strict');
class Element {
  constructor(tag='div'){this.tag=tag;this.children=[];this.attributes={};this.dataset={};this.namespaceURI='svg';this.style={};}
  append(...v){this.children.push(...v);} replaceChildren(...v){this.children=v;} setAttribute(k,v){this.attributes[k]=String(v);}
  getAttribute(k){return this.attributes[k]??null;} removeAttribute(k){delete this.attributes[k];} addEventListener(){} focus(){} scrollIntoView(){}
}
const elements=new Map(), head=new Element('head');
const document={head,querySelector:s=>{if(s.startsWith('script['))return head.children.find(c=>c.tag==='script')||null;if(!elements.has(s))elements.set(s,new Element());return elements.get(s);},
  createElement:t=>new Element(t),createElementNS:(ns,t)=>new Element(t)};
const project={id:'p1',name:'Invernadero',goal:'Riego',sphere:'work',members:['writer'],owner:'writer',state:'active',path:'/d/p1',shared_path:'/d/p1/shared',hoard_paths:{writer:'/d/p1/hoards/writer'}};
const context=vm.createContext({document,crypto:{randomUUID:()=>'x'},fetch:(path)=>Promise.resolve({ok:true,json:async()=>(path==='/api/status'?{ok:true,root:'/d',projects:[project]}:{ok:true,result:{project,files:[]}})})});
for (const f of ['copilot-context.js','external-references.js','app.js']) vm.runInContext(fs.readFileSync('atlas_hoard/ui/'+f,'utf8'),context);
const all=(e)=>[e,...(e.children||[]).filter(c=>c&&typeof c==='object').flatMap(all)];
(async()=>{
  await new Promise(r=>setTimeout(r,50));
  const main=elements.get('#main');
  const found=all(main).filter(e=>e.tag==='hoard-related');
  assert.equal(found.length,1);
  assert.deepEqual(found[0].attributes,{lang:'es',limit:'6',uri:'hoard://atlas/project/p1','item-title':'Invernadero','private-label':'Elemento privado: no se consulta la memoria.'});
  assert.equal(head.children.filter(e=>e.tag==='script'&&e.src==='/api/family/related.js').length,1);
  vm.runInContext("area='writer'; render({project:activeProject,files:[]})",context);
  const again=all(main).filter(e=>e.tag==='hoard-related');
  assert.equal(again.length,1); assert.equal(again[0],found[0]);
  assert.equal(head.children.filter(e=>e.tag==='script').length,1);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([node, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr + result.stdout


def test_archived_projects_and_files_decline_without_asking(app):
    from urllib.parse import urlencode

    store, project = app["store"], app["project"]
    (Path(project["shared_path"]) / "invented.txt").write_text("Example", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {"project_id": project["id"],
                          "relative_path": "shared/invented.txt", "app": "writer"}, "ui")["file"]
    store.dispatch("atlas_project_update", {"project_id": project["id"], "state": "archived"}, "ui")
    for uri in (family_related.project_uri(project["id"]), family_related.file_uri(file["id"])):
        status, body, _ = http(app["base"], family_related.RELATED_PATH + "?" + urlencode({"uri": uri}), app["ui"])
        assert status == 200 and json.loads(body)["detail"] == "private"
    assert app["calls"] == []


def test_related_removes_external_app_urls(app, monkeypatch):
    monkeypatch.setattr(fam_related, "related", lambda **kw: {
        "ok": True, "apps": [{"url": "https://external.example/"}], "items": []})
    _, body, _ = http(app["base"], related_path(app["project"]["id"]), app["ui"])
    assert json.loads(body)["apps"][0]["url"] == ""
