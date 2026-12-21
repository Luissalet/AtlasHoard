"use strict";
const {word, say, make, icon, kindOf, kindName, size, when, plain} = globalThis.atlasLook;
const $ = (s) => document.querySelector(s);
let projects = [], selected = null, area = "shared", activeProject = null, activeView = null, loadGeneration = 0;
let projectTab = "files";
let fileDetails = null, openDocument = null, inspectorPane = "project";
let projectFilters = {query:"",state:"",sphere:""}, projectFilterGeneration = 0, projectFilterTimer;
let projectEditorOpen = false, projectEditorElement = null;
const projectDrafts = new Map();
const referenceDrafts = new Map();
const fileDrafts = new Map();
const emptySearch = () => ({query:"", area:"all", availability:"all", result:null});
let searchState = emptySearch();
let listing = {sort:"updated", down:true, shape:"list"}, chosen = new Set();
try { listing = {...listing, ...JSON.parse(localStorage.getItem("atlas.listing") || "{}")}; } catch { /* the defaults do */ }
const labels = {faustus:"Faustus",writer:"Writer",lumiere:"Lumiere",prospero:"Prospero",borges:"Borges",kafka:"Kafka",daguerre:"Daguerre",scheherazade:"Scheherazade",home:"HomeHoard",ui:"Atlas"};
const appName = (id) => labels[id] || String(id || "").replace(/^./, c => c.toUpperCase());
const node = (tag, text, cls) => {const e=document.createElement(tag); if(text!==undefined)e.textContent=word(text); if(cls)e.className=cls; return e;};
let messageTimer = 0;
function message(text, error=false, actions=[]) {
  const el=$("#message");clearTimeout(messageTimer);el.textContent=text;el.dataset.error=String(error);el.hidden=!text;
  for(const [label,run] of actions)el.append(button(label,()=>{el.hidden=true;run();},"h-btn h-btn-0 h-btn-s"));
  if(text&&!error)messageTimer=setTimeout(()=>{el.hidden=true;},actions.length?8000:5000);
  else if(text)el.append(button(say("Cerrar","Close"),()=>{el.hidden=true;},"h-btn h-btn-0 h-btn-s"));
}
async function api(path, body) {const res=await fetch(path,{method:body?"POST":"GET",credentials:"same-origin",headers:body?{"Content-Type":"application/json"}:{},body:body?JSON.stringify(body):undefined});const result=await res.json();if(!res.ok||result.ok===false)throw Object.assign(new Error(result.error||"Atlas no pudo completar la operación. Prueba de nuevo."), {status:res.status});return result.result||result;}
const call=(name,arguments_)=>api("/api/agent/call",{name:`atlas_${name}`,arguments:arguments_});
async function copy(value) {try{await navigator.clipboard.writeText(value);message(say("Ruta copiada","Path copied"));return true;}catch(e){message("No se pudo copiar. Selecciona la ruta y cópiala con Ctrl+C.",true);return false;}}
function button(text, action, cls) {const b=node("button",text,cls);b.type="button";b.addEventListener("click",action);return b;}
const familyText = {
  es: {arrived:"Abierto desde la familia", missing:"Este elemento ya no está",
    failed:"No se pudo abrir el elemento", projects:"Ir a Proyectos", retry:"Reintentar",
    related:"Relacionado", private:"Elemento privado: no se consulta la memoria.",
    waiting:"Sigue buscando…",
    copy:"Copiar dirección", copied:"Dirección copiada.", copyFailed:"No se pudo copiar la dirección."},
  en: {arrived:"Opened from the family", missing:"This item is no longer available",
    failed:"Could not open the item", projects:"Go to Projects", retry:"Retry",
    related:"Related", private:"Private item: the memory is not asked.",
    waiting:"Still looking…",
    copy:"Copy address", copied:"Address copied.", copyFailed:"Could not copy the address."},
};
const familyLanguage = () => document.documentElement?.lang?.toLowerCase().startsWith("en") ? "en" : "es";
const familyWords = () => familyText[familyLanguage()];
const familyUri = (kind, id) => "hoard://atlas/" + kind + "/" + encodeURIComponent(id);

async function copyAddress(uri) {
  try {
    await navigator.clipboard.writeText(uri);
    message(familyWords().copied);
  } catch {
    message(familyWords().copyFailed, true);
  }
}

function markArrival(target, title) {
  if (!target || target.isConnected === false) return;
  target.tabIndex = -1;
  target.setAttribute("data-hoard-arrived", "");
  target.focus?.({preventScroll:true});
  const reduced = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView?.({block:"center", behavior:reduced ? "instant" : "smooth"});
  const announcement = $("#address-announcement");
  if (announcement) announcement.textContent = familyWords().arrived + ": " + title;
  setTimeout(() => target.removeAttribute("data-hoard-arrived"), 4000);
}

const fileKey = file => familyUri("file", file.id);
function choosePane(pane) {
  inspectorPane = pane;
  for (const id of ["file", "project"]) {
    const tab = $("#pane-" + id), body = $("#inspector-" + id);
    if (tab) tab.setAttribute("aria-pressed", String(pane === id));
    if (body) body.hidden = pane !== id;
  }
  mountRelated();
}
/** What the family has near the thing in view: one question at a time, for the pane that is open. */
function mountRelated() {
  const kind = inspectorPane, host = $("#inspector-" + kind), project = activeView?.project;
  if (!host || !project || (kind === "file" && !fileDetails)) return;
  for (const old of ["#project-related", "#file-related", ".related-shortcut"]) $(old)?.remove();
  host.append(familyRelated(project, kind === "file" ? fileDetails.file : null));
}
const showPanel = which => { const shell = $("#shell"); if (which) shell.dataset.ve = which; else delete shell.dataset.ve; };

function selectFile(file, view, narrow = true) {
  fileDetails = {projectId:view.project.id, file, busy:false, checked:false, error:"", view};
  chosen = new Set([file.id]);
  markChosen();
  drawFilePane();
  if (narrow && globalThis.matchMedia?.("(max-width:760px)").matches) showPanel("inspector");
}
function openFileDetails(file, view) {
  if (!view.files.some(item => item.id === file.id)) view = {...view, files:[...view.files, file]};
  selectFile(file, view);
  $("#file-details-title")?.focus({preventScroll:true});
}
function closeFileDetails() {
  fileDetails = null; chosen.clear(); markChosen(); drawFilePane(); showPanel(null);
}
/** The chosen file beside the list: what it looks like, what it is, and everything that can be done with it. */
function drawFilePane() {
  const host = $("#inspector-file"), tab = $("#pane-file");
  if (!host) return;
  const details = fileDetails?.projectId === activeProject?.id ? fileDetails : null;
  if (tab) tab.disabled = !details;
  if (!details) { host.replaceChildren(); if (inspectorPane === "file") choosePane("project"); return; }
  const latest = details.view.files.find(file => file.id === details.file.id);
  if (latest) details.file = latest;
  const file = details.file, open = openSummaries(host), at = host.scrollTop;
  const panel = make("section", {class:"file-details", id:"file-details", "aria-labelledby":"file-details-title", "data-hoard-thing":fileKey(file), "data-hoard-title":file.title, "data-hoard-type":kindOf(file)});
  host.replaceChildren(panel);
  const title = make("h3", {id:"file-details-title", tabindex:"-1"}, file.title);
  const heading = make("div", {class:"file-header"}, title, make("button", {class:"h-btn h-btn-0 h-btn-i", type:"button", "aria-label":say("Cerrar ficha", "Close"), title:say("Cerrar ficha", "Close"), onclick:closeFileDetails}, icon("close")));
  const feedback = node("p", details.error || (details.busy ? say("Leyendo el archivo original", "Reading the original file") : details.checked ? (file.exists ? say("Datos al día", "Up to date") : say("No está en su sitio. Se conserva lo último que se sabía de él.", "It is not in its place. What was last known is kept.")) : ""), "reference-feedback");
  feedback.setAttribute("role", details.error ? "alert" : "status");
  const things = () => [{uri:fileKey(file), title:file.title, type:kindOf(file), app:"atlas", kind:"file", id:file.id}];
  const actions = make("div", {class:"file-actions"},
    file.exists && openDocument?.file.id !== file.id ? button(say("Abrir", "Open"), () => showDocument(file), "h-btn") : null,
    file.exists ? button(say("Convertir en…", "Turn into…"), () => globalThis.hoardGestures?.palette?.({things:things()}), "h-btn") : null,
    file.exists ? button(say("Nuevo encargo", "New job"), () => startJob(file), "h-btn") : null);
  const more = make("div", {class:"file-actions"},
    button(say("Copiar ruta", "Copy path"), () => copy(file.path), "h-btn h-btn-0 h-btn-s"),
    button(familyWords().copy, () => copyAddress(fileKey(file)), "h-btn h-btn-0 h-btn-s"));
  const update = button(details.busy ? say("Leyendo", "Reading") : say("Volver a leer", "Read again"), async () => {
    details.busy = true; details.error = ""; drawFilePane();
    try {
      const result = await call("file_resolve", {file_id:file.id});
      details.file = result.file; details.checked = true;
    } catch (error) { details.error = error.message; }
    finally { details.busy = false; }
    if (selected === details.projectId) await refreshInPlace();
    if (fileDetails === details) drawFilePane();
  }, "h-btn h-btn-0 h-btn-s");
  update.disabled = details.busy; more.append(update);
  const facts = node("dl", undefined, "facts"); facts.dataset.hoardLinks = "off";
  const fact = (label, value, cls) => { if (value) facts.append(node("dt", label), node("dd", value, cls)); };
  fact(say("Tipo", "Type"), kindName(kindOf(file)));
  fact(say("Tamaño", "Size"), size(file.size));
  fact(say("Registrado", "Registered"), when(file.updated));
  fact(say("Lo registró", "Registered by"), appName(file.app));
  fact(say("Ruta", "Path"), file.path, "path");
  fact(say("Revisión", "Revision"), String(file.revision || "").replace("sha256:", "").slice(0, 12), "path");
  panel.append(heading,
    file.exists ? "" : make("div", {class:"h-aviso"}, make("span", {class:"h-crece"}, say("No está en su sitio", "It is not in its place"))),
    file.exists ? make("button", {class:"look", hidden:openDocument?.file.id === file.id, type:"button", "aria-label":say("Ver ", "See ") + file.title, onclick:() => showDocument(file)}, make("hoard-preview", {uri:fileKey(file), small:true})) : "",
    actions, make("hoard-proposal", {uri:fileKey(file), brief:true}), facts, more, feedback, make("div", {class:"file-slot"}));
  globalThis.atlasExternalReferences.attachFile?.({view:details.view, call, refresh:refreshInPlace});

  reopen(host, open);
  host.scrollTop = at;
  choosePane("file");
}
const openSummaries = host => [...host.querySelectorAll?.("details[open]>summary") || []].map(s => s.textContent);
const reopen = (host, texts) => { if (texts.length) for (const s of host.querySelectorAll("details>summary")) if (texts.includes(s.textContent)) s.parentElement.open = true; };

function showDocument(file) {
  openDocument?.element.close?.();
  projectTab = "files";
  const element = globalThis.atlasDocuments.open(file, {call, message, back:closeDocument, changed:fresh => { if (fresh && fileDetails?.file.id === fresh.id) fileDetails.file = fresh; refreshInPlace(); }});
  openDocument = {projectId:selected, file, element};
  showPanel(null);
  if (activeView) { drawCentre(activeView); selectFile(file, activeView, false); }
}
function closeDocument() {
  openDocument?.element.close?.(); openDocument = null;
  if (activeView) { drawCentre(activeView); drawFilePane(); }
  $('#files tr[aria-selected="true"]')?.focus({preventScroll:true});
}
function startJob(file) {
  openDocument?.element.close?.(); openDocument = null;
  projectTab = "jobs"; showPanel(null);
  const jobs = drawCentre(activeView);
  jobs?.start(file);
}
function fileRegistrationPanel(view) {
  const p=view.project, openArea=area, key=JSON.stringify([p.id,openArea]), CC=globalThis.atlasCopilotContext;
  const draft=fileDrafts.get(key)||CC.fileDraft();fileDrafts.set(key,draft);
  const section=node("section",undefined,"file-registration");section.id="file-registration";
  const panel=node("section",undefined,"file-form");panel.id="file-panel";panel.hidden=!draft.open;
  panel.dataset.projectId=p.id;panel.dataset.area=openArea;
  const toggle=button("Registrar archivo",()=>{draft.open=!draft.open;panel.hidden=!draft.open;toggle.setAttribute("aria-expanded",String(draft.open));if(draft.open)input.focus();});
  toggle.setAttribute("aria-expanded",String(draft.open));toggle.setAttribute("aria-controls","file-panel");
  const bar=node("div",undefined,"file-header");bar.append(node("h3",openArea==="shared"?say("Ya guardado en Compartidos","Already saved in Shared"):say(`Ya guardado en ${appName(openArea)}`,`Already saved in ${appName(openArea)}`)),toggle);section.append(bar);
  const form=node("form");form.setAttribute("aria-label","Registrar archivo interno");
  const label=node("label","Archivo guardado dentro del proyecto"),input=node("input");
  input.id="relative-path";input.name="relative_path";input.required=true;input.value=draft.values.relative_path;
  input.placeholder=openArea==="shared"?"shared/portada.png":`hoards/${openArea}/proyecto`;
  label.append(input,node("small","Ruta del archivo ya guardado. Atlas lee sus bytes para registrar la revisión; no modifica su contenido."));
  const titleLabel=node("label","Título descriptivo (opcional)"),title=node("input");
  title.id="file-title";title.name="title";title.value=draft.values.title;
  titleLabel.append(title,node("small","Identifica el archivo en Atlas; no cambia su nombre ni su ruta. Vacío: se utiliza el nombre del archivo."));
  for(const field of [input,title])field.addEventListener("input",()=>CC.editFileDraft(draft,field.name,field.value));
  const help=node("p","Si esta ruta ya está registrada, se actualiza su revisión y se conservan el título y la aplicación anteriores.","muted wide");
  const actions=node("div",undefined,"form-actions"),submit=node("button",draft.saving?"Registrando…":"Registrar");
  submit.type="submit";submit.disabled=draft.saving;
  actions.append(submit,button("Cancelar",()=>{draft.open=false;panel.hidden=true;toggle.setAttribute("aria-expanded","false");toggle.focus();},"quiet"));
  form.append(label,titleLabel,help,actions);panel.append(form);
  if(draft.error){const error=node("p",draft.error,"state");error.setAttribute("role","alert");panel.append(error);}
  section.append(panel);
  if(draft.receipt){const f=draft.receipt,receipt=node("section",undefined,"registration-receipt");receipt.setAttribute("aria-label","Último registro confirmado");receipt.setAttribute("role","status");receipt.append(node("h3","Registro confirmado"),node("p",f.title),node("p",f.relative_path,"path"),node("p",say("Registrado por ","Registered by ")+appName(f.app),"muted"));section.append(receipt);}
  form.addEventListener("submit",async e=>{
    e.preventDefault();submit.disabled=true;submit.textContent="Registrando…";
    const ok=await CC.saveFileDraft(draft,async(values,requestId)=>{
      let relative=values.relative_path.trim().replaceAll("\\","/");
      const base=p.path.replaceAll("\\","/")+"/";
      if(relative.toLowerCase().startsWith(base.toLowerCase()))relative=relative.slice(base.length);
      return call("file_register",{project_id:p.id,relative_path:relative,app:openArea==="shared"?p.owner:openArea,title:values.title,request_id:requestId});
    },()=>crypto.randomUUID());
    if(selected!==p.id||activeProject?.id!==p.id)return;
    if(area===openArea){
      const focus=captureFileDraft();$("#file-registration")?.replaceWith(fileRegistrationPanel(view));restoreFileDraft(focus);
    }
    if(ok)await refreshInPlace();
  });
  return section;
}
function captureProjectEditorFocus() {
  const field=document.activeElement;
  if(!projectEditorElement?.contains(field)||!field.name)return null;
  return {name:field.name,start:field.selectionStart,end:field.selectionEnd};
}
function restoreProjectEditorFocus(focus) {
  if(!focus||!projectEditorElement)return;
  const field=projectEditorElement.querySelector(`[name="${focus.name}"]`);
  if(!field)return;
  field.focus();try{field.setSelectionRange(focus.start,focus.end);}catch(e){}
}
function projectEditorPanel(project) {
  const CC=globalThis.atlasCopilotContext;
  const draft=projectDrafts.get(project.id)||CC.projectDraft(project);
  projectDrafts.set(project.id,draft);CC.refreshProjectDraft(draft,project);
  const panel=node("section",undefined,"project-editor");panel.setAttribute("aria-label","Editar proyecto");
  panel.append(node("h3","Datos del proyecto"));
  const facts=node("dl",undefined,"project-facts");
  for(const [label,value] of [["Responsable",`${appName(project.owner)} (${project.owner})`],["Ámbito",({personal:"Personal",work:"Trabajo",freelance:"Autónomo"})[project.sphere]||project.sphere],["Carpeta del proyecto",project.path]]){
    facts.append(node("dt",label),node("dd",value,label==="Carpeta del proyecto"?"path":undefined));
  }
  panel.append(facts,node("p","Cambiar el nombre no mueve la carpeta. El responsable y las rutas se conservan.","muted"));
  const form=node("form"),fields=node("fieldset",undefined,"project-edit-fields");fields.disabled=draft.saving;
  fields.append(node("legend","Nombre, objetivo y organización"));
  function field(key,label,tag="input",wide=false) {
    const group=node("label",label,wide?"wide":undefined),input=node(tag);input.name=key;input.id=`project-edit-${key}`;
    if(key==="state")for(const [value,text] of [["active","En curso"],["archived","Archivado"]]){const option=node("option",text);option.value=value;input.append(option);}
    input.value=draft.values[key];if(key==="name"){input.required=true;input.maxLength=200;}
    if(key==="goal"){input.rows=3;input.maxLength=2000;}
    input.addEventListener(tag==="select"?"change":"input",()=>CC.editProjectDraft(draft,key,input.value));group.append(input);fields.append(group);return group;
  }
  field("name","Nombre");
  field("members","Otros Hoards que participan").append(node("small",`IDs separados por comas, por ejemplo writer, lumiere. ${project.owner} permanece como responsable.`));
  field("goal","Objetivo (opcional)","textarea",true);
  field("state","Estado","select").append(node("small","Archivar conserva los archivos y permite reactivar el proyecto desde esta misma ficha."));
  fields.append(node("p","Añadir un Hoard prepara su carpeta. Retirarlo restringe su acceso por la API; sus archivos y carpetas se conservan.","wide muted"));
  const actions=node("div",undefined,"form-actions"),submit=node("button",draft.saving?"Guardando…":"Guardar cambios");submit.type="submit";
  actions.append(submit,button("Descartar cambios",()=>{projectDrafts.delete(project.id);projectEditorOpen=false;projectEditorElement=null;panel.remove();const toggle=$("#edit-project");if(toggle){toggle.textContent=say("Editar proyecto","Edit project");toggle.setAttribute("aria-expanded","false");toggle.focus();}},"quiet"));
  fields.append(actions);form.append(fields);panel.append(form);
  form.addEventListener("submit",async event=>{
    event.preventDefault();const patch={...draft.patch};
    if(!Object.keys(patch).length){message("No hay cambios que guardar.");return;}
    draft.requestId ||= crypto.randomUUID();draft.saving=true;fields.disabled=true;submit.textContent="Guardando…";
    try {
      const result=await call("project_update",{project_id:project.id,...patch,request_id:draft.requestId});
      projectDrafts.delete(project.id);projects=projects.map(p=>p.id===project.id?result.project:p);projectNavigation();
      if(selected===project.id){projectEditorOpen=false;message(say("Proyecto guardado","Project saved"));await refreshInPlace();}
    }catch(error){if(selected===project.id)message(error.message,true);}
    finally{draft.saving=false;fields.disabled=false;submit.textContent="Guardar cambios";if(selected===project.id&&projectEditorElement!==panel){const latest=projectEditorElement?.querySelector("fieldset");if(latest)latest.disabled=false;const latestSubmit=projectEditorElement?.querySelector('[type="submit"]');if(latestSubmit)latestSubmit.textContent="Guardar cambios";}}
  });
  return panel;
}
function drawProjectNavigation(visible) {
  const nav=$("#projects"), sphere={work:say("Trabajo","Work"),freelance:say("Autónomo","Freelance")};
  nav.replaceChildren(...visible.map(p=>{
    const row=button("",()=>{showPanel(null);choose(p.id);},"h-fila"),uri=familyUri("project",p.id);
    row.setAttribute("aria-current",String(p.id===selected));row.dataset.hoardThing=uri;row.dataset.hoardDrop=uri;row.dataset.hoardTitle=p.name;row.title=p.goal||p.name;
    row.append(node("span",p.name,"h-crece h-corta"));
    const note=p.state==="archived"?say("Archivado","Archived"):sphere[p.sphere];if(note)row.append(node("small",note));
    return row;}));
  if(!visible.length)nav.append(node("p",projects.length?say("Ningún proyecto con estos filtros","No projects with these filters"):say("Todavía no hay proyectos","No projects yet"),"muted"));
  $("#project-filter-status").textContent=`${visible.length} de ${projects.length} proyectos`;
  $("#project-filter-reset").hidden=!Object.values(projectFilters).some(Boolean);
  const outside=selected&&!visible.some(p=>p.id===selected),note=$("#project-filter-selection");
  note.hidden=!outside;note.textContent=outside?say("Abierto fuera del filtro: ","Open outside the filter: ")+(activeProject?.name||projects.find(p=>p.id===selected)?.name||""):"";
}
async function projectNavigation() {
  const generation=++projectFilterGeneration,filters={...projectFilters},nav=$("#projects");
  const filtered=Object.values(filters).some(Boolean);
  nav.setAttribute("aria-busy","true");$("#project-filter-submit").textContent="Filtrar";
  if(filtered)$("#project-filter-status").textContent="Actualizando proyectos…";
  try {
    const visible=filtered?(await call("projects",filters)).projects:projects;
    if(generation!==projectFilterGeneration)return;
    drawProjectNavigation(visible);
  }catch(error){if(generation===projectFilterGeneration){$("#project-filter-status").textContent="No se pudo filtrar. Se conserva la lista anterior; reintenta la consulta.";$("#project-filter-submit").textContent="Reintentar";}}
  finally{if(generation===projectFilterGeneration)nav.removeAttribute("aria-busy");}
}
function updateProjectFilters(delayed=false) {
  projectFilters={query:$("#project-query").value,state:$("#project-state").value,sphere:$("#project-sphere").value};
  ++projectFilterGeneration;clearTimeout(projectFilterTimer);
  if(delayed){$("#projects").setAttribute("aria-busy","true");$("#project-filter-status").textContent="Actualizando proyectos…";projectFilterTimer=setTimeout(projectNavigation,250);}
  else projectNavigation();
}
$("#project-query").addEventListener("input",()=>updateProjectFilters(true));
for(const selector of ["#project-state","#project-sphere"])$(selector).addEventListener("change",()=>updateProjectFilters());
$("#project-filter-form").addEventListener("submit",event=>{event.preventDefault();updateProjectFilters();});
$("#project-filter-reset").addEventListener("click",()=>{$("#project-query").value="";$("#project-state").value="";$("#project-sphere").value="";updateProjectFilters();});
let addressRead = false;
let addressFocus = null;
let addressFile = null;
function showAddressError(missing, retry) {
  const words = familyWords();
  const panel = node("section", undefined, "empty");
  const heading = node("h2", missing ? words.missing : words.failed);
  heading.tabIndex = -1;
  const actions = node("div", undefined, "form-actions address-actions");
  if (retry) actions.append(button(words.retry, retry));
  actions.append(button(words.projects, () => { if (globalThis.matchMedia?.("(max-width:760px)").matches) showPanel("lateral"); ($("#projects button") || $("#project-query"))?.focus(); }, "h-btn"));
  panel.append(heading, actions);
  $("#main").replaceChildren(make("section", {class:"h-centro"}, panel));
  heading.focus?.();
}

async function openAddress() {
  const search = globalThis.location?.search;
  if (!search || addressRead) return false;
  const query = new URLSearchParams(search);
  const kind = ["anchor", "file", "result", "run", "project"].find(key => query.has(key));
  if (!kind) return false;
  addressRead = true;
  const generation = loadGeneration;
  try {
    const path = "/api/locate?kind=" + kind + "&id=" + encodeURIComponent(query.get(kind));
    const found = await api(path + (kind === "file" || kind === "anchor" ? "&include_file=1" : ""));
    if (generation !== loadGeneration) return false;
    selected = found.project_id;
    area = "shared";
    projectTab = {anchor:"anchors", result:"results", run:"jobs"}[kind] || "files";
    fileDetails = null;
    addressFocus = {...found, kind};
    addressFile = found.file || null;
    if (kind === "anchor") globalThis.atlasAnchors?.focus?.(found.project_id, found.file_id, found.anchor_id);
    return false;
  } catch (error) {
    if (generation !== loadGeneration) return false;
    const missing = [400, 403, 404].includes(error.status);
    showAddressError(missing, missing ? null : () => { addressRead = false; refresh(); });
    return true;
  }
}

function renderAddress(view) {
  const focus = addressFocus;
  if (!focus || focus.project_id !== view.project.id) { render(view); return; }
  addressFocus = null;
  if (focus.kind === "file") {
    const file = view.files.find(item => item.id === focus.file_id) || addressFile;
    if (!file) { showAddressError(true); return; }
    fileDetails = {projectId:view.project.id, file, busy:false, checked:false, error:"", view};
    chosen = new Set([file.id]); inspectorPane = "file";
  }
  render(view, focus.result_id);
  if (focus.kind === "project") markArrival($("#project-title"), view.project.name);
  if (focus.kind === "file" && globalThis.matchMedia?.("(max-width:760px)").matches) showPanel("inspector");
  if (focus.kind === "file") markArrival($("#file-details"), fileDetails.file.title);
}
async function choose(id) {
  if (addressRead && globalThis.location?.search) {
    globalThis.history?.replaceState?.(null, "", globalThis.location.pathname || "/");
  }
  addressFocus = null;
  addressFile = null;
  invalidateReferences();fileDetails=null;chosen.clear();inspectorPane="project";openDocument?.element.close?.();openDocument=null;selected=id;area="shared";projectTab="files";projectEditorOpen=false;searchState=emptySearch();projectNavigation();await showProject();}
async function showProject() {invalidateReferences();if(!selected)return;const requestedId=selected,generation=++loadGeneration;activeProject=null;const loading=node("section",undefined,"empty");loading.append(node("p",say("Cargando archivos del proyecto","Loading the project files"),"h-carga"));if(!$("#centre")?.isConnected)$("#main").replaceChildren(make("section",{class:"h-centro"},loading));$("#main").setAttribute("aria-busy","true");try{const view=await call("project",{project_id:requestedId});if(generation!==loadGeneration||selected!==requestedId)return;activeProject=view.project;renderAddress(view);}catch(e){if(generation===loadGeneration&&selected===requestedId){$("#main").replaceChildren(make("section",{class:"h-centro"},loading));loading.replaceChildren(node("p",say("No se pudo abrir el proyecto.","The project could not be opened.")),button(say("Reintentar","Retry"),showProject,"h-btn"));message(e.message,true);}}finally{if(generation===loadGeneration)$("#main").removeAttribute("aria-busy");}}
function invalidateReferences() {
  const draft = referenceDrafts.get(selected);
  if (!draft) return;
  draft.generation++; draft.snapshot=null; draft.busy=false; draft.error="";
  draft.paint?.();
}
function referencePanel(view) {
  const project=view.project;
  let draft=referenceDrafts.get(project.id);
  if (!draft) { draft={ids:[],pick:"",open:false,snapshot:null,busy:false,error:"",generation:0}; referenceDrafts.set(project.id,draft); }
  const panel=node("details",undefined,"context-references"); panel.open=draft.open;
  panel.addEventListener("toggle",()=>{draft.open=panel.open;});
  const summary=node("summary","Preparar referencias"); panel.append(summary);
  const body=node("div"); panel.append(body);
  function changeSelection(ids) {
    draft.ids=ids; draft.generation++; draft.snapshot=null; draft.busy=false; draft.error=""; paint();
  }
  function paint() {
    body.replaceChildren();
    body.append(node("p","Elige archivos de todo el proyecto, en el orden que quieras compartirlos. Los filtros y las carpetas no cambian esta selección.","muted"));
    const picker=node("div",undefined,"context-picker"),label=node("label","Archivo registrado"),select=node("select"); select.id="context-file";
    const placeholder=node("option","Selecciona un archivo…"); placeholder.value=""; select.append(placeholder);
    for(const file of view.files.filter(file=>!draft.ids.includes(file.id))) {
      const option=node("option",`${file.title} (${file.relative_path||file.path})${file.external?", "+say("solo lectura","read only"):""}${file.exists?"":", "+say("no está","missing")}`);
      option.value=file.id; select.append(option);
    }
    select.value=draft.pick; select.addEventListener("change",()=>{draft.pick=select.value;add.disabled=!draft.pick||draft.ids.length>=20;});
    label.append(select); const add=button("Añadir a la selección",()=>{if(!draft.pick||draft.ids.length>=20)return;const id=draft.pick;draft.pick="";changeSelection([...draft.ids,id]);});
    add.disabled=!draft.pick||draft.ids.length>=20; picker.append(label,add); body.append(picker);
    body.append(node("p",`${draft.ids.length} de 20 archivos seleccionados`,"context-count"));
    const chosen=node("ol",undefined,"context-selection");
    for(const id of draft.ids) {
      const file=view.files.find(file=>file.id===id),item=node("li"),description=node("div");
      description.append(node("strong",file?.title||`Archivo #${id}`),node("p",file?.relative_path||file?.path||"Ya no figura en este proyecto; retíralo para preparar otra selección.","path"));
      const remove=button("Quitar",()=>changeSelection(draft.ids.filter(value=>value!==id)),"quiet");remove.setAttribute("aria-label",`Quitar ${file?.title||id} de la selección`);
      item.append(description,remove);chosen.append(item);
    }
    body.append(chosen);
    if(!draft.ids.length)body.append(node("p","Sin archivos, se preparan sólo los datos del proyecto.","muted"));
    body.append(node("p","Preparar lee los originales para actualizar hash, tamaño y fecha de modificación de los archivos elegidos. No los modifica ni abre aplicaciones. El JSON contiene referencias y metadatos, no el contenido de los archivos.","context-help muted"));
    const prepare=button(draft.busy?"Preparando referencias…":"Preparar JSON",async()=>{
      const generation=++draft.generation,ids=[...draft.ids]; draft.busy=true;draft.snapshot=null;draft.error="";paint();
      try {
        const snapshot=await globalThis.atlasCopilotContext.referenceSnapshot(fetch,project.id,ids);
        if(generation!==draft.generation||selected!==project.id)return;
        draft.snapshot=snapshot;
      } catch(error) { if(generation===draft.generation&&selected===project.id)draft.error=error.message; }
      finally { if(generation===draft.generation&&selected===project.id){draft.busy=false;draft.paint();} }
    });
    prepare.disabled=draft.busy;body.append(prepare);
    if(draft.error){const error=node("p",draft.error,"reference-feedback");error.setAttribute("role","alert");body.append(error);}
    if(!draft.snapshot)return;
    const snapshot=draft.snapshot,context=snapshot.context,result=node("section",undefined,"context-result");result.setAttribute("aria-label","Referencias preparadas");
    result.append(node("h3","Referencias preparadas"),node("p",`${project.name}: ${context.members.map(appName).join(", ")}`),node("p",context.goal||"Sin objetivo indicado.","muted"),node("p",`Preparado: ${new Date(context.assembled_at*1000).toLocaleString()}`,"muted"));
    const files=node("ul",undefined,"context-file-summary");
    for(const file of context.files){
      const item=node("li");item.append(node("strong",file.title),node("p",file.path,"path"),node("p",`${file.exists?say("En su ruta","In place"):say("No encontrado; se conserva la revisión registrada","Not found; the registered revision is kept")}${file.external?", "+say("solo lectura","read only"):""}`,file.exists?"muted":"state"),node("p",`Revisión registrada: ${file.revision}`,"path"));files.append(item);
    }
    result.append(files,node("p","Respuesta JSON nativa completa {ok, tool, result}. Copiar y descargar conservan el mismo texto original, incluidos los enteros de las fechas de modificación.","context-help muted"));
    const actions=node("div",undefined,"form-actions"),feedback=node("p","","reference-feedback");feedback.setAttribute("role","status");
    actions.append(button("Copiar JSON",async()=>{try{await navigator.clipboard.writeText(snapshot.raw);feedback.textContent="JSON de referencias copiado.";}catch(error){feedback.textContent="No se pudo copiar. Abre el texto JSON, selecciónalo y usa Ctrl+C.";}}),button("Descargar JSON",()=>{
      const url=URL.createObjectURL(new Blob([snapshot.raw],{type:"application/json;charset=utf-8"})),link=node("a");link.href=url;link.download=`atlas-referencias-${project.id}.json`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);feedback.textContent="Descarga del JSON iniciada.";
    }));
    const rawDetails=node("details"),rawLabel=node("label","Respuesta JSON de Atlas"),raw=node("textarea");raw.readOnly=true;raw.rows=9;raw.value=snapshot.raw;rawLabel.append(raw);rawDetails.append(node("summary","Ver texto JSON completo"),rawLabel);
    result.append(actions,feedback,rawDetails);body.append(result);
  }
  draft.paint=paint;paint();return panel;
}
function referenceFormSnapshot() {
  const draft=referenceDrafts.get(selected);
  if(!draft?.open)return null;
  const context=draft.snapshot?.context;
  return {form:"context",mode:"prepare",project_id:selected,fields:{file_ids:[...draft.ids],pending_file_id:draft.pick},preparing:draft.busy,
    ...(context?{prepared:{project_id:context.project_id,assembled_at:context.assembled_at,files:context.files.map(file=>({id:file.id,title:file.title,revision:file.revision,exists:file.exists}))}}:{})};
}
const RELATED_SCRIPT = "/api/family/related.js";
const relatedKept = new Map();
function relatedElement(kind, uri, title, privateItem) {
  if (!globalThis.customElements?.get("hoard-related") &&
      !document.querySelector('script[src="' + RELATED_SCRIPT + '"]') && document.head) {
    const script = node("script");
    script.type = "module";
    script.src = RELATED_SCRIPT;
    document.head.append(script);
  }
  if (!relatedKept.has(kind)) {
    const element = node("hoard-related");
    element.setAttribute("limit", "6");
    relatedKept.set(kind, element);
  }
  const element = relatedKept.get(kind);
  const attrs = {uri, "item-title":title, lang:familyLanguage(), "private-label":familyWords().private};
  for (const [name, value] of Object.entries(attrs)) {
    if (element.getAttribute(name) !== value) element.setAttribute(name, value);
  }
  if (privateItem) element.setAttribute("data-private", "");
  else element.removeAttribute("data-private");
  return element;
}

function familyLinks() {
  import("/api/family/uri-links.js").then(module => {
    const main = $("#main");
    const handle = (module.hoardLinks || globalThis.hoardLinks).enhance(main);
    const openRelated = event => {
      if ((event.type === "auxclick" && event.button !== 1) ||
          (event.type === "click" && event.button !== 0)) return;
      const link = event.composedPath().find(el => el.tagName === "A" &&
        el.getRootNode().host?.localName === "hoard-related" && el.dataset.uri);
      if (!link) return;
      event.preventDefault();
      event.stopPropagation();
      link.setAttribute("data-hoard-uri", link.dataset.uri);
      const item = link.getRootNode().host.data?.items?.find(item => item.uri === link.dataset.uri);
      if (item?.locator) link.setAttribute("data-hoard-locator", item.locator);
      handle.open(link, {tab:event.ctrlKey || event.metaKey || event.button === 1});
    };
    main.addEventListener("click", openRelated, true);
    main.addEventListener("auxclick", openRelated, true);
  }).catch(() => {});
}

function familyRelated(project, file, heading = $("#project-title .project-heading")) {
  const block = node("div", undefined, "family-related");
  const kind = file ? "file" : "project";
  const related = relatedElement(kind, familyUri(kind, (file || project).id), file ? file.title : project.name,
    project.state === "archived");
  block.id = kind + "-related";
  block.tabIndex = -1;
  const shortcut = button("", () => {
    if (globalThis.matchMedia?.("(max-width:760px)").matches) showPanel("inspector");
    block.focus({preventScroll:true});
    block.scrollIntoView({block:"start"});
  }, "h-btn h-btn-0 h-btn-s related-shortcut");
  shortcut.setAttribute("aria-controls", block.id);
  const hint = node("p", "", "muted related-hint");
  hint.setAttribute("role", "status");
  let timer;
  function update() {
    if (timer !== undefined) clearTimeout(timer);
    const count = related.state === "ready" ? related.data?.items?.length : 0;
    shortcut.hidden = !count;
    if (count) shortcut.textContent = familyWords().related + " (" + count + ")";
    hint.textContent = "";
    if (related.state === "loading") timer = setTimeout(() => {
      if (block.isConnected) hint.textContent = familyWords().waiting;
    }, 2000);
  }
  block.addEventListener("hoard-related-state", update);
  block.append(related, hint);
  if (heading) heading.append(shortcut);
  update();
  return block;
}
const COLUMNS = {
  title:[() => say("Archivo", "File"), f => plain(f.title)], folder:[() => say("Carpeta", "Folder"), f => plain(folderOf(f))],
  app:[() => say("De", "From"), f => plain(f.app)], size:[() => say("Tamaño", "Size"), f => f.size || 0], updated:[() => say("Registrado", "Registered"), f => f.updated || 0],
};
const folderOf = file => file.external ? say("Fuera del disco", "Outside the disk") : (file.relative_path || "").split("/").slice(0, -1).join("/").replace(/^shared\/?/, say("Compartidos/", "Shared/")).replace(/^hoards\//, "").replace(/\/$/, "");
const inArea = (file, where) => where === "all" || (where === "external" ? file.external : (file.relative_path || "").startsWith(where === "shared" ? "shared/" : `hoards/${where}/`));
function listed(view) {
  const words = plain(searchState.query).split(/\s+/).filter(Boolean), [, value] = COLUMNS[listing.sort] || COLUMNS.updated;
  const files = view.files.filter(f => inArea(f, searchState.area) && (searchState.availability === "all" || f.exists === (searchState.availability === "present")) &&
    words.every(w => plain(f.title + " " + (f.relative_path || f.source_path)).includes(w)));
  return files.sort((a, b) => { const x = value(a), y = value(b); return (x < y ? -1 : x > y ? 1 : 0) * (listing.down ? -1 : 1); });
}
const keepListing = () => { try { localStorage.setItem("atlas.listing", JSON.stringify(listing)); } catch { /* a private window */ } };
function markChosen() {
  for (const row of document.querySelectorAll?.("#files [data-file]") || []) {
    const on = chosen.has(row.dataset.file);
    row.setAttribute("aria-selected", String(on)); row.tabIndex = on || (!chosen.size && !row.previousElementSibling) ? 0 : -1;
  }
  const bar = $("#chosen-bar");
  if (bar) { bar.hidden = chosen.size < 2; const b = bar.querySelector("b"); if (b) b.textContent = say(`${chosen.size} archivos`, `${chosen.size} files`); }
}
const chosenThings = view => view.files.filter(f => chosen.has(f.id)).map(f => ({uri:fileKey(f), title:f.title, type:kindOf(f), app:"atlas", kind:"file", id:f.id}));

function filesPane(view) {
  const p = view.project, wheel = make("div", {class:"h-rueda", id:"files"});
  const query = make("input", {class:"h-campo", type:"search", id:"file-query", placeholder:say("Filtrar archivos", "Filter files"), "aria-label":say("Nombre o ruta", "Name or path"), maxlength:"200"});
  query.value = searchState.query;
  const select = (label, options, value, change) => { const el = make("select", {class:"h-sel", "aria-label":label}, options.map(([v, t]) => make("option", {value:v}, t))); el.value = value; el.addEventListener("change", () => change(el.value)); return el; };
  const folder = select(say("Carpeta", "Folder"), [["all", say("Todas las carpetas", "All folders")], ["shared", say("Compartidos", "Shared")], ...p.members.map(id => [id, appName(id)]), ["external", say("Fuera del disco", "Outside the disk")]], searchState.area,
    value => { searchState.area = value; area = p.members.includes(value) ? value : "shared"; $("#file-registration")?.replaceWith(fileRegistrationPanel(view)); draw(); });
  const place = select(say("Disponibilidad", "Availability"), [["all", say("Estén o no", "Present or not")], ["present", say("En su sitio", "In place")], ["missing", say("No encontrados", "Not found")]], searchState.availability, value => { searchState.availability = value; draw(); });
  const shape = make("div", {class:"h-seg", role:"group", "aria-label":say("Cómo se ven", "View")}, [["list", say("Lista", "List")], ["board", say("Tablero", "Board")]].map(([id, label]) =>
    make("button", {type:"button", "aria-pressed":String(listing.shape === id), "aria-label":label, title:label, onclick:event => { listing.shape = id; keepListing(); for (const b of event.currentTarget.parentElement.children) b.setAttribute("aria-pressed", String(b === event.currentTarget)); draw(); }}, icon(id))));
  query.addEventListener("input", () => { searchState.query = query.value; draw(); });
  query.addEventListener("keydown", event => {
    if (event.key === "ArrowDown") { event.preventDefault(); wheel.querySelector("[data-file]")?.focus(); }
    if (event.key === "Escape" && query.value) { event.preventDefault(); query.value = searchState.query = ""; draw(); }
  });
  const pick = (file, event) => {
    if (event.ctrlKey || event.metaKey) { chosen.has(file.id) ? chosen.delete(file.id) : chosen.add(file.id); markChosen(); return; }
    if (event.shiftKey && fileDetails) {
      const ids = [...wheel.querySelectorAll("[data-file]")].map(r => r.dataset.file), a = ids.indexOf(fileDetails.file.id), b = ids.indexOf(file.id);
      if (a >= 0) { chosen = new Set(ids.slice(Math.min(a, b), Math.max(a, b) + 1)); markChosen(); return; }
    }
    selectFile(file, view);
  };
  const thing = file => ({"data-file":file.id, "data-hoard-thing":fileKey(file), "data-hoard-type":kindOf(file), "data-hoard-title":file.title, "aria-selected":String(chosen.has(file.id)), tabindex:"-1",
    onclick:event => pick(file, event), ondblclick:() => { if (file.exists) showDocument(file); }});
  function draw() {
    const files = listed(view), here = view.files.filter(f => inArea(f, searchState.area));
    searchState.result = searchState.query || searchState.availability !== "all" || searchState.area !== "all" ? {query:searchState.query, area:searchState.area, availability:searchState.availability, total:files.length} : null;
    if (!files.length) {
      wheel.replaceChildren(here.length || searchState.result ? make("div", {class:"h-vacio"}, make("b", {}, searchState.query ? say(`Ningún archivo con «${searchState.query}»`, `No files with “${searchState.query}”`) : say("Ningún archivo aquí", "No files here")),
        button(say("Quitar los filtros", "Clear the filters"), () => { searchState = emptySearch(); drawCentre(view); }, "h-btn")) :
        make("div", {class:"h-vacio"}, make("b", {}, say("Este proyecto todavía no tiene archivos", "This project has no files yet")), button(say("Subir archivos", "Upload files"), pickUploads, "h-btn"), button(say("Copiar la ruta de la carpeta", "Copy the folder path"), () => copy(p.shared_path), "h-btn h-btn-0")));
      return;
    }
    if (listing.shape === "board") {
      wheel.replaceChildren(make("div", {class:"h-cosas", role:"listbox", "aria-label":say("Archivos", "Files")}, files.map(file => make("div", {class:"h-cosa", role:"option", ...thing(file)},
        file.exists ? make("hoard-preview", {uri:fileKey(file), small:true}) : make("span", {class:"gone"}, icon(kindOf(file))), make("b", {}, file.title), make("small", {}, file.exists ? size(file.size) : say("No está en su sitio", "Not in its place"))))));
    } else {
      const head = make("tr", {}, Object.entries(COLUMNS).map(([key, [label]]) => make("th", {class:"c-" + key + (key === "size" ? " h-num" : ""), "aria-sort":listing.sort === key ? (listing.down ? "descending" : "ascending") : null},
        make("button", {type:"button", onclick:() => { listing.down = listing.sort === key ? !listing.down : ["size", "updated"].includes(key); listing.sort = key; keepListing(); draw(); }}, label() + (listing.sort === key ? (listing.down ? " ↓" : " ↑") : "")))));
      const body = make("tbody", {}, files.map(file => make("tr", thing(file),
        make("td", {class:"c-title"}, make("div", {}, icon(kindOf(file)), make("span", {class:"h-corta", title:file.title}, file.title), file.exists ? null : make("span", {class:"h-ins h-ins-x"}, say("No está", "Missing")), file.external ? make("span", {class:"h-ins"}, say("Solo lectura", "Read only")) : null)),
        make("td", {class:"c-folder"}, folderOf(file)), make("td", {class:"c-app"}, appName(file.app)), make("td", {class:"c-size h-num"}, size(file.size)), make("td", {class:"c-updated"}, when(file.updated)))));
      wheel.replaceChildren(make("table", {class:"h-tabla", "aria-label":say("Archivos", "Files")}, make("thead", {}, head), body));
    }
    markChosen();
  }
  wheel.addEventListener("keydown", event => {
    const row = event.target.closest?.("[data-file]");
    if (!row || event.target !== row) return;
    const file = view.files.find(f => f.id === row.dataset.file), step = {ArrowDown:1, ArrowUp:-1, ...(listing.shape === "board" ? {ArrowRight:1, ArrowLeft:-1} : {})}[event.key];
    if (step) {
      const next = step > 0 ? row.nextElementSibling : row.previousElementSibling;
      event.preventDefault();
      if (next) { selectFile(view.files.find(f => f.id === next.dataset.file), view, false); next.focus({preventScroll:true}); next.scrollIntoView({block:"nearest"}); }
    } else if (event.key === "Enter" && file?.exists) { event.preventDefault(); showDocument(file); }
    else if (event.key === "Escape" && fileDetails) { event.preventDefault(); closeFileDetails(); row.focus(); }
  });
  draw();
  const missing = view.files.filter(f => !f.exists).length;
  const bar = make("div", {class:"h-flot h-suelto", id:"chosen-bar", role:"toolbar", hidden:true}, node("b"),
    button(say("Convertir", "Convert"), () => globalThis.hoardGestures?.palette?.({things:chosenThings(view)}), "h-btn h-btn-0"),
    button(say("Añadir a referencias", "Add to references"), () => {
      const draft = referenceDrafts.get(p.id); if (!draft) return;
      draft.ids = [...new Set([...draft.ids, ...chosen])].slice(0, 20); draft.snapshot = null; draft.generation++; draft.paint?.();
      choosePane("project"); const panel = $(".context-references"); panel.open = true; panel.scrollIntoView({block:"start"});
    }, "h-btn h-btn-0"),
    make("button", {class:"h-btn h-btn-0 h-btn-i", type:"button", "aria-label":say("Quitar la selección", "Clear the selection"), onclick:() => { chosen = new Set(fileDetails ? [fileDetails.file.id] : []); markChosen(); }}, icon("close")));
  return [make("div", {class:"h-herr files-bar"}, query, folder, place, make("span", {class:"h-crece"}), shape),
    missing && searchState.availability !== "missing" ? make("div", {class:"h-aviso"}, make("span", {class:"h-crece"}, missing === 1 ? say("1 archivo no está en su sitio", "1 file is not in its place") : say(`${missing} archivos no están en su sitio`, `${missing} files are not in their place`)),
      button(say("Ver", "See"), () => { searchState.availability = "missing"; drawCentre(view); }, "h-btn h-btn-0 h-btn-s")) : null, wheel, bar];
}
function pickUploads() {
  const input = $("#upload-files"); if (!input) return;
  input.addEventListener("change", () => { if (input.files.length) input.form.requestSubmit(); }, {once:true});
  input.click();
}
/** The middle of the page: the project, its parts, and the part that is open. */
function drawCentre(view, resultId) {
  const centre = $("#centre"); if (!centre) return null;
  const p = view.project, wheel = centre.querySelector?.("#files"), at = wheel?.scrollTop || 0;
  let inside, body;
  if (projectTab === "results") inside = body = globalThis.atlasDerivedResults.create({view,call,message,copy,copyAddress,resultId,markArrival,showAddressError});
  else if (projectTab === "anchors" && globalThis.atlasAnchors) inside = body = globalThis.atlasAnchors.create({view,call,message,copy:copyAddress,markArrival,showAddressError});
  else if (projectTab === "jobs" && globalThis.atlasJobs) {
    const running = $("#jobs"); inside = running?.dataset.project === p.id ? running : globalThis.atlasJobs.create({view, call, message, arrival:new URLSearchParams(globalThis.location?.search || "").get("run"), openFile:id => { const file = view.files.find(f => f.id === id); if (file) { projectTab = "files"; showDocument(file); } }});
    inside.id = "jobs"; inside.dataset.project = p.id;
  } else projectTab = "files";
  const tabs = make("div", {class:"h-tabs", role:"tablist", "aria-label":say("Vistas del proyecto", "Project views")}, [["files", say("Archivos", "Files")], ["jobs", say("Encargos", "Jobs")], ["results", say("Resultados", "Results")], ["anchors", globalThis.atlasAnchors?.tab || "Anclas"]].map(([key, label]) => {
    const tab = button(label, () => { projectTab = key; openDocument?.element.close?.(); openDocument = null; drawCentre(view); });
    tab.setAttribute("role", "tab"); tab.setAttribute("aria-selected", String(projectTab === key)); tab.dataset.tab = key; return tab;
  }));
  const document_ = projectTab === "files" && openDocument?.projectId === p.id ? openDocument.element : null;
  centre.replaceChildren(titleBar(view), ...(document_ ? [document_] : [tabs, ...(projectTab === "files" ? filesPane(view).filter(Boolean) : [body ? make("div", {class:"h-rueda reading"}, inside) : inside])]));
  const now = centre.querySelector?.("#files"); if (now) now.scrollTop = at;
  const near = $(".related-shortcut"); if (!near && $("#" + inspectorPane + "-related")) mountRelated();
  return projectTab === "jobs" ? inside : null;
}
function titleBar(view) {
  const p = view.project, name = node("h2", p.name);
  const title = make("section", {class:"h-herr project-title", id:"project-title", tabindex:"-1", "data-hoard-thing":familyUri("project", p.id), "data-hoard-title":p.name}, make("div", {class:"project-heading"}, name),
    p.goal ? node("p", p.goal) : null, p.state === "archived" ? node("span", say("Archivado", "Archived"), "h-ins") : null, make("span", {class:"h-crece"}),
    make("button", {class:"h-btn h-btn-0 only-narrow", type:"button", onclick:() => { choosePane("project"); showPanel("inspector"); }}, say("Detalle", "Detail")), button(say("Subir archivos", "Upload files"), pickUploads, projectTab === "files" && !openDocument ? "h-btn h-btn-1" : "h-btn"));
  return title;
}
/** Everything about the project itself, by what it is for. */
function drawProjectPane(view) {
  const host = $("#inspector-project"); if (!host) return;
  const p = view.project, open = openSummaries(host), at = host.scrollTop, focus = captureProjectEditorFocus();
  projectEditorElement = null;
  const group = (label, id, ...blocks) => make("section", {class:"group", id}, node("h3", label), ...blocks);
  const edit = button(projectEditorOpen ? say("Cerrar edición", "Close editing") : say("Editar proyecto", "Edit project"), () => {
    projectEditorOpen = !projectEditorOpen;
    if (projectEditorOpen && !projectEditorElement) { projectEditorElement = projectEditorPanel(p); head.querySelector("hoard-proposal").before(projectEditorElement); }
    if (projectEditorElement) projectEditorElement.hidden = !projectEditorOpen;
    edit.textContent = projectEditorOpen ? say("Cerrar edición", "Close editing") : say("Editar proyecto", "Edit project"); edit.setAttribute("aria-expanded", String(projectEditorOpen));
    if (projectEditorOpen) $("#project-edit-name")?.focus();
  }, "h-btn"); edit.id = "edit-project"; edit.setAttribute("aria-expanded", String(projectEditorOpen));
  const facts = node("dl", undefined, "facts");
  for (const [label, value, cls] of [[say("Responsable", "Owner"), appName(p.owner)], [say("Participan", "Members"), p.members.map(appName).join(", ")], [say("Carpeta", "Folder"), area === "shared" ? p.shared_path : p.hoard_paths[area], "path"]]) facts.append(node("dt", label), node("dd", value, cls));
  const head = make("section", {class:"group", id:"project-tools"}, facts, make("div", {class:"file-actions", id:"project-actions"}, edit, button(say("Copiar ruta", "Copy path"), () => copy(area === "shared" ? p.shared_path : p.hoard_paths[area]), "h-btn h-btn-0 h-btn-s"), button(familyWords().copy, () => copyAddress(familyUri("project", p.id)), "h-btn h-btn-0 h-btn-s")),
    make("hoard-proposal", {uri:familyUri("project", p.id), brief:true}));
  if (projectEditorOpen) { projectEditorElement = projectEditorPanel(p); head.querySelector("hoard-proposal").before(projectEditorElement); }
  const review = group(say("Por revisar", "To review"), "project-review"), share = group(say("Preparar y enlazar", "Prepare and link"), "project-share", referencePanel(view)), bring = group(say("Traer archivos", "Bring files in"), "project-bring");
  host.replaceChildren(head, review, bring, share);
  const tools = globalThis.atlasExternalReferences.create({view, call, copy, refresh:refreshInPlace});
  const parts = tools.parts || {};
  bring.append(...[parts.upload].filter(Boolean), fileRegistrationPanel(view), ...[parts.discovery].filter(Boolean), tools);
  share.append(...[parts.links, parts.memory, parts.cards].filter(Boolean));
  restoreProjectEditorFocus(focus); reopen(host, open); host.scrollTop = at;
}
function render(view, resultId) {
  if (addressFile?.project_id === view.project.id && !view.files.some(file => file.id === addressFile.id)) view = {...view, files:[...view.files, addressFile]};
  activeView = view;
  if (openDocument && openDocument.projectId !== view.project.id) { openDocument.element.close?.(); openDocument = null; }
  const main = $("#main");
  if (!$("#centre")?.isConnected) {
    const tab = (id, label) => { const b = button(label, () => choosePane(id)); b.id = "pane-" + id; return b; };
    main.replaceChildren(make("section", {class:"h-centro", id:"centre"}), make("aside", {class:"h-inspector h-panel", id:"inspector", "aria-label":say("Detalle", "Detail")},
      make("div", {class:"h-panel-cab"}, make("button", {class:"h-btn h-btn-0 only-narrow", type:"button", onclick:() => showPanel(null)}, icon("back"), say("Volver", "Back")), make("div", {class:"h-seg", role:"group", "aria-label":say("Detalle de", "Detail of")}, tab("file", say("Archivo", "File")), tab("project", say("Proyecto", "Project")))),
      make("div", {class:"h-rueda pane", id:"inspector-file", hidden:true}), make("div", {class:"h-rueda pane", id:"inspector-project"})));
  }
  drawCentre(view, resultId);
  drawProjectPane(view);
  if (fileDetails) { if (fileDetails.projectId === view.project.id) { fileDetails.view = view; if (!view.files.some(f => f.id === fileDetails.file.id)) fileDetails = null; } else fileDetails = null; }
  const pane = inspectorPane; drawFilePane();
  choosePane(fileDetails ? pane : "project");
  const total = view.files.reduce((sum, f) => sum + (f.size || 0), 0);
  $("#tally").textContent = view.files.length === 1 ? say("1 archivo, ", "1 file, ") + size(total) : say(`${view.files.length} archivos, `, `${view.files.length} files, `) + size(total);
  jobsRunning(view.project.id);
}
async function jobsRunning(id) {
  try {
    const {runs} = await call("runs", {project_id:id});
    if (id !== selected) return;
    const busy = runs.filter(r => r.work?.state === "running"), el = $("#working");
    el.className = busy.length ? "h-carga" : ""; el.textContent = busy.length ? busy[0].name : "";
    const waiting = runs.filter(r => r.done < r.total).length, tab = $('[data-tab="jobs"]');
    if (tab) { tab.querySelector?.("small")?.remove(); if (waiting) tab.append(node("small", String(waiting))); }
  } catch { /* the count is a hint */ }
}
async function refresh() {try{const status=await api("/api/status");projects=status.projects;$("#disk-root").textContent=status.root;projectNavigation();if(await openAddress())return;if(projects.length&&!selected)selected=projects[0].id;if(selected){projectNavigation();await showProject();}}catch(e){message("No se pudo leer el disco compartido. "+e.message,true);}}
$("#new-project").addEventListener("click",()=>{$("#create-panel").hidden=false;$("#create-form input").focus();});$("#cancel-create").addEventListener("click",()=>{$("#create-panel").hidden=true;});
$("#create-form").addEventListener("input",e=>{delete e.currentTarget.dataset.requestId;});
$("#create-form").addEventListener("submit",async e=>{e.preventDefault();const form=e.currentTarget,submit=form.querySelector('[type="submit"]');submit.disabled=true;try{const values=Object.fromEntries(new FormData(form));const members=[...new Set([values.owner.trim().toLowerCase(),...values.members.split(",").map(s=>s.trim().toLowerCase()).filter(Boolean)])];form.dataset.requestId ||= crypto.randomUUID();const result=await call("project_create",{name:values.name,owner:values.owner.trim().toLowerCase(),members,sphere:values.sphere,goal:values.goal,request_id:form.dataset.requestId});selected=result.project.id;area="shared";projectEditorOpen=false;$("#create-panel").hidden=true;form.reset();delete form.dataset.requestId;message(say("Proyecto creado","Project created"));await refresh();}catch(err){message(err.message,true);}finally{submit.disabled=false;}});
// --- Family assistant contract: real context of the open view and in-place refresh ---
const CREATE_DEFAULTS = {name: "", owner: "faustus", members: "", sphere: "personal", goal: ""};
function captureFileDraft() {const panel=$("#file-panel");if(!panel||panel.hidden)return null;const field=document.activeElement;return {projectId:panel.dataset.projectId,area:panel.dataset.area,focused:panel.contains(field)?field.name:null,start:field?.selectionStart,end:field?.selectionEnd};}
function restoreFileDraft(draft) {if(!draft)return;const panel=$("#file-panel");if(!panel||panel.dataset.projectId!==draft.projectId||panel.dataset.area!==draft.area)return;const field=draft.focused&&panel.querySelector(`[name="${draft.focused}"]`);if(field){field.focus();try{field.setSelectionRange(draft.start,draft.end);}catch(e){}}}
async function refreshInPlace() {
  invalidateReferences();
  const requestedId=selected,generation=loadGeneration;
  try {
    const status = await api("/api/status");
    if(generation!==loadGeneration||selected!==requestedId)return false;
    projects = status.projects; $("#disk-root").textContent = status.root; projectNavigation();
    if (!requestedId) return;
    const view = await call("project", {project_id: requestedId});
    if (generation !== loadGeneration || selected !== requestedId) return;
    if (area !== "shared" && !view.project.members.includes(area)) area = "shared";
    const draft = captureFileDraft();
    activeProject = view.project; render(view); restoreFileDraft(draft);
    return true;
  } catch (e) { /* keep the current view; the next turn refreshes again */ return false; }
}
function createFormSnapshot() {
  const panel = $("#create-panel"); if (!panel || panel.hidden) return null;
  const values = Object.fromEntries(new FormData($("#create-form")));
  return {form: "project_create", mode: "create", fields: globalThis.atlasCopilotContext.changedFields(CREATE_DEFAULTS, values)};
}
function fileFormSnapshot() {
  const panel = $("#file-panel"), draft=fileDrafts.get(JSON.stringify([selected,area]));if(!panel||panel.hidden||!draft)return null;
  return {form:"file_register",mode:"create",project_id:selected,area,fields:globalThis.atlasCopilotContext.changedFields({relative_path:"",title:""},draft.values),saving:draft.saving,...(draft.receipt?{confirmed:{id:draft.receipt.id,title:draft.receipt.title,relative_path:draft.receipt.relative_path,app:draft.receipt.app}}:{})};
}
function projectFormSnapshot() {
  const draft=projectDrafts.get(selected);if(!projectEditorOpen||!projectEditorElement?.isConnected||projectEditorElement.hidden||!draft||!Object.keys(draft.patch).length)return null;
  return {form:"project_update",mode:"edit",project_id:selected,fields:draft.patch};
}
async function copilotContext() {
  const CC = globalThis.atlasCopilotContext;
  try {
    // Everything mutable is captured before the first await: navigating while the fetch is pending must not mix two views.
    const openId = selected, openArea = area, openTab = projectTab;
    const openProjectFilters = {...projectFilters};
    const openFileDetails = openTab === "files" && fileDetails?.projectId === openId ? {object_id:fileDetails.file.id,displayed_revision:fileDetails.file.revision,displayed_exists:fileDetails.file.exists,metadata_source:fileDetails.checked?"last_explicit_refresh":"registered",updating:fileDetails.busy,error:fileDetails.error} : null;
    const openSearch = searchState.result && {query:searchState.result.query,area:searchState.result.area,availability:searchState.result.availability,total:searchState.result.total};
    const editor = CC.editorContext(window);
    let view = null;
    if (openId) { try { view = await call("project", {project_id: openId}); } catch (e) { view = null; } }
    const prefix = openArea === "shared" ? "shared/" : `hoards/${openArea}/`;
    const files = view && Array.isArray(view.files) ? view.files.filter(f => (f.relative_path || "").startsWith(prefix) || (openTab === "files" && f.external) || f.id===openFileDetails?.object_id) : [];
    const context = CC.buildContext({view, area: openArea, files, editor});
    context.view.project_tab = openTab;
    context.view.project_filters = openProjectFilters;
    if(openFileDetails)context.view.file_details=openFileDetails;
    if (openSearch && openTab === "files") context.view.search = openSearch;
    return context;
  } catch (e) { return {active_objects: [], view: {page: "home"}}; }
}
if (typeof window !== "undefined" && globalThis.atlasCopilotContext) {
  window.addEventListener("atlas:context-request", e => {
    for (const snapshot of [createFormSnapshot(), fileFormSnapshot(), projectFormSnapshot(), referenceFormSnapshot(), globalThis.atlasExternalReferences.snapshot()]) if (snapshot) e.detail.provide(snapshot);
  });
  const scheduleRefresh = globalThis.atlasCopilotContext.debounced(refreshInPlace, 250);
  window.addEventListener("hoard:copilot-turn-end", scheduleRefresh);
  window.hoardCopilot = {context: copilotContext, onTurnEnd: scheduleRefresh};
}
const goTo = file => { if (file.project_id === selected && activeView?.files.some(f => f.id === file.id)) openFileDetails(activeView.files.find(f => f.id === file.id), activeView); else location.assign("/?file=" + encodeURIComponent(file.id)); };
const theFile = things => things.length === 1 && things[0].app === "atlas" && things[0].kind === "file" ? activeView?.files.find(f => f.id === things[0].id) : null;
const inPane = (selector) => () => { choosePane("project"); showPanel(globalThis.matchMedia?.("(max-width:760px)").matches ? "inspector" : null); const el = $(selector); if (!el) return; if (el.localName === "details") el.open = true; el.scrollIntoView({block:"start"}); el.querySelector("input,select,textarea,button")?.focus({preventScroll:true}); };
if (typeof window !== "undefined") {
  const file = things => Boolean(theFile(things)?.exists), none = things => !things.some(t => t.kind !== "project"), here = things => none(things) && Boolean(activeProject);
  const go = tab => () => { projectTab = tab; openDocument = null; drawCentre(activeView); };
  const act = (id, es, en, sign, when_, run, extra = {}) => ({id, title:{es, en}, icon:sign, when:when_, run, ...extra});
  window.hoardGestures = Object.assign(window.hoardGestures || {}, {
    ctrlK:true,
    selection:() => activeView ? chosenThings(activeView) : [],
    open:thing => { if (thing.kind === "file") { goTo({id:thing.id, project_id:activeView?.files.some(f => f.id === thing.id) ? selected : null}); return true; } if (thing.kind === "project") { choose(thing.id); return true; } return false; },
    actions:[
      act("open-here", "Abrir", "Open", "open", file, t => showDocument(theFile(t)), {keys:"Intro"}),
      act("job", "Nuevo encargo desde aquí", "New job from here", "play", file, t => startJob(theFile(t)), {keywords:"receta pasos automático recipe steps"}),
      act("path", "Copiar ruta", "Copy path", "copy", t => Boolean(theFile(t)), t => copy(theFile(t).path)),
      act("mark", "Marcar un sitio exacto", "Anchor an exact place", "note", file, t => { globalThis.atlasAnchors.focus(selected, theFile(t).id, null); go("anchors")(); }, {keywords:"ancla anchor cita"}),
      act("upload", "Subir archivos", "Upload files", "plus", here, pickUploads),
      act("new-project", "Nuevo proyecto", "New project", "plus", none, () => $("#new-project").click()),
      act("register", "Registrar un archivo del disco", "Register a file on the disk", "plus", here, () => { inPane("#file-registration")(); const b = $("#file-registration .file-header button"); if (b?.getAttribute("aria-expanded") === "false") b.click(); }),
      act("batch", "Registrar una carpeta", "Register a folder", "plus", here, inPane("#project-discovery")),
      act("external", "Añadir una referencia externa", "Add an external reference", "open", here, inPane("#project-external"), {keywords:"fuera disco link"}),
      act("jobs", "Ver los encargos", "See the jobs", "play", here, go("jobs")), act("results", "Ver los resultados reutilizables", "See the reusable results", "ok", here, go("results")), act("anchors", "Ver las anclas", "See the anchors", "note", here, go("anchors")),
      act("review", "Ver lo pendiente del proyecto", "See what needs review", "ok", here, inPane("#project-review details")),
      act("references", "Preparar referencias para otra app", "Prepare references for another app", "copy", here, inPane(".context-references"), {keywords:"zip json conjunto set"}),
      act("family", "Buscar en la familia", "Search across the family", "search", here, inPane("#atlas-family-links")),
      act("edit", "Editar el proyecto", "Edit the project", "note", here, () => { inPane("#project-tools")(); if (!projectEditorOpen) $("#edit-project").click(); }),
      act("pin", "Fijar o soltar el proyecto", "Pin or unpin the project", "ok", here, () => $("#project-pin")?.click()),
      act("catalogue", "Buscar archivos en todos los proyectos", "Find files across projects", "search", none, () => { showPanel(globalThis.matchMedia("(max-width:760px)").matches ? "lateral" : null); globalThis.atlasExternalReferences.focusCatalogue(); }),
      act("shade", "Cambiar entre claro y oscuro", "Switch between light and dark", "moon", none, () => globalThis.atlasLook.shade()),
    ],
  });
  const provide = () => {
    window.hoardGestures.provide("atlas-files", async text => text.trim().length < 2 ? [] : (await call("catalogue_search", {query:text.trim()})).files.slice(0, 8).map(f =>
      ({group:{es:"Archivos", en:"Files"}, title:f.title, detail:f.project, icon:kindOf(f), always:true, run:() => goTo(f)})));
    window.hoardGestures.provide("atlas-projects", async text => projects.filter(p => plain(p.name + " " + p.goal).includes(plain(text))).slice(0, 6).map(p =>
      ({group:{es:"Proyectos", en:"Projects"}, title:p.name, detail:p.goal, icon:"open", always:true, run:() => choose(p.id)})));
  };
  if (window.hoardGestures.provide) provide(); else document.addEventListener?.("hoard-gestures", provide, {once:true});
  document.addEventListener?.("hoard-converted", () => refreshInPlace());
  document.addEventListener?.("hoard-look", event => { const f = activeView?.files.find(x => fileKey(x) === event.detail?.uri); if (f && fileDetails?.file.id !== f.id) selectFile(f, activeView, false); });
  $("#find")?.addEventListener("click", () => window.hoardGestures.palette?.({things:[]}));
  $("#shade")?.addEventListener("click", () => globalThis.atlasLook.shade());
  $("#open-projects")?.addEventListener("click", () => showPanel($("#shell").dataset.ve === "lateral" ? null : "lateral"));
  $("#disk-root")?.addEventListener("click", event => copy(event.currentTarget.textContent));
  // Files from the desktop go to the open project.
  const desktop = event => [...event.dataTransfer?.types || []].includes("Files");
  window.addEventListener?.("dragover", event => { if (desktop(event) && activeProject) event.preventDefault(); });
  window.addEventListener?.("drop", event => { const input = $("#upload-files"); if (event.defaultPrevented || !desktop(event) || !input || !event.dataTransfer.files.length) return; event.preventDefault(); input.files = event.dataTransfer.files; input.form.requestSubmit(); });
}
familyLinks();
refresh();
