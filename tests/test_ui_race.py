"""Execute the shipping JS with out-of-order project responses (no browser)."""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_project_switch_discards_old_responses_and_removes_stale_registration_controls():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node required for the UI race regression")
    root = Path(__file__).resolve().parents[1]
    script = r'''
const vm = require('node:vm'), assert = require('node:assert/strict'), {boot} = require('./tests/fake_dom.cjs');
const pending=new Map();
const {context,q}=boot({fetch:(path,options)=>{
  if(path==='/api/status')return new Promise(()=>{});
  const body=JSON.parse(options.body);
  if(body.name!=='atlas_project')return new Promise(()=>{});
  return new Promise(resolve=>pending.set(body.arguments.project_id,resolve));
}});
function answer(id,name){pending.get(id)({ok:true,json:async()=>({ok:true,result:{
  project:{id,name,members:['writer'],owner:'writer',path:'/ssd/'+id,shared_path:'/ssd/'+id+'/shared',hoard_paths:{writer:'/ssd/'+id+'/hoards/writer'}},files:[]}})});}
function text(element){return [element.textContent||'',...element.children.map(text)].join(' ');}
(async()=>{
 const a=vm.runInContext("choose('a')",context);
 assert.match(text(q('#main')),/Cargando/);
 assert.doesNotMatch(text(q('#main')),/Registrar archivo/);
 const b=vm.runInContext("choose('b')",context);
 answer('b','Beta'); await b;
 assert.match(text(q('#main')),/Beta/);
 answer('a','Alpha'); await a;
 assert.equal(vm.runInContext('selected',context),'b');
 assert.match(text(q('#main')),/Beta/);
 assert.doesNotMatch(text(q('#main')),/Alpha/);
 assert.equal(q('#main').attributes['aria-busy'],undefined);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([node, "-e", script], cwd=root, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
