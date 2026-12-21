"use strict";
// A file opened in the middle of the page: read and written on paper, a table by its cells, anything else at its size.
// What an app proposes to change shows in its place, to keep or discard there.
(function (root) {
  const {say, make, icon, extension} = root.atlasLook;
  const TEXT = new Set("txt md markdown srt vtt csv tsv json css js ts py html htm svg geojson ics vcf url".split(" "));
  const editable = file => file.exists && TEXT.has(extension(file));
  const uriOf = file => "hoard://atlas/file/" + encodeURIComponent(file.id);

  /** Markdown as a page: headings, lists, quotes, tables of the plain kind, bold, italics, code and links. */
  function page(text) {
    const out = document.createDocumentFragment();
    const inline = (target, value) => {
      const pattern = /\*\*(.+?)\*\*|(?<![\w*])\*([^*\n]+)\*(?!\w)|_([^_\n]+)_(?!\w)|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)/g;
      let at = 0;
      for (const m of value.matchAll(pattern)) {
        target.append(value.slice(at, m.index));
        if (m[1]) target.append(make("strong", {}, m[1]));
        else if (m[2] || m[3]) target.append(make("em", {}, m[2] || m[3]));
        else if (m[4]) target.append(make("code", {}, m[4]));
        else target.append(/^(https?|hoard):/.test(m[6]) ? make("a", {href:m[6], target:"_blank", rel:"noopener"}, m[5]) : m[5]);
        at = m.index + m[0].length;
      }
      target.append(value.slice(at));
      return target;
    };
    const lines = text.split("\n");
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      if (!line.trim()) continue;
      const head = /^(#{1,4})\s+(.*)/.exec(line);
      if (head) { out.append(inline(make("h" + Math.min(4, head[1].length + 1)), head[2])); continue; }
      if (/^```/.test(line)) { const body = []; while (++i < lines.length && !/^```/.test(lines[i])) body.push(lines[i]); out.append(make("pre", {}, body.join("\n"))); continue; }
      if (/^\s*([-*]|\d+[.)])\s+/.test(line)) {
        const list = make(/^\s*\d/.test(line) ? "ol" : "ul");
        for (; i < lines.length && /^\s*([-*]|\d+[.)])\s+/.test(lines[i]); i += 1) {
          const item = lines[i].replace(/^\s*([-*]|\d+[.)])\s+/, ""), box = /^\[([ xX])\]\s+/.exec(item);
          const row = inline(make("li"), box ? item.slice(box[0].length) : item);
          if (box) { row.className = "task"; row.prepend(make("input", {type:"checkbox", class:"h-cas", checked:box[1] !== " ", disabled:true})); }
          list.append(row);
        }
        i -= 1; out.append(list); continue;
      }
      if (/^\|.*\|\s*$/.test(line)) {
        const cells = row => row.trim().slice(1, -1).split("|").map(c => c.trim()), table = make("table"), body = make("tbody");
        table.append(make("thead", {}, make("tr", {}, cells(line).map(c => inline(make("th"), c)))), body);
        if (/^\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) i += 1;
        while (/^\|.*\|\s*$/.test(lines[i + 1] || "")) body.append(make("tr", {}, cells(lines[i += 1]).map(c => inline(make("td"), c))));
        out.append(table); continue;
      }
      if (/^>\s?/.test(line)) { const said = [line.replace(/^>\s?/, "")]; while (/^>\s?/.test(lines[i + 1] || "")) said.push(lines[i += 1].replace(/^>\s?/, "")); out.append(inline(make("blockquote"), said.join(" "))); continue; }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { out.append(make("hr")); continue; }
      const body = [line]; while ((lines[i + 1] || "").trim() && !/^(#{1,4}\s|\s*([-*]|\d+[.)])\s|>|```|\|)/.test(lines[i + 1])) body.push(lines[i += 1]);
      out.append(inline(make("p"), body.join(" ")));
    }
    return out;
  }

  /** The view of a file. `back()` returns to the list; `changed(file)` tells the page that the file has a new revision. */
  function open(file, {call, back, changed, message}) {
    const uri = uriOf(file), view = make("section", {class:"document", "aria-label":file.title, "data-hoard-thing":uri, "data-hoard-title":file.title});
    const actions = make("div", {class:"document-actions"});
    const bar = make("div", {class:"h-herr"}, make("button", {class:"h-btn h-btn-0", type:"button", onclick:back}, icon("back"), say("Archivos", "Files")), make("b", {class:"h-crece h-corta"}, file.title), actions);
    const ground = make("div", {class:"h-rueda ground"});
    view.append(bar, ground);
    const button = (label, run, cls = "") => make("button", {class:"h-btn " + cls, type:"button", onclick:run}, label);
    let store = null, stopWatching = null, shown = null;

    const waiting = path => (store?.pending || []).filter(c => c.uri === uri && (c.path === path || c.path.startsWith(path + "/")));
    const restore = async previous => {
      try { await call("file_write", {file_id:file.id, text:previous}); changed(); await load(); message(say("Vuelve a estar como antes", "Back to how it was")); }
      catch (error) { message(error.message, true); }
    };

    function reading() {
      const text = shown.text, marks = waiting("text");
      actions.replaceChildren(...(shown.read_only ? [make("span", {class:"h-ins"}, say("Solo lectura", "Read only"))] : [button(say("Editar", "Edit"), writing)]));
      const sheet = make("article", {class:"h-hoja sheet"});
      if (marks.length) {
        const own = make("hoard-proposal-text", {uri, path:"text", text});
        sheet.append(own); sheet.classList.add("plain");
      } else if (["md", "markdown"].includes(extension(file))) sheet.append(page(text));
      else { sheet.classList.add("plain"); sheet.append(make("div", {class:"raw"}, text)); }
      ground.replaceChildren(sheet);
    }

    function writing() {
      const before = shown.text, area = make("textarea", {class:"writing", "aria-label":say("Texto", "Text"), spellcheck:"true"});
      area.value = before;
      const fit = () => { area.style.height = "auto"; area.style.height = area.scrollHeight + 4 + "px"; };
      const save = button(say("Guardar", "Save"), async () => {
        save.disabled = true;
        try {
          const done = await call("file_write", {file_id:file.id, text:area.value});
          changed(done.file); await load();
          message(say("Guardado", "Saved"), false, done.changed ? [[say("Deshacer", "Undo"), () => restore(before)]] : []);
        } catch (error) { message(error.message, true); save.disabled = false; }
      }, "h-btn-1");
      save.append(make("kbd", {class:"h-tecl"}, "Ctrl S"));
      actions.replaceChildren(button(say("Descartar", "Discard"), () => reading()), save);
      area.addEventListener("input", fit);
      area.addEventListener("keydown", event => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") { event.preventDefault(); save.click(); }
        if (event.key === "Escape" && area.value === before) reading();
      });
      ground.replaceChildren(make("article", {class:"h-hoja sheet plain"}, area));
      fit(); area.focus({preventScroll:true}); area.setSelectionRange(0, 0);
    }

    function table() {
      const {columns, rows} = shown.table;
      const numeric = columns.filter(name => rows.some(r => r.cells[name]) && rows.every(r => !r.cells[name] || /^[-+(]?[\d.,\s]+\)?\s?[%€$]?$/.test(r.cells[name])));
      const edit = async edits => {
        const before = shown.text;
        try { const done = await call("table_edit", {file_id:file.id, ...edits}); changed(done.file); await load(); message(say("Guardado", "Saved"), false, [[say("Deshacer", "Undo"), () => restore(before)]]); return true; }
        catch (error) { message(error.message, true); return false; }
      };
      const cell = (row, name) => {
        const path = `rows/${encode(row.id)}/cells/${encode(name)}`;
        const td = make("td", {class:numeric.includes(name) ? "h-num" : "", tabindex:"-1", "data-proposal-path":path}, row.cells[name]);
        const start = () => {
          if (shown.read_only || td.querySelector("input")) return;
          const input = make("input", {class:"h-campo", "aria-label":`${row.id}, ${name}`}); input.value = row.cells[name];
          let closed = false;
          const end = async keep => { if (closed) return; closed = true; if (keep && input.value !== row.cells[name]) { if (await edit({set:[{row:row.id, column:name, value:input.value}]})) return; } td.replaceChildren(row.cells[name]); td.focus(); };
          input.addEventListener("keydown", event => { event.stopPropagation(); if (event.key === "Enter") end(true); if (event.key === "Escape") end(false); });
          input.addEventListener("blur", () => end(true));
          td.replaceChildren(input); input.focus(); input.select();
        };
        td.addEventListener("dblclick", start);
        td.addEventListener("keydown", event => { if (event.target === td && (event.key === "Enter" || event.key === "F2")) { event.preventDefault(); start(); } });
        return td;
      };
      const tbody = make("tbody", {}, rows.map(row => make("tr", {"data-proposal-path":`rows/${encode(row.id)}`}, columns.map(name => cell(row, name)))));
      tbody.addEventListener("keydown", event => {
        const td = event.target.closest("td"), move = {ArrowUp:[-1, 0], ArrowDown:[1, 0], ArrowLeft:[0, -1], ArrowRight:[0, 1]}[event.key];
        if (!td || !move || event.target !== td) return;
        const next = tbody.rows[td.parentElement.rowIndex - 1 + move[0]]?.cells[td.cellIndex + move[1]];
        if (next) { event.preventDefault(); next.focus(); }
      });
      const first = tbody.querySelector("td"); if (first) first.tabIndex = 0;
      const head = make("thead", {}, make("tr", {}, columns.map(name => make("th", {class:numeric.includes(name) ? "h-num" : ""}, name))));
      const grid = make("div", {class:"grid", "data-proposal-path":"rows", "data-scroll-x":""}, make("table", {class:"h-tabla"}, head, tbody));
      actions.replaceChildren(make("span", {class:"muted"}, say(`${rows.length} filas`, `${rows.length} rows`)), ...(shown.read_only ? [make("span", {class:"h-ins"}, say("Solo lectura", "Read only"))] : [
        button(say("Añadir fila", "Add row"), async () => {
          const cells = Object.fromEntries(columns.map(name => [name, ""])); cells[columns[0]] = say("Nueva fila", "New row");
          if (await edit({add:[{cells}]})) { const last = ground.querySelector("tbody tr:last-child td"); last?.focus(); last?.scrollIntoView({block:"nearest"}); }
        }),
        button(say("Quitar fila", "Remove row"), () => { const row = document.activeElement?.closest?.("tbody tr") || tbody.last; if (!row) { message(say("Elige una celda de la fila", "Choose a cell of the row")); return; } edit({remove:[rows[row.rowIndex - 1].id]}); })]));
      tbody.addEventListener("focusin", event => { tbody.last = event.target.closest("tr"); });
      ground.replaceChildren(grid);
      stopWatching = root.hoardProposals?.watch(grid, {uri});
    }
    const encode = part => String(part).replaceAll("%", "%25").replaceAll("/", "%2F");

    async function load() {
      stopWatching?.disconnect(); stopWatching = null;
      if (!editable(file)) { ground.classList.add("whole"); ground.replaceChildren(make("hoard-preview", {uri})); return; }
      shown = await call("file_text", {file_id:file.id});
      if (shown.table) table(); else reading();
    }
    const paint = () => { if (shown && !shown.table && !ground.querySelector("textarea")) reading(); };
    let known = "";
    const off = root.hoardProposals ? (store = root.hoardProposals.store(uri), store.subscribe(() => { const now = waiting("text").map(c => c.id).join(); if (now !== known) { known = now; paint(); } })) : null;
    const reread = event => { if (event.detail?.uri === uri || event.detail?.uri === undefined) { changed(); load().catch(error => message(error.message, true)); } };
    document.addEventListener("hoard-proposal-applied", reread);
    view.close = () => { off?.(); stopWatching?.disconnect(); document.removeEventListener("hoard-proposal-applied", reread); };
    load().catch(error => ground.replaceChildren(make("div", {class:"h-vacio"}, make("b", {}, say("No se puede leer aquí", "It cannot be read here")), error.message)));
    return view;
  }
  root.atlasDocuments = {open, editable, page};
})(typeof globalThis !== "undefined" ? globalThis : this);
