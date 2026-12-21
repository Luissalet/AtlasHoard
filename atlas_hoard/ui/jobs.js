"use strict";
// Jobs and recipes: a chain of steps that starts from some files. What the family can make does itself; the rest waits for a person.
(function (root) {
  const {say, make, icon, when, kindOf} = root.atlasLook;
  const CHECK = {extension:["formato", "format"], min_bytes:["tamaño mínimo", "minimum size"], columns:["columnas", "columns"], min_rows:["filas", "rows"], contains:["texto esperado", "expected text"]};
  const problems = list => list.map(p => {
    const [es, en] = CHECK[p.check] || [p.check, p.check], expected = [].concat(p.expected ?? []).join(", "), found = [].concat(p.found ?? []).join(", ");
    return `${say(es, en)}: ${say("se esperaba", "expected")} ${expected}` + (found ? `, ${say("hay", "found")} ${found}` : "");
  }).join(". ");
  const STATE = {
    done:["Hecho", "Done", "h-ins-ok"], changed:["Hecho y retocado", "Done and edited", "h-ins-ok"], ready:["Te toca", "Your turn", "h-ins-on"], waiting:["Después", "Later", ""], failed:["No pasa la comprobación", "Fails its checks", "h-ins-x"],
    stale:["Cambió una entrada", "An input changed", "h-ins-on"], missing:["No está el resultado", "The output is missing", "h-ins-x"],
  };
  const button = (label, run, cls = "", props = {}) => make("button", {class:"h-btn " + cls, type:"button", onclick:run, ...props}, label);
  const TO = {deck:["una presentación", "a presentation"], audio:["un audio", "audio"], text:["un texto", "text"], document:["un documento", "a document"], table:["una tabla", "a table"], image:["una imagen", "an image"], video:["un vídeo", "a video"], mesh:["una pieza 3D", "a 3D model"],
    page:["una página", "a page"], quote:["un pasaje", "a passage"], card:["tarjetas de estudio", "study cards"], task:["tareas", "tasks"], deadline:["plazos", "deadlines"], data:["datos", "data"]};
  const phrase = option => (option.does && (say(option.does.es, option.does.en))) || say(...(TO[option.to.split("/")[0]] || [option.to, option.to]));

  function create({view, call, message, openFile, arrival}) {
    const project = view.project, panel = make("section", {class:"jobs", "aria-label":say("Encargos y recetas", "Jobs and recipes")});
    const files = view.files.filter(f => f.exists);
    let timer = 0, runs = [], recipes = [], chosen = arrival || "", building = null;
    const list = make("div", {class:"jobs-list"}), detail = make("div", {class:"jobs-detail"});
    panel.append(list, detail);
    const busy = run => run?.work?.state === "running";
    const names = Object.fromEntries(files.map(f => [f.id, f.title]));

    async function load(id = chosen) {
      const [a, b] = await Promise.all([call("runs", {project_id:project.id}), call("playbooks", {})]);
      if (!panel.isConnected && panel.parentNode === null && runs.length) return;
      runs = a.runs; recipes = b.playbooks;
      chosen = runs.some(r => r.id === id) || recipes.some(r => r.id === id) ? id : (runs[0]?.id || recipes[0]?.id || "");
      paint();
      if (runs.some(busy)) again();
    }
    const again = () => { clearTimeout(timer); timer = setTimeout(() => { if (panel.isConnected) load().catch(() => again()); }, 1500); };

    function paint() {
      const row = (item, title, after) => make("button", {class:"h-fila", type:"button", "aria-pressed":String(!building && item.id === chosen), onclick:() => { building = null; chosen = item.id; paint(); },
        ...(item.uri ? {"data-hoard-thing":item.uri, "data-hoard-type":"task", "data-hoard-title":title} : {})}, make("span", {class:"h-crece"}, title), after);
      const total = run => busy(run) ? make("span", {class:"h-carga"}, `${run.done} de ${run.total}`) : make("small", {}, run.done === run.total ? say("Terminado", "Finished") : `${run.done} ${say("de", "of")} ${run.total}`);
      list.replaceChildren(
        button(say("Nuevo encargo", "New job"), () => { building = {inputs:[], steps:[], name:""}; paint(); }, runs.length || recipes.length ? "" : "h-btn-1", {"aria-pressed":String(Boolean(building))}),
        ...(runs.length ? [make("h3", {}, say("Encargos", "Jobs")), ...runs.map(run => row(run, run.name, total(run)))] : []),
        ...(recipes.length ? [make("h3", {}, say("Recetas", "Recipes")), ...recipes.map(r => row(r, r.name, make("small", {}, say(`${r.steps.length} pasos`, `${r.steps.length} steps`))))] : []));
      const run = runs.find(r => r.id === chosen), recipe = recipes.find(r => r.id === chosen);
      if (building) builder(); else if (run) showRun(run); else if (recipe) showRecipe(recipe); else empty();
    }
    function empty() {
      detail.replaceChildren(make("div", {class:"h-vacio"}, make("b", {}, say("Ningún encargo en este proyecto", "No jobs in this project")), say("Encadena pasos a partir de un archivo: de unas notas a una presentación, de un guion a un audio.", "Chain steps from a file: from notes to a presentation, from a script to audio."),
        button(say("Crear receta con los resultados de este proyecto", "Create a recipe from this project's results"), learn)));
    }
    async function learn() {
      try { const made = await call("playbook_from_project", {project_id:project.id}); await load(made.playbook.id); }
      catch { message(say("Este proyecto todavía no tiene resultados registrados", "This project has no recorded results yet"), true); }
    }
    const heading = (title, badge, ...actions) => make("header", {class:"jobs-head"}, make("h2", {}, title), badge, make("span", {class:"h-crece"}), ...actions);
    const attempt = work => async event => {
      const pressed = event?.currentTarget; if (pressed) pressed.disabled = true;
      try { await work(); } catch (error) { message(error.message, true); } finally { if (pressed) pressed.disabled = false; }
    };

    async function showRun(entry) {
      let report;
      try { report = await call("run", {id:entry.id}); } catch (error) { detail.replaceChildren(make("div", {class:"h-vacio"}, make("b", {}, error.message))); return; }
      if (chosen !== entry.id || building) return;
      const run = report.run, work = run.work || {}, running = work.state === "running", next = run.steps.find(s => s.key === run.next);
      const self = run.steps.some(s => s.make), act = args => attempt(async () => { await call("run_work", {id:run.id, ...args}); await load(run.id); });
      const badge = running ? make("span", {class:"h-carga"}, say("Trabajando", "Working")) : work.state === "failed" ? make("span", {class:"h-ins h-ins-x"}, say("Parado", "Stopped"))
        : report.state === "finished" ? make("span", {class:"h-ins h-ins-ok"}, say("Terminado", "Finished")) : null;
      const follow = make("input", {type:"checkbox", class:"h-int", checked:Boolean(work.follow), "aria-label":say("Rehacerlo cuando cambie una entrada", "Do it again when an input changes"), onchange:event => act({follow:event.target.checked})()});
      const body = make("ol", {class:"steps"});
      for (const input of run.inputs) body.append(make("li", {class:"start"}, make("i", {class:"dot"}), icon(kindOf(input)), make("div", {}, fileLink(input), make("small", {}, input.label))));
      for (const step of run.steps) {
        const now = running && work.step === step.key, [es, en, cls] = STATE[step.state], mine = !step.make;
        const words = now ? make("span", {class:"h-carga"}, say("Haciéndolo", "Doing it")) : step.make && step.state === "ready" ? make("span", {class:"h-ins"}, say("Preparado", "Ready")) : make("span", {class:"h-ins " + cls}, say(es, en));
        const what = make("div", {class:"step"}, make("b", {}, step.title), step.result ? fileLink(step.result) : null, step.instructions ? make("p", {}, step.instructions) : null,
          step.problems.length ? make("p", {class:"h-error"}, problems(step.problems)) : null, work.error && work.step === step.key ? make("p", {class:"h-error", role:"alert"}, work.error) : null);
        if (step.key === run.next && !running) {
          const acts = make("div", {class:"step-actions"});
          if (step.make) acts.append(button(work.state === "failed" ? say("Reintentar", "Try again") : say("Hacerlo", "Do it"), act({}), "h-btn-1 h-btn-s"));
          acts.append(button(say("Copiar carpeta de salida", "Copy output folder"), () => navigator.clipboard.writeText(step.folder).then(() => message(say("Ruta copiada", "Path copied"))), "h-btn-s"),
            button(say("Comprobar la salida", "Check the output"), attempt(async () => { await call("run_step_done", {id:run.id, step:step.key}); await load(run.id); }), mine ? "h-btn-1 h-btn-s" : "h-btn-s"));
          const pick = make("select", {class:"h-sel", "aria-label":say("Usar un archivo del proyecto como resultado", "Use a project file as the output"), onchange:attempt(async () => { if (!pick.value) return; await call("run_step_done", {id:run.id, step:step.key, file_id:pick.value}); await load(run.id); })},
            make("option", {value:""}, say("Entregar un archivo del proyecto", "Hand in a project file")), files.map(f => make("option", {value:f.id}, f.title)));
          acts.append(pick); what.append(acts);
        }
        body.append(make("li", {"data-state":now ? "working" : step.state, ...(step.result ? {"data-hoard-thing":step.result.uri, "data-hoard-title":step.result.title} : {})}, make("i", {class:"dot"}), step.make ? icon("play") : icon("person"), what, words));
      }
      const stop = running ? button(say("Parar", "Stop"), act({stop:true})) : null;
      detail.replaceChildren(heading(run.name, badge, stop, button(say("Quitar de la lista", "Remove from the list"), attempt(async () => { await call("run_remove", {id:run.id}); await load(""); }), "h-btn-0")),
        run.goal ? make("p", {class:"goal"}, run.goal) : null, body,
        make("div", {class:"jobs-foot"}, self ? make("label", {}, follow, say("Rehacerlo cuando cambie una entrada", "Do it again when an input changes")) : null, make("span", {class:"muted"}, say("Empezado ", "Started ") + when(run.created).toLowerCase())));
      function fileLink(file) { return make("button", {class:"link", type:"button", onclick:() => openFile(file.file_id)}, file.title || names[file.file_id]); }
    }

    function showRecipe(recipe) {
      const choices = recipe.inputs.map(input => {
        const ext = input.checks?.extension, fit = files.filter(f => !ext || (f.relative_path || f.path || "").toLowerCase().endsWith(ext));
        const select = make("select", {class:"h-sel", required:true}, make("option", {value:""}, fit.length ? say("Elige un archivo", "Choose a file") : say(`Ningún archivo ${ext}`, `No ${ext} files`)), fit.map(f => make("option", {value:f.id}, f.title)));
        return [input, select];
      });
      const name = make("input", {class:"h-campo"}); name.value = recipe.name;
      const start = make("button", {class:"h-btn h-btn-1", type:"submit"}, say("Empezar", "Start"));
      const form = make("form", {class:"recipe-form", onsubmit:async event => {
        event.preventDefault(); start.disabled = true;
        try {
          const result = await call("playbook_start", {id:recipe.id, project_id:project.id, name:name.value.trim(), inputs:Object.fromEntries(choices.map(([input, select]) => [input.key, select.value]))});
          if (result.state === "input_rejected") message(`${result.label}: ${problems(result.problems)}`, true); else await load(result.run.id);
        } catch (error) { message(error.message, true); } finally { start.disabled = false; }
      }}, make("label", {class:"h-dato"}, make("span", {}, say("Nombre", "Name")), name), choices.map(([input, select]) => make("label", {class:"h-dato"}, make("span", {}, input.label), select)), make("div", {class:"h-pie"}, start));
      detail.replaceChildren(heading(recipe.name, null, button(say("Editar", "Edit"), () => {
        building = {id:recipe.id, name:recipe.name, goal:recipe.goal, inputs:recipe.inputs.map(i => ({...i})), steps:recipe.steps.map(s => ({...s}))}; paint();
      }), button(say("Borrar receta", "Delete recipe"), attempt(async () => { await call("playbook_remove", {id:recipe.id}); await load(""); message(say("Receta borrada", "Recipe deleted"), false, [[say("Deshacer", "Undo"), attempt(async () => { const back = await call("playbook_save", {...recipe, id:undefined}); await load(back.playbook.id); })]]); }), "h-btn-0")),
        recipe.goal ? make("p", {class:"goal"}, recipe.goal) : null,
        make("ol", {class:"steps"}, recipe.inputs.map(i => make("li", {class:"start"}, make("i", {class:"dot"}), icon("document"), make("div", {}, i.label))), recipe.steps.map(s => make("li", {}, make("i", {class:"dot"}), icon(s.make ? "play" : "person"), make("div", {class:"step"}, make("b", {}, s.title), s.instructions ? make("p", {}, s.instructions) : null), s.make?.app ? make("small", {}, s.make.app) : null))), form);
    }

    /** Write a recipe by choosing: a file to start from, and after each step what the family can make next or something for a person to do. */
    function builder() {
      const draft = building, name = make("input", {class:"h-campo", required:true, oninput:() => { draft.name = name.value; draft.named = true; }}); name.value = draft.name || "";
      const goal = make("input", {class:"h-campo", oninput:() => { draft.goal = goal.value; }}); goal.value = draft.goal || "";
      const chain = make("ol", {class:"steps"});
      draft.inputs.forEach((input, at) => chain.append(make("li", {class:"start"}, make("i", {class:"dot"}), icon("document"), make("div", {}, input.label), button(icon("close"), () => { draft.inputs.splice(at, 1); if (!at) draft.steps = []; paint(); }, "h-btn-0 h-btn-i", {"aria-label":say(`Quitar ${input.label}`, `Remove ${input.label}`)}))));
      draft.steps.forEach((step, at) => {
        const title = make("input", {class:"h-campo", "aria-label":say(`Paso ${at + 1}`, `Step ${at + 1}`), oninput:() => { step.title = title.value; }}); title.value = step.title;
        const how = step.make ? null : make("textarea", {class:"h-campo", rows:2, placeholder:say("Cómo se hace", "How to do it"), "aria-label":say("Cómo se hace", "How to do it"), oninput:() => { step.instructions = how.value; }}); if (how) how.value = step.instructions || "";
        chain.append(make("li", {}, make("i", {class:"dot"}), icon(step.make ? "play" : "person"), make("div", {class:"step"}, title, how), at === draft.steps.length - 1 ? button(icon("close"), () => { draft.steps.pop(); paint(); }, "h-btn-0 h-btn-i", {"aria-label":say("Quitar el paso", "Remove the step")}) : make("span")));
      });
      const add = make("li", {class:"add"}, make("i", {class:"dot"}));
      if (!draft.inputs.length) {
        const pick = make("select", {class:"h-sel", "aria-label":say("Archivo del que parte", "File it starts from")}, make("option", {value:""}, say("Elige el archivo del que parte", "Choose the file it starts from")), files.map(f => make("option", {value:f.id}, f.title)));
        pick.addEventListener("change", () => { const f = files.find(x => x.id === pick.value); draft.file = f.id; draft.inputs.push({label:f.title, checks:{}}); if (!draft.named) draft.name = f.title; paint(); });
        add.append(icon("plus"), pick);
      } else {
        const last = [...draft.steps].reverse().find(s => s.make), person = draft.steps.at(-1) && !draft.steps.at(-1).make;
        const options = make("div", {class:"options"}, make("span", {class:"muted"}, say("Preguntando a las apps", "Asking the apps")));
        add.append(icon("plus"), make("div", {class:"step"}, options, button(say("Lo hace una persona", "Someone does it"), () => { draft.steps.push({title:say("Revisar", "Review"), instructions:""}); paint(); }, "h-btn-s")));
        const query = last ? {from:last.make.to} : draft.file ? {file_id:draft.file} : null;
        (query ? call("step_options", query) : Promise.resolve({ok:true, options:[]})).then(found => {
          if (!options.isConnected && building !== draft) return;
          const rows = (found.options || []).filter((o, i, all) => all.findIndex(x => phrase(x) === phrase(o) && x.app === o.app) === i).slice(0, 14);
          options.replaceChildren(...(rows.length ? rows.map(option => make("button", {class:"h-fila", type:"button", onclick:() => {
            const words = phrase(option); draft.steps.push({title:words.charAt(0).toUpperCase() + words.slice(1), make:{to:option.to, route:option.route, app:option.app, does:option.does}}); paint();
          }}, make("span", {class:"h-crece"}, phrase(option)), make("small", {}, option.app + ({seconds:"", minutes:say(", minutos", ", minutes"), hours:say(", horas", ", hours")}[option.time] || "")))) :
            [make("span", {class:"muted"}, found.ok === false ? say("El Hub no contesta, así que solo se pueden añadir pasos para una persona.", "The Hub is not answering, so only steps for a person can be added.") : person ? say("El paso anterior lo hace una persona: el siguiente se decide con lo que entregue.", "The previous step is done by a person.") : say("Ninguna app sabe seguir desde aquí.", "No app can go on from here."))]));
        }, error => options.replaceChildren(make("span", {class:"h-error"}, error.message)));
      }
      chain.append(add);
      const save = async start => {
        if (!draft.name?.trim()) { name.focus(); return; }
        const {playbook} = await call("playbook_save", {...(draft.id ? {id:draft.id} : {}), project_id:project.id, name:draft.name.trim(), goal:draft.goal || "", inputs:draft.inputs.map(({key, label, checks}) => ({...(key ? {key} : {}), label, checks:checks || {}})),
          steps:draft.steps.map(({key, title, instructions, make:does, checks, output, uses}) => ({...(key ? {key} : {}), title, instructions:instructions || "", ...(does ? {make:does} : {}), ...(checks ? {checks} : {}), ...(output ? {output} : {}), ...(uses && key ? {uses} : {})}))});
        building = null;
        if (start && draft.file) { const result = await call("playbook_start", {id:playbook.id, project_id:project.id, name:playbook.name, inputs:{[playbook.inputs[0].key]:draft.file}}); await load(result.run?.id || playbook.id); } else await load(playbook.id);
      };
      const ready = draft.inputs.length && draft.steps.length;
      detail.replaceChildren(heading(draft.id ? say("Editar receta", "Edit recipe") : say("Nuevo encargo", "New job"), null), make("div", {class:"recipe-form"}, make("label", {class:"h-dato"}, make("span", {}, say("Nombre", "Name")), name), make("label", {class:"h-dato"}, make("span", {}, say("Para qué", "What for")), goal)), chain,
        make("div", {class:"jobs-foot"}, button(say("Descartar", "Discard"), () => { building = null; paint(); }, "h-btn-0"), button(say("Guardar receta", "Save recipe"), attempt(() => save(false)), "", {disabled:!ready}), draft.file ? button(say("Empezar", "Start"), attempt(() => save(true)), "h-btn-1", {disabled:!ready}) : null));
    }

    panel.start = file => { building = {inputs:[{label:file.title, checks:{}}], steps:[], name:file.title, file:file.id}; paint(); };
    load().catch(error => detail.replaceChildren(make("div", {class:"h-vacio"}, make("b", {}, error.message), button(say("Reintentar", "Retry"), () => load()))));
    return panel;
  }
  root.atlasJobs = {create};
})(typeof globalThis !== "undefined" ? globalThis : this);
