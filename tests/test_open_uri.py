"""Open by URI (x-family.open): the Hub's own resolver turns each URI the family memory holds for Atlas (a project, a
file, an anchor) into /?project=, /?file= or /?anchor=; the page asks GET /api/locate (behind the session guard)
which project holds it and opens the file's card or the anchor. A file's card carries «Relacionado en la familia»,
asked with the file's title or name in the project's sphere. Every project here is invented."""
import json
import os
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

import pytest

from atlas_hoard import family_related, open_uri
from atlas_hoard.hoard_link import fam_related, family
from atlas_hoard.server import make_server
from atlas_hoard.store import StoreError, Workspace

ROOT = Path(__file__).resolve().parents[1]
HUB = Path(os.environ.get("HOARD_HUB_DIR") or ROOT.parent / "Hoard Hub")

CASES = [
    ("hoard://atlas/project/p_1", None, "/?project=p_1"),
    ("hoard://atlas/file/f_9", None, "/?file=f_9"),
    ("hoard://atlas/file/f%209", "chars:0-10", "/?file=f%209"),
    ("hoard://atlas/anchor/a_3", None, "/?anchor=a_3"),
    ("hoard://atlas/result/r_1", None, "/?result=r_1"),
    ("hoard://atlas/run/n_1", None, "/?run=n_1"),
]
NOT_LINKED = ["hoard://atlas/unknown/u_1"]

RESOLVER = r'''
import json, sys
sys.path.insert(0, sys.argv[1])
from hoard_link.hub.open_uri import declared_patterns, resolve
data = json.loads(sys.stdin.read())
family = data["manifest"].get("x-family") or {}
patterns, errors = declared_patterns(family)
apps = [{"id": data["manifest"]["id"], "name": data["manifest"]["name"], "url": "http://app.test", "state": "running",
         "launchable": True, "family": family}]
print(json.dumps({"patterns": len(patterns), "errors": errors,
                  "results": [resolve(c[0], c[1], apps) for c in data["cases"]]}))
'''


def _manifest():
    return json.loads((ROOT / "faustus-plugin.json").read_text(encoding="utf-8"))


def _hub_resolve(tmp_path, cases):
    python = next((HUB / rel for rel in (".venv/Scripts/python.exe", ".venv/bin/python", "venv/Scripts/python.exe",
                                         "venv/bin/python") if (HUB / rel).is_file()), None)
    if python is None or not (HUB / "hoard_link" / "hub" / "open_uri.py").is_file():
        pytest.skip("the Hub repository (with its venv) is not next to this one; set HOARD_HUB_DIR")
    script = tmp_path / "resolve_with_hub.py"
    script.write_text(RESOLVER, encoding="utf-8")
    out = subprocess.run([str(python), str(script), str(HUB)], input=json.dumps({"manifest": _manifest(), "cases": cases}),
                         capture_output=True, text=True, timeout=120, cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_open_patterns_are_valid_for_the_hub(tmp_path):
    declared = _manifest()["x-family"]["open"]
    answer = _hub_resolve(tmp_path, [])
    assert answer["errors"] == [] and answer["patterns"] == len(declared) == 5


def test_each_uri_opens_the_exact_page(tmp_path):
    answer = _hub_resolve(tmp_path, [[u, loc] for u, loc, _ in CASES] + [[u, None] for u in NOT_LINKED])
    results = answer["results"]
    for (uri, locator, path), res in zip(CASES, results):
        assert res["ok"] and res["exact"], (uri, res)
        assert res["url"] == "http://app.test" + path, (uri, locator, res["url"])
    for uri, res in zip(NOT_LINKED, results[len(CASES):]):
        assert res["exact"] is False and res["url"] == "http://app.test/", uri


def http(base, path, headers=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(base + path, headers=headers or {})
    try:
        response = opener.open(request, timeout=5)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.loads(response.read() or b"null")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setitem(family._state, "enabled", False)
    monkeypatch.setitem(family._state, "app", "atlas")
    fam_related.forget()
    calls = []

    def recall(query, **kw):
        calls.append({"query": query, **kw})
        return {"ok": True, "result": {"hits": []}}

    monkeypatch.setattr(fam_related._know, "recall", recall)
    monkeypatch.setattr(fam_related, "_apps", lambda timeout: {})
    store = Workspace(tmp_path / "private", tmp_path / "disk")
    project = store.dispatch("atlas_project_create", {"name": "Invernadero Zebraquark", "owner": "writer",
                             "members": ["writer"], "sphere": "freelance", "goal": "Riego ficticio"}, "ui")["project"]
    other = store.dispatch("atlas_project_create", {"name": "Taller Ajeno", "owner": "lumiere", "members": ["lumiere"],
                           "sphere": "personal"}, "ui")["project"]
    shared = Path(project["shared_path"])
    shared.mkdir(parents=True, exist_ok=True)
    (shared / "plan-riego.md").write_text("Linea uno\nCONTENIDOSECRETO del plan\n", encoding="utf-8")
    file = store.dispatch("atlas_file_register", {"project_id": project["id"], "relative_path": "shared/plan-riego.md",
                          "app": "writer", "title": "Plan de riego"}, "ui")["file"]
    anchor = store.dispatch("atlas_anchor_create", {"file_id": file["id"], "kind": "text", "selector": {"quote": "Linea uno"},
                            "label": "Primera linea"}, "ui")["anchor"]
    server = make_server(store, "operator-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base + "/", timeout=5) as response:
        cookie = response.headers["Set-Cookie"].split(";")[0]
    yield {"base": base, "store": store, "project": project, "other": other, "file": file, "anchor": anchor,
           "calls": calls, "ui": {"Cookie": cookie}}
    server.shutdown()
    server.server_close()
    thread.join(3)
    store.close()
    fam_related.forget()


def locate(app, kind, item_id, headers=None):
    return http(app["base"], open_uri.LOCATE_PATH + "?" + urlencode({"kind": kind, "id": item_id}),
                app["ui"] if headers is None else headers)

def test_locate_needs_the_session(app):
    assert locate(app, "file", app["file"]["id"], headers={})[0] == 401


def test_a_project_a_file_and_an_anchor_are_located(app):
    project, file, anchor = app["project"], app["file"], app["anchor"]
    assert locate(app, "project", project["id"]) == (200, {"ok": True, "kind": "project", "project_id": project["id"]})
    assert locate(app, "file", file["id"]) == (200, {"ok": True, "kind": "file", "project_id": project["id"],
                                                     "file_id": file["id"]})
    status, body = locate(app, "anchor", anchor["id"])
    assert status == 200 and body == {"ok": True, "kind": "anchor", "project_id": project["id"], "file_id": file["id"],
                                      "anchor_id": anchor["id"]}


def test_unknown_items_and_kinds_are_refused(app):
    for kind in ("project", "file", "anchor", "result"):
        status, body = locate(app, kind, "nope")
        assert status == 404 and body["ok"] is False
    assert locate(app, "unknown", "x")[0] == 400
    assert http(app["base"], open_uri.LOCATE_PATH + "?kind=file", app["ui"])[0] == 400


def test_locating_reads_nothing_from_disk_and_changes_nothing(app):
    store, file = app["store"], app["file"]
    before = dict(store.db.execute("SELECT * FROM files WHERE id=?", (file["id"],)).fetchone())
    (Path(app["project"]["shared_path"]) / "plan-riego.md").write_text("changed on disk\n", encoding="utf-8")
    locate(app, "file", file["id"])
    locate(app, "anchor", app["anchor"]["id"])
    assert dict(store.db.execute("SELECT * FROM files WHERE id=?", (file["id"],)).fetchone()) == before


def test_membership_applies_to_other_applications(app):
    with pytest.raises(StoreError) as exc:
        app["store"].locate("file", app["file"]["id"], "lumiere")
    assert exc.value.status == 403
    assert app["store"].locate("project", app["other"]["id"], "lumiere") == {"project_id": app["other"]["id"]}


def test_file_question_is_title_only_in_its_project_sphere(app):
    file = app["file"]
    path = family_related.RELATED_PATH + "?" + urlencode({"uri": family_related.file_uri(file["id"]),
                                                          "title": "Lo que manda la pagina", "text": "PAGINASECRETA",
                                                          "scope": "work"})
    status, body = http(app["base"], path, app["ui"])
    assert status == 200 and body["ok"] is True, body
    [call] = app["calls"]
    assert call["scope"] == {"sphere": "freelance"}
    assert call["query"].startswith("Plan de riego")
    lowered = call["query"].lower()
    assert "zebraquark" not in lowered
    for leaked in ("contenidosecreto", "paginasecreta", "manda", "linea"):
        assert leaked not in lowered
    assert len(call["query"]) <= fam_related.MAX_QUERY_CHARS


def test_file_query_shape():
    q = family_related.file_query({"id": "f 1", "title": "Portada", "name": "portada.png"},
                                  {"name": "Caso A", "sphere": ""})
    assert q == {"uri": "hoard://atlas/file/f%201", "title": "Portada",
                 "scope": {"sphere": "personal"}}
    same = family_related.file_query({"id": "f2", "title": "", "name": "x.pdf"}, {"name": "B", "sphere": "work"})
    assert same["title"] == "x.pdf" and "text" not in same
    assert family_related.file_id_of(family_related.file_uri("f 1")) == "f 1"
    assert family_related.file_id_of("hoard://atlas/project/f1") is None


def test_unknown_file_is_declined_and_asks_nothing(app):
    status, body = http(app["base"], family_related.RELATED_PATH + "?" + urlencode({"uri": "hoard://atlas/file/nope"}),
                        app["ui"])
    assert status == 200 and (body["reason"], body["detail"]) == ("declined", "unknown_file") and app["calls"] == []

def test_the_page_opens_the_address_and_keeps_one_element_per_place():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required to run the shipping JS")
    script = r"""
const vm = require('node:vm'), fs = require('node:fs'), assert = require('node:assert/strict');
class Element {
  constructor(tag='div'){this.tag=tag;this.children=[];this.attributes={};this.dataset={};this.namespaceURI='svg';this.style={};}
  append(...v){this.children.push(...v);} replaceChildren(...v){this.children=v;} setAttribute(k,v){this.attributes[k]=String(v);}
  getAttribute(k){return this.attributes[k]??null;} removeAttribute(k){delete this.attributes[k];} addEventListener(){} focus(){} scrollIntoView(){}
}
const elements=new Map(), head=new Element('head'), asked=[], replaced=[];
const document={head,querySelector:s=>{if(s.startsWith('script['))return head.children.find(c=>c.tag==='script')||null;if(!elements.has(s))elements.set(s,new Element());return elements.get(s);},
  createElement:t=>new Element(t),createElementNS:(ns,t)=>new Element(t)};
const p1={id:'p1',name:'Uno',goal:'',sphere:'work',members:['writer'],owner:'writer',state:'active',path:'/d/p1',shared_path:'/d/p1/shared',hoard_paths:{writer:'/d/p1/hoards/writer'}};
const p2={...p1,id:'p2',name:'Dos',path:'/d/p2',shared_path:'/d/p2/shared',hoard_paths:{writer:'/d/p2/hoards/writer'}};
const file={id:'f7',title:'Plan',relative_path:'shared/plan.md',path:'/d/p2/shared/plan.md',uri:'hoard://atlas/file/f7',app:'writer',revision:'sha256:x',size:3,exists:true};
const context=vm.createContext({document,URLSearchParams,setTimeout:()=>0,crypto:{randomUUID:()=>'x'},location:{search:'?file=f7',pathname:'/'},history:{replaceState:(s,t,u)=>replaced.push(u)},
  fetch:(path,options)=>{asked.push(path);const body=options&&options.body?JSON.parse(options.body):null;
    const reply=path==='/api/status'?{ok:true,root:'/d',projects:[p1,p2]}:path.startsWith('/api/locate?')?{ok:true,kind:'file',project_id:'p2',file_id:'f7'}:
      {ok:true,result:{project:body.arguments.project_id==='p2'?p2:p1,files:body.arguments.project_id==='p2'?[file]:[]}};
    return Promise.resolve({ok:true,json:async()=>reply});}});
for (const f of ['copilot-context.js','external-references.js','anchors.js','app.js']) vm.runInContext(fs.readFileSync('atlas_hoard/ui/'+f,'utf8'),context);
const all=(e)=>[e,...(e.children||[]).filter(c=>c&&typeof c==='object').flatMap(all)];
const uris=()=>all(elements.get('#main')).filter(e=>e.tag==='hoard-related');
(async()=>{
  await new Promise(r=>setTimeout(r,50));
  assert.ok(asked.includes('/api/locate?kind=file&id=f7&include_file=1'));
  assert.deepEqual(replaced,[]);
  assert.equal(vm.runInContext('selected',context),'p2');
  assert.deepEqual(uris().map(e=>e.attributes.uri).sort(),['hoard://atlas/file/f7']);
  assert.equal(vm.runInContext('fileDetails&&fileDetails.file.id',context),'f7');
  await vm.runInContext("choose('p1')",context);
  assert.deepEqual(replaced,['/']);
  const first=uris()[0];
  assert.deepEqual(uris().map(e=>e.attributes.uri),['hoard://atlas/project/p1']);
  assert.equal(uris()[0],first);
  await vm.runInContext("choose('p2')",context);
  assert.deepEqual(uris().map(e=>e.attributes.uri),['hoard://atlas/project/p2']);
  assert.equal(uris()[0],first);
  assert.equal(head.children.filter(e=>e.tag==='script').length,1);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([node, "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr + result.stdout