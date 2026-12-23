"use strict";
// Project-wide read-only inputs, backed by Atlas's existing file tools.
(function (root) {
  const drafts = new Map(), checks = new Map();
  let activePanel = null, activeDraft = null, activeReferenceProject = null;
  let focusCatalogue;
  const node = (tag, text, cls) => { const el=document.createElement(tag); if(text!==undefined)el.textContent=text; if(cls)el.className=cls; return el; };
  const defaults = project => ({source_path:"", title:"", app:project.owner});
  const english = () => document.documentElement?.lang?.startsWith("en") || globalThis.navigator?.language?.startsWith("en");
  const tr = (es, en) => english() ? en : es;
  const searchText = value => value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

  function copyAddressButton(address, status, label = tr("Copiar dirección", "Copy address")) {
    const button = node("button", label, "quiet");
    button.type = "button";
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(address);
        status.textContent = tr("Dirección copiada.", "Address copied.");
      } catch {
        status.textContent = tr("No se pudo copiar la dirección.", "Could not copy the address.");
      }
    });
    return button;
  }

  const discoveries = new Map();
  function fileDiscovery(project, call, refresh) {
    const state = discoveries.get(project.id) || {folder:"shared", paths:[], selected:new Set(), status:"", busy:false};
    discoveries.set(project.id, state);
    const section = node("section", undefined, "external-references");
    section.lang = tr("es", "en");
    const heading = node("h3", tr("Registrar archivos de una carpeta", "Register files from a folder"));
    const label = node("label", tr("Carpeta", "Folder"));
    const folder = node("select");
    const addFolder = (value, label) => {
      const option = node("option", label);
      option.value = value;
      folder.append(option);
    };
    addFolder("shared", tr("Compartida", "Shared"));
    for (const app of project.members) addFolder("hoards/" + app, app);
    folder.value = state.folder;
    label.append(folder);
    const scan = node("button", tr("Buscar archivos sin registrar", "Find unregistered files"));
    scan.type = "button";
    const add = node("button", tr("Registrar seleccionados", "Register selected files"));
    add.type = "button";
    const all = node("button", tr("Seleccionar todos", "Select all"), "quiet");
    all.type = "button";
    const actions = node("div", undefined, "reference-actions");
    actions.append(scan, all, add);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const list = node("ul", undefined, "reference-list");
    section.append(heading, label, actions, status, list);

    function show() {
      status.textContent = state.status;
      scan.disabled = folder.disabled = state.busy;
      all.hidden = add.hidden = state.paths.length === 0;
      all.disabled = state.busy;
      add.disabled = state.busy || state.selected.size === 0;
      section.setAttribute("aria-busy", String(state.busy));
      list.replaceChildren();
      for (const path of state.paths) {
        const row = node("li");
        const item = node("label", undefined, "derived-source");
        const checkbox = node("input");
        checkbox.type = "checkbox";
        checkbox.checked = state.selected.has(path);
        checkbox.disabled = state.busy;
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) state.selected.add(path);
          else state.selected.delete(path);
          add.disabled = state.selected.size === 0;
        });
        item.append(checkbox, node("span", path));
        row.append(item);
        list.append(row);
      }
    }

    folder.addEventListener("change", () => {
      state.folder = folder.value;
      state.paths = [];
      state.selected.clear();
      state.status = "";
      show();
    });
    scan.addEventListener("click", async () => {
      const shared = state.folder === "shared";
      const target = shared ? {area:"shared"} : {area:"hoard", app:state.folder.slice(7)};
      state.busy = true;
      state.status = tr("Buscando archivos…", "Looking for files…");
      show();
      try {
        const data = await call("files_discover", {project_id:project.id, ...target});
        state.paths = data.relative_paths;
        state.selected.clear();
        state.status = state.paths.length
          ? tr("Marca los archivos que quieras registrar.", "Select the files to register.")
          : tr("Todos los archivos de esta carpeta están registrados.", "All files in this folder are registered.");
      } catch (error) {
        state.status = error.message;
      } finally {
        state.busy = false;
        show();
      }
    });
    all.addEventListener("click", () => {
      state.selected = new Set(state.paths);
      show();
      add.focus();
    });
    add.addEventListener("click", async () => {
      const app = state.folder === "shared" ? project.owner : state.folder.slice(7);
      state.busy = true;
      state.status = tr("Registrando archivos…", "Registering files…");
      show();
      try {
        const result = await call("files_register_batch", {
          project_id:project.id, app, relative_paths:[...state.selected]
        });
        const completed = new Set(result.files.map(file => file.relative_path));
        state.paths = state.paths.filter(path => !completed.has(path));
        for (const path of completed) state.selected.delete(path);
        state.status = tr(`Archivos registrados: ${result.files.length}.`, `Files registered: ${result.files.length}.`);
        for (const failure of result.errors) state.status += ` ${failure.relative_path}: ${failure.error}`;
        state.busy = false;
        if (completed.size && section.isConnected) await refresh();
      } catch (error) {
        state.status = error.message;
      } finally {
        state.busy = false;
        show();
      }
    });
    show();
    return section;
  }

  const uploads = new Map();

  function fileUpload(project, call, refresh) {
    const state = uploads.get(project.id) || {open:false, busy:false, pending:new Map(), results:[], progress:""};
    uploads.set(project.id, state);
    const panel = node("details", undefined, "external-references");
    panel.lang = tr("es", "en");
    panel.open = state.open;
    panel.append(node("summary", tr("Subir archivos a Compartidos", "Upload files to Shared")));
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Archivos para subir", "Files to upload"), "wide");
    const input = node("input");
    input.type = "file";
    input.multiple = true;
    input.id = "upload-files";
    label.append(input);
    const submit = node("button", tr("Subir y registrar", "Upload and register"), "wide");
    submit.type = "submit";
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const results = node("ul", undefined, "reference-list");
    form.append(label, submit);
    panel.append(form, status, results);
    panel.addEventListener("toggle", () => { state.open = panel.open; });

    function show() {
      input.disabled = submit.disabled = state.busy;
      status.textContent = state.progress;
      results.replaceChildren();
      for (const result of state.results) {
        const row = node("li");
        if (result.file) {
          const link = node("a", result.file.title);
          link.href = "/?file=" + encodeURIComponent(result.file.id);
          row.append(link);
        } else {
          row.textContent = result.name + " · " + result.error;
        }
        results.append(row);
      }
    }

    async function upload(file) {
      const key = JSON.stringify([file.name, file.size, file.lastModified]);
      const ticket = state.pending.get(key) || {id:crypto.randomUUID(), offset:0};
      state.pending.set(key, ticket);
      const chunkSize = 144 * 1024;
      for (;;) {
        const bytes = new Uint8Array(await file.slice(ticket.offset, ticket.offset + chunkSize).arrayBuffer());
        let binary = "";
        for (let index = 0; index < bytes.length; index += 16384) {
          binary += String.fromCharCode(...bytes.subarray(index, index + 16384));
        }
        const result = await call("file_upload", {
          project_id:project.id, upload_id:ticket.id, name:file.name,
          size:file.size, offset:ticket.offset, data:btoa(binary),
        });
        if (result.file) {
          state.pending.delete(key);
          return result.file;
        }
        ticket.offset = result.written;
        const percent = Math.floor(ticket.offset * 100 / file.size);
        state.progress = tr("Subiendo ", "Uploading ") + file.name + " · " + percent + " %";
        show();
      }
    }

    form.addEventListener("submit", async event => {
      event.preventDefault();
      const files = [...input.files];
      if (!files.length) return;
      state.busy = true;
      state.results = [];
      for (const file of files) {
        state.progress = tr("Subiendo ", "Uploading ") + file.name;
        show();
        try {
          state.results.push({file:await upload(file)});
        } catch (error) {
          state.results.push({name:file.name, error:error.message});
        }
      }
      const total = state.results.filter(result => result.file).length;
      state.busy = false;
      state.progress = tr(`Archivos registrados: ${total}.`, `Files registered: ${total}.`);
      input.value = "";
      show();
      if (total && panel.isConnected) await refresh();
    });
    show();
    return panel;
  }

  function fileDownload(file) {
    const link = node("a", tr("Descargar original", "Download original"));
    link.href = "/api/files/" + encodeURIComponent(file.id) + "/download";
    link.download = "";
    return link;
  }

  function imagePreview(file, label = tr("Vista previa de imagen", "Image preview")) {
    const details = node("details");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div", undefined, "table-wrap");
    const image = node("img");
    image.alt = file.title;
    image.width = 256;
    image.decoding = "async";
    content.hidden = true;
    content.append(image);
    details.append(node("summary", label), status, content);
    details.addEventListener("toggle", () => {
      if (!details.open || image.hasAttribute("src")) return;
      status.textContent = tr("Cargando vista previa…", "Loading preview…");
      image.src = file.image_preview_url;
    });
    image.addEventListener("load", () => {
      content.hidden = false;
      status.textContent = "";
    });
    image.addEventListener("error", () => {
      image.removeAttribute("src");
      status.textContent = tr("No se pudo mostrar la imagen.", "The image could not be displayed.");
    });
    return details;
  }

  function tablePreview(file, call, revision) {
    const details = node("details");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div", undefined, "table-wrap");
    content.setAttribute("data-hoard-links", "off");
    const title = revision ? tr("Vista previa de tabla de esta revisión", "Table preview of this revision")
      : tr("Vista previa de tabla", "Table preview");
    details.append(node("summary", title), status, content);
    let loading = false;
    details.addEventListener("toggle", async () => {
      if (!details.open || loading) return;
      loading = true;
      status.textContent = tr("Leyendo tabla…", "Loading table…");
      content.replaceChildren();
      const unavailable = tr("No se pudo leer la tabla.", "The table could not be read.");
      try {
        const response = await call("file_table_preview", {file_id:file.id, ...(revision ? {revision} : {})});
        if (response.state !== "ready") {
          const messages = {
            missing:tr("El archivo no está en su ruta.", "The file is missing from its path."),
            revision_unavailable:tr("Los bytes de esta revisión ya no están disponibles.", "The bytes for this revision are no longer available."),
          };
          status.textContent = messages[response.state] || unavailable;
          return;
        }
        if (!response.columns.length) {
          status.textContent = response.truncated
            ? tr("La muestra no contiene filas completas.", "The preview contains no complete rows.")
            : tr("La tabla está vacía.", "The table is empty.");
          return;
        }
        const table = node("table");
        table.setAttribute("aria-label", file.title);
        const head = node("thead"), headings = node("tr"), body = node("tbody");
        for (const column of response.columns) {
          const cell = node("th", column);
          cell.scope = "col";
          headings.append(cell);
        }
        head.append(headings);
        for (const values of response.rows) {
          const row = node("tr");
          for (const value of values) row.append(node("td", value));
          body.append(row);
        }
        table.append(head, body);
        // Keep every preview column visible in the scrollable table on small screens.
        for (const cell of table.querySelectorAll("th:nth-child(2), td:nth-child(2)")) {
          cell.style.display = "table-cell";
        }
        content.append(table);
        status.textContent = response.truncated
          ? tr("Se muestran las primeras filas.", "Showing the first rows.") : "";
      } catch {
        status.textContent = unavailable;
      } finally {
        loading = false;
      }
    });
    return details;
  }

  function pdfPreview(file, label = tr("Vista previa de PDF", "PDF preview")) {
    const details = node("details");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const open = node("a", tr("Abrir PDF en otra pestaña", "Open PDF in a new tab"));
    open.href = file.pdf_preview_url;
    open.target = "_blank";
    open.rel = "noopener";
    const actions = node("div", undefined, "reference-actions");
    actions.append(open);
    details.append(node("summary", label), actions, status);
    let page;
    details.addEventListener("toggle", () => {
      if (!details.open || page) return;
      page = node("img");
      page.alt = tr(`Primera página de ${file.title}`, `First page of ${file.title}`);
      page.style.maxWidth = "100%";
      page.hidden = true;
      status.textContent = tr("Cargando primera página…", "Loading first page…");
      page.addEventListener("load", () => {
        page.hidden = false;
        status.textContent = "";
      }, {once:true});
      page.addEventListener("error", () => {
        status.textContent = tr("La primera página no está disponible. Puedes abrir el PDF en otra pestaña.",
                                "The first page is unavailable. You can open the PDF in a new tab.");
        page.remove();
        page = null;
      }, {once:true});
      page.src = file.pdf_page_url;
      details.append(page);
    });
    return details;
  }

  function textPreview(fileId, call, revision) {
    const details = node("details");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div", undefined, "table-wrap");
    content.setAttribute("data-hoard-links", "off");
    const excerpt = node("pre");
    content.append(excerpt);
    content.hidden = true;
    const title = revision ? tr("Vista previa de esta revisión", "Preview this revision") : tr("Vista previa de texto", "Text preview");
    details.append(node("summary", title));
    let loadId = 0;
    if (revision) {
      const form = node("form", undefined, "reference-actions");
      const lineInput = (label, value) => {
        const field = node("label", label);
        const input = node("input");
        input.type = "number";
        input.min = "1";
        input.required = true;
        input.value = value;
        field.append(input);
        form.append(field);
        return input;
      };
      const first = lineInput(tr("Primera línea", "First line"), "1");
      const last = lineInput(tr("Última línea", "Last line"), "20");
      form.append(node("button", tr("Ver líneas", "Preview lines"), "quiet"));
      details.append(form);
      form.addEventListener("input", () => {
        last.min = first.value || "1";
        ++loadId;
        content.hidden = true;
        status.textContent = "";
      });
      form.addEventListener("submit", event => {
        event.preventDefault();
        load({first_line:Number(first.value), last_line:Number(last.value)});
      });
    }
    details.append(status, content);
    details.addEventListener("toggle", () => { if (details.open) load(); });
    async function load(range) {
      const requestId = ++loadId;
      content.hidden = true;
      status.textContent = tr("Leyendo vista previa…", "Loading preview…");
      try {
        const response = await call(range ? "file_lines" : "file_preview", {file_id:fileId, ...(revision ? {revision} : {}), ...range});
        if (requestId !== loadId) return;
        const messages = {
          missing:tr("El archivo no está en su ruta.", "The file is missing from its path."),
          revision_unavailable:tr("Los bytes de esta revisión ya no están disponibles.", "The bytes for this revision are no longer available."),
          unavailable:tr("No se pudo leer el archivo.", "The file could not be read."),
          out_of_range:tr("Fuera de rango. Total de líneas: ", "Out of range. Total lines: ") + response.total_lines,
          unsupported:tr("Este archivo no tiene vista previa de texto.", "This file has no text preview."),
        };
        if (response.state !== "ready") {
          status.textContent = messages[response.state];
          return;
        }
        if (range) {
          excerpt.textContent = response.lines.map((line, i) => (response.first_line + i) + "  " + line).join("\n");
          content.hidden = false;
          status.textContent = tr("Líneas ", "Lines ") + response.first_line + "–" + response.last_line +
            tr(" de ", " of ") + response.total_lines + (response.truncated ? tr(" · Vista parcial", " · Partial preview") : "");
          return;
        }
        excerpt.textContent = response.text;
        content.hidden = !response.text;
        status.textContent = response.truncated
          ? tr("Se muestra el comienzo del archivo.", "Showing the beginning of the file.")
          : response.text ? "" : tr("El archivo está vacío.", "The file is empty.");
      } catch {
        if (requestId === loadId) status.textContent = tr("No se pudo leer el archivo.", "The file could not be read.");
      }
    }
    return details;
  }

  function filePreview(file, call) {
    if (file.image_preview_url) return imagePreview(file);
    const text = textPreview(file.id, call);
    if (!file.table_preview && !file.pdf_preview_url) return text;
    const previews = node("div");
    if (file.table_preview) previews.append(tablePreview(file, call));
    if (file.pdf_preview_url) previews.append(pdfPreview(file));
    previews.append(text);
    return previews;
  }

  function studySource(file, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    details.append(node("summary", tr("Añadir como fuente al cuaderno", "Add notebook source")));
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Asignatura del cuaderno", "Notebook subject"), "wide");
    const subject = node("input");
    subject.required = true;
    label.append(subject);
    const submit = node("button", tr("Enviar fuente a Hypatia", "Send source to Hypatia"), "wide");
    submit.type = "submit";
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    form.append(label, submit);
    details.append(form, status);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = tr("Registrando la fuente…", "Registering source…");
      try {
        const response = await call("study_source_add", {file_id:file.id, subject:subject.value});
        const messages = {
          registered:tr("Hypatia ha aceptado la fuente.", "Hypatia accepted the source."),
          missing:tr("El archivo no está en su ruta.", "The file is missing from its path."),
          unavailable:tr("Hypatia no ha confirmado el registro.", "Hypatia did not confirm registration."),
        };
        status.textContent = messages[response.state];
      } catch (error) {
        status.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    });
    return details;
  }

  function fileLineage(file, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div");
    details.append(node("summary", tr("Origen y derivados", "Sources and derived files")), status, content);

    function publishButton(label, tool, args) {
      const publish = node("button", label, "quiet");
      publish.type = "button";
      publish.addEventListener("click", async () => {
        publish.disabled = true;
        status.textContent = tr("Publicando dependencia…", "Publishing dependency…");
        try {
          const result = await call(tool, args);
          const messages = {
            linked:tr("Dependencia publicada en la memoria central.", "Dependency published in central memory."),
            pending:tr("Hay una referencia pendiente. Puedes reintentar.", "A reference is pending. You can retry."),
            unavailable:tr("La memoria central no ha confirmado la dependencia.", "Central memory did not confirm the dependency."),
          };
          status.textContent = messages[result.state] || messages.unavailable;
        } catch (error) {
          status.textContent = error.message;
        } finally {
          publish.disabled = false;
        }
      });
      return publish;
    }

    function showLinks(title, entries, direction) {
      if (!entries.length) return;
      const list = node("ul", undefined, "reference-list");
      for (const entry of entries) {
        const neighbor = entry[direction];
        const row = node("li");
        const link = node("a", neighbor.title);
        link.href = "/?file=" + encodeURIComponent(neighbor.id);
        row.append(link, node("p", entry.operation + " · v" + entry.version, "muted"));
        if (!neighbor.exists) row.append(node("p", tr("No encontrado en disco", "Missing from disk"), "muted"));
        row.append(publishButton(tr("Publicar dependencia", "Publish dependency"), "file_lineage_publish",
          {result_id:entry.result_id, source_id:entry.source.id}));
        list.append(row);
      }
      content.append(node("h3", title), list);
    }

    details.addEventListener("toggle", async () => {
      if (!details.open) return;
      content.setAttribute("aria-busy", "true");
      status.textContent = tr("Consultando la procedencia…", "Looking up file lineage…");
      try {
        const result = await call("file_lineage", {file_id:file.id});
        content.replaceChildren();
        if (result.copied_from) {
          const origin = node("a", tr("Abrir revisión de origen de la copia", "Open the copy's source revision"));
          origin.href = result.copied_from.view_url;
          const actions = node("div", undefined, "reference-actions");
          actions.append(origin, publishButton(tr("Publicar origen de la copia", "Publish copy origin"),
            "file_revision_origin_publish", {file_id:file.id}));
          content.append(actions);
        }
        showLinks(tr("Archivos de origen", "Source files"), result.origins, "source");
        showLinks(tr("Archivos derivados", "Derived files"), result.outputs, "output");
        status.textContent = result.copied_from || result.origins.length || result.outputs.length ? "" :
          tr("Este archivo aún no está vinculado a un resultado reutilizable.", "This file is not linked to any reusable result yet.");
      } catch {
        status.textContent = tr("No se pudo consultar la procedencia. Vuelve a abrir la sección.", "Could not load file lineage. Reopen this section to retry.");
      } finally {
        content.removeAttribute("aria-busy");
      }
    });
    return details;
  }

  function handoffLink(receipt, label) {
    const link = node("a", label);
    link.href = familyAddress(receipt.result);
    return link;
  }

  function revisionDatasetSender(file, revision, call, updated) {
    const details = node("details");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Columna clave de fila", "Row key column"), "wide");
    const key = node("select");
    label.append(key);
    const submit = node("button", tr("Enviar a Nightingale", "Send to Nightingale"), "wide");
    submit.type = "submit";
    form.append(label, submit);
    form.hidden = true;
    details.append(node("summary", tr("Enviar revisión de tabla", "Send table revision")), status, form);
    let columns;
    const unavailable = tr("Nightingale no ha confirmado el envío.", "Nightingale did not confirm the handoff.");

    function columnType(values) {
      const samples = values.filter(Boolean);
      if (!samples.length) return "text";
      if (samples.every(value => /^(true|false)$/i.test(value))) return "boolean";
      if (samples.every(value => /^-?(0|[1-9]\d*)$/.test(value))) return "integer";
      if (samples.every(value => /^-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?$/.test(value))) return "number";
      return "text";
    }

    details.addEventListener("toggle", async () => {
      if (!details.open || columns) return;
      status.textContent = tr("Leyendo columnas…", "Reading columns…");
      try {
        const sample = await call("file_table_preview", {file_id:file.id, revision});
        if (sample.state !== "ready" || !sample.columns.some(Boolean)) {
          status.textContent = tr("Esta revisión no tiene un encabezado disponible.",
            "There is no available header for this revision.");
          return;
        }
        columns = sample.columns.map((name, index) => ({
          name, type:columnType(sample.rows.map(row => row[index])),
        })).filter(column => column.name);
        for (const column of columns) {
          const option = node("option", column.name);
          option.value = column.name;
          key.append(option);
        }
        status.textContent = "";
        form.hidden = false;
      } catch {
        status.textContent = tr("No se pudieron leer las columnas.", "Could not read the columns.");
      }
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = tr("Enviando revisión…", "Sending revision…");
      try {
        const receipt = await call("file_dataset_send_revision", {file_id:file.id, revision, row_key:key.value, columns});
        if (receipt.status === "done") {
          await updated();
        } else if (receipt.status === "pending") {
          status.textContent = tr("El conjunto está en preparación. Puedes retomarlo en Envíos de la familia.",
            "The dataset is being prepared. You can resume it under Family handoffs.");
        } else if (receipt.status === "revision_unavailable") {
          status.textContent = tr("Los bytes de esta revisión no están disponibles.",
            "The bytes for this revision are unavailable.");
        } else {
          status.textContent = unavailable;
        }
      } catch {
        status.textContent = unavailable;
      } finally {
        submit.disabled = false;
      }
    });
    return details;
  }

  function revisionComparison(file, selected, history, call) {
    const details = node("details");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Comparar con", "Compare with"), "wide");
    const other = node("select");
    other.setAttribute("aria-label", tr("Comparar con", "Compare with"));
    label.append(other);
    for (const entry of history.filter(entry => entry.seq !== selected.seq)) {
      const option = node("option", tr(`Revisión ${entry.seq}`, `Revision ${entry.seq}`));
      option.value = String(entry.seq);
      other.append(option);
    }
    const compare = node("button", tr("Ver cambios", "Show changes"), "wide");
    compare.type = "submit";
    form.append(label, compare);
    const output = node("div", undefined, "table-wrap");
    const changes = node("pre");
    changes.setAttribute("aria-label", tr("Cambios de texto", "Text changes"));
    output.setAttribute("data-hoard-links", "off");
    output.hidden = true;
    output.append(changes);
    details.append(node("summary", tr("Comparar revisiones", "Compare revisions")), form, status, output);

    form.addEventListener("submit", async event => {
      event.preventDefault();
      other.disabled = compare.disabled = true;
      status.textContent = tr("Comparando revisiones…", "Comparing revisions…");
      output.hidden = true;
      const [before, after] = [selected.seq, Number(other.value)].sort((a, b) => a - b);
      const unavailable = tr("No se pudieron leer las dos revisiones como texto.",
                             "Could not read both revisions as text.");
      try {
        const response = await call("file_revision_compare", {file_id:file.id, before:String(before), after:String(after)});
        if (response.state !== "ready") {
          status.textContent = response.state === "revision_unavailable"
            ? tr("Los bytes de una de las revisiones ya no están disponibles.",
                 "The bytes for one revision are no longer available.") : unavailable;
          return;
        }
        changes.textContent = response.lines.join("\n");
        output.hidden = !response.lines.length;
        output.tabIndex = 0;
        if (response.truncated) {
          status.textContent = response.lines.length
            ? tr("Comparación parcial del comienzo de los archivos.", "Comparing the beginning of each file.")
            : tr("La muestra inicial no tiene cambios.", "No changes in the first part of the files.");
        } else {
          status.textContent = response.lines.length ? "" : tr("No hay cambios de texto.", "No text changes.");
        }
      } catch {
        status.textContent = unavailable;
      } finally {
        other.disabled = compare.disabled = false;
      }
    });
    return details;
  }

  function revisionToReferenceSet(projectId, reference, call) {
    const details = node("details");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Conjunto de destino", "Destination set"), "wide");
    const select = node("select");
    const submit = node("button", tr("Añadir revisión", "Add revision"), "wide");
    submit.type = "submit";
    const open = node("a", tr("Abrir conjunto guardado", "Open saved set"));
    label.append(select);
    form.append(label, submit);
    form.hidden = open.hidden = true;
    details.append(node("summary", tr("Añadir revisión a un conjunto", "Add revision to a set")), status, form, open);
    let loading = false;
    details.addEventListener("toggle", async () => {
      if (!details.open || loading) return;
      loading = true;
      form.hidden = true;
      open.hidden = true;
      status.textContent = tr("Cargando conjuntos…", "Loading sets…");
      try {
        const {sets} = await call("reference_sets", {project_id:projectId});
        const none = node("option", tr("Elige el conjunto…", "Choose the set…"));
        none.value = "";
        select.replaceChildren(none, ...sets.map(saved => {
          const option = node("option", saved.name);
          option.value = saved.id;
          return option;
        }));
        submit.disabled = true;
        form.hidden = !sets.length;
        status.textContent = sets.length ? "" : tr("Todavía no hay conjuntos guardados.", "No saved sets yet.");
      } catch {
        status.textContent = tr("No se pudieron leer los conjuntos.", "Could not load the sets.");
      } finally {
        loading = false;
      }
    });
    let adding = false;
    select.addEventListener("change", () => { submit.disabled = adding || !select.value; });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (!select.value || adding) return;
      adding = submit.disabled = true;
      open.hidden = true;
      status.textContent = tr("Añadiendo revisión…", "Adding revision…");
      try {
        const result = await call("reference_set_add_revision", {project_id:projectId, id:select.value, file:reference});
        if (result.state === "saved") {
          status.textContent = tr("Revisión guardada en el conjunto.", "Revision saved in the set.");
          open.href = result.set.view_url;
          open.hidden = false;
        } else {
          status.textContent = tr("La revisión no está registrada.", "The revision is not registered.");
        }
      } catch {
        status.textContent = tr("No se pudo añadir la revisión.", "Could not add the revision.");
      } finally {
        adding = false;
        submit.disabled = !select.value;
      }
    });
    return details;
  }

  function fileRevisions(file, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    const fields = node("div", undefined, "project-filter");
    const label = node("label", tr("Revisión", "Revision"), "wide");
    const select = node("select");
    select.setAttribute("aria-label", tr("Revisión", "Revision"));
    label.append(select);
    fields.append(label);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div");
    details.append(node("summary", tr("Revisiones y sus derivados", "Revisions and their outputs")),
      fields, status, content);
    const address = new URLSearchParams(globalThis.location?.search || "");
    let arrival = address.get("file") === file.id ? address.get("revision") : null;

    async function read(revision, focus = false) {
      select.disabled = true;
      status.textContent = tr("Consultando revisiones…", "Looking up revisions…");
      content.replaceChildren();
      try {
        const response = await call("file_revision", {file_id:file.id, ...(revision ? {revision} : {})});
        select.replaceChildren();
        for (const entry of response.history) {
          const option = node("option", tr(`Revisión ${entry.seq}`, `Revision ${entry.seq}`) +
            (entry.revision === response.current ? tr(" · actual", " · current") : ""));
          option.value = String(entry.seq);
          select.append(option);
        }
        const selected = response.history.find(entry => String(entry.seq) === revision ||
          entry.revision === response.ref.revision);
        select.value = selected ? String(selected.seq) : "";
        status.textContent = response.state === "available" ? "" :
          tr("Los bytes de esta revisión ya no están disponibles en Atlas.",
             "The bytes for this revision are no longer available in Atlas.");
        if (response.kept) status.textContent = tr("Revisión conservada en Atlas.", "Revision kept in Atlas.");
        if (response.ref.revision) content.append(node("p", response.ref.revision, "path"));
        const actions = node("div", undefined, "reference-actions");
        if (response.view_url) {
          const feedback = node("p", undefined, "reference-feedback");
          feedback.setAttribute("role", "status");
          const link = new URL(response.view_url, location.href).href;
          actions.append(copyAddressButton(link, feedback, tr("Copiar enlace de revisión", "Copy revision link")), feedback);
        }
        if (response.download_url) {
          const download = node("a", tr("Descargar esta revisión", "Download this revision"));
          download.href = response.download_url;
          download.download = "";
          const copy = node("button", tr("Crear y abrir copia de trabajo", "Create and open working copy"), "quiet");
          copy.type = "button";
          let requestId;
          copy.addEventListener("click", async () => {
            copy.disabled = true;
            status.textContent = tr("Creando copia de trabajo…", "Creating a working copy…");
            try {
              requestId ||= crypto.randomUUID();
              const result = await call("file_revision_copy", {
                file_id:file.id, revision:response.ref.revision, request_id:requestId,
              });
              location.assign("/?file=" + encodeURIComponent(result.file.id));
            } catch {
              status.textContent = tr("No se pudo crear la copia de trabajo.", "Could not create the working copy.");
              copy.disabled = false;
            }
          });
          actions.append(download, copy);
          if (!response.kept) {
            const keep = node("button", tr("Conservar revisión", "Keep revision"), "quiet");
            keep.type = "button";
            keep.addEventListener("click", async () => {
              keep.disabled = select.disabled = true;
              status.textContent = tr("Conservando revisión…", "Keeping revision…");
              try {
                await call("file_revision_keep", {file_id:file.id, revision:response.ref.revision});
                await read(select.value);
              } catch {
                status.textContent = tr("No se pudo conservar la revisión.", "Could not keep the revision.");
              } finally {
                keep.disabled = select.disabled = false;
              }
            });
            actions.append(keep);
          }
        }
        content.append(actions);
        if (response.view_url) content.append(revisionToReferenceSet(file.project_id, response.ref, call));
        const isTable = /\.(csv|tsv)$/i.test(file.relative_path || file.source_path || "");
        if (response.image_preview_url) {
          content.append(imagePreview({title:file.title, image_preview_url:response.image_preview_url},
            tr("Vista previa de imagen de esta revisión", "Image preview of this revision")));
        } else if (response.pdf_page_url) {
          content.append(pdfPreview({title:file.title, pdf_page_url:response.pdf_page_url,
            pdf_preview_url:response.pdf_preview_url},
          tr("Vista previa de PDF de esta revisión", "PDF preview of this revision")));
        } else if (response.state === "available") {
          if (isTable) content.append(tablePreview(file, call, response.ref.revision));
          content.append(textPreview(file.id, call, response.ref.revision));
        }
        if (selected && response.history.length > 1) {
          content.append(revisionComparison(file, selected, response.history, call));
        }
        if (response.has_study_passages) content.append(studyPassages(file, call, response.ref.revision));
        for (const copy of response.copies) {
          const link = node("a", tr(`Abrir copia de trabajo · ${copy.title}`, `Open working copy · ${copy.title}`));
          link.href = "/?file=" + encodeURIComponent(copy.id);
          content.append(link);
        }
        for (const receipt of response.datasets) {
          content.append(handoffLink(receipt, tr("Abrir conjunto de esta revisión", "Open dataset from this revision")));
        }
        if (response.state === "available" && isTable) {
          content.append(revisionDatasetSender(file, response.ref.revision, call, () => read(select.value)));
        }
        if (!response.derived.length) {
          content.append(node("p", tr("Ningún derivado registrado usa esta revisión.",
            "No registered outputs use this revision."), "muted"));
          return;
        }
        const list = node("ul", undefined, "reference-list");
        for (const entry of response.derived) {
          const row = node("li");
          const link = node("a", entry.output.title);
          link.href = entry.output_view_url;
          row.append(link, node("p", entry.operation + " · v" + entry.version, "muted"),
            resultActions(entry.result_id, call));
          list.append(row);
        }
        content.append(node("h3", tr("Derivados de esta revisión", "Outputs of this revision")), list);
      } catch {
        status.textContent = tr("No se pudieron leer las revisiones.", "Could not read the revisions.");
      } finally {
        select.disabled = false;
        if (focus && details.isConnected) {
          select.focus({preventScroll:true});
          details.scrollIntoView({block:"nearest"});
        }
      }
    }

    details.addEventListener("toggle", () => {
      if (!details.open) return;
      const requested = arrival;
      arrival = null;
      read(requested || select.value, Boolean(requested));
    });
    select.addEventListener("change", () => read(select.value));
    if (arrival) details.open = true;
    return details;
  }

  function deliveryOriginAction(receipt, call) {
    const actions = node("div", undefined, "reference-actions");
    const save = node("button", tr("Guardar origen en el proyecto", "Save source to the project"), "quiet");
    save.type = "button";
    const status = node("span", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    save.addEventListener("click", async () => {
      save.disabled = true;
      status.textContent = tr("Guardando origen…", "Saving source…");
      try {
        await call("delivery_origin_save", {request_id:receipt.request_id});
        status.textContent = tr("Origen guardado en el proyecto.", "Source saved to the project.");
        refreshOpenFamilyLinks();
      } catch {
        status.textContent = tr("No se pudo guardar el origen.", "Could not save the source.");
      } finally {
        save.disabled = false;
      }
    });
    const publish = node("button", tr("Publicar origen en la memoria", "Publish source to memory"), "quiet");
    publish.type = "button";
    const publication = node("span", undefined, "reference-feedback");
    publication.setAttribute("role", "status");
    publish.addEventListener("click", async () => {
      publish.disabled = true;
      publication.textContent = tr("Publicando origen…", "Publishing source…");
      const unavailable = tr("La memoria central no ha confirmado el vínculo.", "Central memory did not confirm the link.");
      try {
        const response = await call("delivery_origin_publish", {request_id:receipt.request_id});
        const messages = {
          linked:tr("Origen publicado en la memoria central.", "Source published in central memory."),
          pending:tr("La publicación está pendiente. Puedes reintentar.", "Publication is pending. You can retry."),
        };
        publication.textContent = messages[response.state] || unavailable;
      } catch {
        publication.textContent = unavailable;
      } finally {
        publish.disabled = false;
      }
    });
    actions.append(save, publish, status, publication);
    return actions;
  }

  function fileDeliveries(file, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const list = node("ul", undefined, "reference-list");
    details.append(node("summary", tr("Entregas de otras aplicaciones", "Deliveries from other apps")), status, list);
    details.addEventListener("toggle", async () => {
      if (!details.open) return;
      status.textContent = tr("Consultando entregas…", "Looking up deliveries…");
      list.replaceChildren();
      try {
        const response = await call("file_deliveries", {file_id:file.id});
        for (const receipt of response.deliveries) {
          const row = node("li");
          const origin = node("a", tr("Abrir origen de la entrega", "Open delivery source"));
          origin.href = familyAddress(receipt.details.origin);
          row.append(node("p", receipt.details.label), origin, deliveryOriginAction(receipt, call),
            node("p", receipt.result.revision, "path"));
          if (receipt.details.design) {
            const design = node("a", tr("Abrir diseño asociado", "Open linked design"));
            design.href = familyAddress(receipt.details.design);
            row.append(design, node("p", receipt.details.design.revision, "path"));
            const columns = receipt.details.columns.map(column => column.unit
              ? `${column.name} (${column.unit})` : column.name);
            if (columns.length) row.append(node("p", columns.join(" · "), "muted"));
          }
          list.append(row);
        }
        status.textContent = response.deliveries.length ? "" :
          tr("Todavía no hay entregas para este archivo.", "There are no deliveries for this file yet.");
      } catch {
        status.textContent = tr("No se pudieron leer las entregas.", "Could not read deliveries.");
      }
    });
    return details;
  }

  function datasetAction(file, call) {
    const panel = node("section");
    panel.lang = tr("es", "en");
    const actions = node("div", undefined, "reference-actions");
    const button = node("button", tr("Crear conjunto en Nightingale", "Create dataset in Nightingale"), "quiet");
    button.type = "button";
    button.hidden = !file.exists;
    button.disabled = true;
    const status = node("span", tr("Buscando conjuntos vinculados…", "Looking for linked datasets…"), "reference-feedback");
    status.setAttribute("role", "status");
    const links = node("ul", undefined, "reference-list");
    const savedDatasets = new Map();
    actions.append(button, status);
    panel.append(actions, links);

    function showDatasets(datasets) {
      for (const dataset of datasets) savedDatasets.set(dataset.uri, dataset);
      links.replaceChildren();
      for (const dataset of savedDatasets.values()) {
        const row = node("li");
        const label = savedDatasets.size === 1
          ? tr("Abrir conjunto en Nightingale", "Open dataset in Nightingale") : dataset.title;
        const link = node("a", label);
        link.href = dataset.uri;
        const publish = node("button", tr("Publicar origen", "Publish source link"), "quiet");
        publish.type = "button";
        publish.setAttribute("aria-label", tr(`Publicar origen de ${dataset.title}`, `Publish source link for ${dataset.title}`));
        const feedback = node("p", undefined, "reference-feedback");
        feedback.setAttribute("role", "status");
        publish.addEventListener("click", async () => {
          publish.disabled = true;
          feedback.textContent = tr("Publicando origen…", "Publishing source link…");
          const unavailable = tr("La memoria no ha confirmado el vínculo.", "Central memory did not confirm the link.");
          try {
            const response = await call("file_dataset_publish", {file_id:file.id, uri:dataset.uri});
            if (response.state === "linked") {
              feedback.textContent = tr("Origen publicado en la memoria.", "Source link published to central memory.");
              return;
            }
            feedback.textContent = response.state === "pending"
              ? tr("La ficha está pendiente de publicación. Vuelve a probar en unos segundos.",
                   "The card is waiting to publish. Try again in a few seconds.") : unavailable;
          } catch {
            feedback.textContent = unavailable;
          }
          publish.disabled = false;
        });
        row.append(link, publish, feedback);
        links.append(row);
      }
    }

    async function loadDatasets() {
      try {
        const response = await call("file_dataset_list", {file_id:file.id});
        showDatasets(response.datasets);
        status.textContent = "";
      } catch {
        status.textContent = tr("No se pudieron leer los conjuntos vinculados.", "Could not read the linked datasets.");
      } finally {
        button.disabled = false;
      }
    }

    button.addEventListener("click", async () => {
      button.disabled = true;
      status.textContent = tr("Creando el conjunto de datos…", "Creating the dataset…");
      const unavailable = tr("Nightingale no ha confirmado la creación.", "Nightingale did not confirm creation.");
      try {
        const response = await call("file_dataset_create", {file_id:file.id});
        if (response.state === "created") {
          status.textContent = tr("Conjuntos guardados en el proyecto.", "Datasets saved to the project.");
          showDatasets(response.datasets);
          refreshOpenFamilyLinks();
        } else {
          status.textContent = response.state === "missing"
            ? tr("El archivo no está en su ruta.", "The file is missing from its path.") : unavailable;
        }
      } catch {
        status.textContent = unavailable;
      } finally {
        button.disabled = false;
      }
    });
    loadDatasets();
    return panel;
  }

  function studyPassages(file, call, revision) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const links = node("ul", undefined, "reference-list");
    const form = node("form", undefined, "project-filter");
    const passages = node("div", undefined, "wide");
    const label = node("label", tr("Cuaderno de destino", "Destination notebook"), "wide");
    const notebook = node("select");
    label.append(notebook);
    const submit = node("button", tr("Enviar a Hypatia", "Send to Hypatia"), "wide");
    submit.type = "submit";
    form.append(label, passages, submit);
    form.hidden = true;
    const title = revision ? tr("Enviar pasajes de esta revisión", "Send passages from this revision")
      : tr("Enviar pasajes anclados", "Send anchored passages");
    details.append(node("summary", title), status, links, form);
    const passageArgs = {file_id:file.id, ...(revision ? {revision} : {})};
    const selected = new Map(), destinations = [];
    let loading = false;

    function showLinks(receipts) {
      links.replaceChildren();
      for (const receipt of receipts) {
        const row = node("li");
        row.append(handoffLink(receipt, tr("Abrir cuaderno con los pasajes", "Open notebook with the passages")));
        links.append(row);
      }
    }

    async function load() {
      if (loading) return;
      loading = true;
      status.textContent = tr("Consultando pasajes…", "Looking up passages…");
      form.hidden = true;
      try {
        const response = await call("file_study_passages", passageArgs);
        showLinks(response.notebooks);
        if (!response.passages.length) {
          status.textContent = tr("El archivo aún no tiene anclas de texto.", "The file has no text anchors yet.");
          return;
        }
        status.textContent = tr("Consultando cuadernos…", "Looking up notebooks…");
        const catalogue = await call("study_notebooks", {});
        if (catalogue.status !== "available") {
          status.textContent = tr("No se pudieron leer los cuadernos de Hypatia.", "Could not read the Hypatia notebooks.");
          return;
        }
        if (!catalogue.notebooks.length) {
          status.textContent = tr("Hypatia aún no tiene cuadernos.", "Hypatia has no notebooks yet.");
          return;
        }
        destinations.splice(0, destinations.length, ...catalogue.notebooks);
        notebook.replaceChildren();
        destinations.forEach((destination, index) => {
          const option = node("option", destination.title);
          option.value = String(index);
          notebook.append(option);
        });
        selected.clear();
        passages.replaceChildren();
        for (const passage of response.passages) {
          const row = node("label");
          const choice = node("input");
          choice.type = "checkbox";
          const title = node("span", passage.title);
          const order = node("small");
          row.append(choice, title, order, node("small", passage.excerpt));
          choice.addEventListener("change", () => {
            if (choice.checked) selected.set(passage.id, order);
            else {
              selected.delete(passage.id);
              order.textContent = "";
            }
            [...selected.values()].forEach((marker, index) => {
              marker.textContent = tr(`Posición ${index + 1} del envío`, `Position ${index + 1} in the handoff`);
            });
          });
          passages.append(row);
        }
        status.textContent = "";
        form.hidden = false;
      } catch {
        status.textContent = tr("No se pudieron preparar los pasajes.", "Could not prepare the passages.");
      } finally {
        loading = false;
      }
    }

    details.addEventListener("toggle", () => { if (details.open) load(); });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (!selected.size) {
        status.textContent = tr("Elige los pasajes que quieres enviar.", "Choose the passages to send.");
        return;
      }
      const destination = destinations[Number(notebook.value)];
      submit.disabled = true;
      const unavailable = tr("Hypatia no ha confirmado el envío.", "Hypatia did not confirm the handoff.");
      status.textContent = tr("Enviando pasajes…", "Sending passages…");
      try {
        const receipt = await call("study_passages_send", {
          file_id:file.id, anchor_ids:[...selected.keys()], notebook:destination.ref, title:destination.title,
        });
        if (receipt.status === "done") {
          const response = await call("file_study_passages", passageArgs);
          showLinks(response.notebooks);
          status.textContent = tr("Pasajes confirmados en el cuaderno.", "Passages confirmed in the notebook.");
        } else if (receipt.status === "pending") {
          status.textContent = tr("El envío sigue en curso. Puedes retomarlo en Envíos de la familia.",
            "The handoff is in progress. You can resume it under Family handoffs.");
        } else {
          status.textContent = unavailable;
        }
      } catch {
        status.textContent = unavailable;
      } finally {
        submit.disabled = false;
      }
    });
    return details;
  }

  function handoffFileLink(file) {
    const link = node("a", tr(`Abrir archivo · ${file.title}`, `Open file · ${file.title}`));
    link.href = file.view_url;
    return link;
  }

  function outgoingDeliveryRow(delivery, call, status, refresh) {
    const receipt = delivery.receipt;
    const row = node("li");
    const target = delivery.app === "hypatia" ? "Hypatia" : "Nightingale";
    const messages = {
      done:tr("Envío confirmado.", "Handoff confirmed."),
      pending:tr("Pendiente de confirmación.", "Awaiting confirmation."),
      failed:tr("El destino comunicó un fallo.", "The destination reported a failure."),
    };
    row.append(node("p", delivery.title + " · " + target),
      node("p", delivery.revision, "path"),
      node("p", messages[receipt.status] || tr("El destino no ha confirmado el envío.",
        "The destination did not confirm the handoff."), "muted"));
    if (delivery.file) row.append(handoffFileLink(delivery.file));
    if (receipt.status === "done") {
      row.append(handoffLink(receipt, tr("Abrir resultado del envío", "Open handoff result")));
    } else {
      const resume = node("button", tr("Consultar o retomar envío", "Check or resume handoff"), "quiet");
      resume.type = "button";
      resume.addEventListener("click", async () => {
        resume.disabled = true;
        status.textContent = tr("Consultando al destino…", "Checking with the destination…");
        try {
          await call("file_delivery_resume", {request_id:receipt.request_id});
          await refresh();
        } catch {
          resume.disabled = false;
          status.textContent = tr("No se pudo retomar el envío.", "Could not resume the handoff.");
        }
      });
      row.append(resume);
    }
    return row;
  }

  function fileOutgoingDeliveries(file, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const list = node("ul", undefined, "reference-list");
    details.append(node("summary", tr("Envíos de la familia", "Family handoffs")), status, list);

    async function read() {
      status.textContent = tr("Consultando envíos…", "Looking up handoffs…");
      list.replaceChildren();
      try {
        const {deliveries} = await call("file_outgoing_deliveries", {file_id:file.id});
        for (const delivery of deliveries) {
          list.append(outgoingDeliveryRow(delivery, call, status, async () => {
            await read();
            details.querySelector("summary").focus();
          }));
        }
        status.textContent = deliveries.length ? "" : tr("El archivo aún no tiene envíos.", "The file has no handoffs yet.");
      } catch {
        status.textContent = tr("No se pudieron leer los envíos.", "Could not read the handoffs.");
      }
    }

    details.addEventListener("toggle", () => { if (details.open) read(); });
    return details;
  }

  const IMPACT_KINDS = {
    result:["Resultado", "Result"], copy:["Copia de trabajo", "Working copy"], dataset:["Conjunto de datos", "Dataset"],
    notebook:["Cuaderno", "Notebook"], figure:["Figura", "Figure"], story:["Relato", "Story"], model:["Modelo", "Model"],
  };
  const IMPACT_STATES = {
    current:["Al día", "Up to date"],
    unaffected:["Al día: el cambio no le afecta", "Up to date: the change does not affect it"],
    outdated:["Desfasado", "Out of date"],
    unchecked:["Sin comprobar con la revisión actual", "Not checked against the current revision"],
    missing:["Falta el original o el resultado", "The original or the result is missing"],
  };

  function impactEntry(item) {
    const row = node("li");
    const link = node("a", item.title || item.uri);
    link.href = item.view_url || item.uri;
    const [es, en] = IMPACT_KINDS[item.kind] || [item.kind, item.kind];
    const [stateEs, stateEn] = IMPACT_STATES[item.state] || [item.state, item.state];
    const state = node("p", tr(stateEs, stateEn), item.review ? "state" : "muted");
    state.dataset.state = item.state;
    const detail = [tr(es, en), item.detail, item.source_seq && tr(`hecho con la revisión ${item.source_seq}`, `made from revision ${item.source_seq}`)];
    if (item.added || item.removed) {
      detail.push(tr(`${item.added} filas nuevas y ${item.removed} retiradas en su selección`,
        `${item.added} rows added and ${item.removed} removed in its selection`));
    }
    row.append(link, state, node("p", detail.filter(Boolean).join(" · "), "muted"));
    if (item.replaced_by) {
      const next = node("a", tr("Abrir la figura que la sustituye", "Open its replacement"));
      next.href = item.replaced_by;
      if (item.sent_before) {
        row.append(node("p", tr("Hay una figura nueva, pero lo enviado sigue llevando esta.",
          "There is a newer figure, but what was sent still carries this one."), "state"));
      }
      row.append(next);
    }
    const where = [...(item.files || []).map(file => ({label:file.title, href:file.view_url})),
      ...(item.sent || []).map(sent => ({label:typeof appName === "function" ? appName(sent.app) : sent.app, href:sent.uri}))];
    if (where.length) {
      const line = node("p", tr("También en: ", "Also in: "), "muted");
      where.forEach((place, index) => {
        if (index) line.append(", ");
        const target = node("a", place.label);
        target.href = place.href;
        line.append(target);
      });
      row.append(line);
    }
    return row;
  }

  function fileImpact(file, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const list = node("ul", undefined, "reference-list");
    const update = node("button", tr("Enviar la revisión actual a Nightingale", "Send the current revision to Nightingale"), "quiet");
    update.type = "button";
    update.hidden = true;
    details.append(node("summary", tr("Qué depende de este archivo", "What depends on this file")), status, update, list);

    async function load() {
      status.textContent = tr("Comprobando lo que se hizo con este archivo…", "Checking what was made from this file…");
      list.setAttribute("aria-busy", "true");
      try {
        const report = await call("file_impact", {file_id:file.id});
        list.replaceChildren(...report.items.map(impactEntry));
        update.hidden = !report.items.some(item => item.kind === "dataset" && item.app === "nightingale" &&
          item.state !== "current" && item.state !== "missing");
        const parts = [];
        if (!report.items.length) parts.push(tr("Todavía no hay nada hecho a partir de este archivo.", "Nothing has been made from this file yet."));
        else if (report.to_review) parts.push(tr(`${report.to_review} por revisar de ${report.items.length}.`, `${report.to_review} of ${report.items.length} to review.`));
        else parts.push(tr("Todo lo hecho con este archivo está al día.", "Everything made from this file is up to date."));
        if (report.tables === "unavailable") {
          parts.push(tr("Nightingale no responde: faltan sus figuras, relatos y modelos.", "Nightingale did not answer: its figures, stories and models are not listed."));
        }
        status.textContent = parts.join(" ");
      } catch {
        status.textContent = tr("No se pudo comprobar.", "Could not check.");
      } finally {
        list.removeAttribute("aria-busy");
      }
    }
    details.addEventListener("toggle", () => { if (details.open) load(); });
    update.addEventListener("click", async () => {
      update.disabled = true;
      status.textContent = tr("Enviando la revisión actual…", "Sending the current revision…");
      try {
        const receipt = await call("file_dataset_send_revision", {file_id:file.id});
        if (receipt.status === "done") await load();
        else if (receipt.status === "schema_required") {
          status.textContent = tr("Envía primero una revisión desde «Revisiones y sus derivados» para fijar la clave de fila.",
            "Send a revision from \u201cRevisions and their outputs\u201d first to set the row key.");
        } else {
          status.textContent = tr("Nightingale no ha confirmado el envío.", "Nightingale did not confirm the handoff.");
        }
      } catch {
        status.textContent = tr("Nightingale no ha confirmado el envío.", "Nightingale did not confirm the handoff.");
      } finally {
        update.disabled = false;
      }
    });
    return details;
  }

  function attachFileActions(call) {
    const card = document.getElementById?.("file-details");
    const detail = typeof fileDetails !== "undefined" ? fileDetails : null;
    if (card && detail?.file) {
      const file = detail.file;
      const actions = node("div", undefined, "reference-actions");
      if (file.exists) actions.append(fileDownload(file));
      const controls = [actions, filePreview(file, call), fileImpact(file, call), fileLineage(file, call), fileRevisions(file, call),
        fileDeliveries(file, call), fileOutgoingDeliveries(file, call), studyPassages(file, call), studySource(file, call)];
      const path = file.relative_path || file.source_path || "";
      if (/\.(csv|tsv|xlsx|xlsm|parquet|json|jsonl|ndjson|sqlite|sqlite3|db)$/i.test(path)) {
        controls.push(datasetAction(file, call));
      }
      card.querySelector(".file-header").after(...controls);
    }
  }

  function attachFileRelink(view, call, refresh) {
    const card = document.getElementById?.("file-details");
    const detail = typeof fileDetails !== "undefined" ? fileDetails : null;
    const file = detail?.file;
    if (!card || !file || detail.projectId !== view.project.id || file.exists || !file.relative_path) return;
    const panel = node("details", undefined, "external-references");
    panel.lang = tr("es", "en");
    panel.append(node("summary", tr("Recuperar archivo movido", "Relink moved file")));
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Nueva ruta dentro del proyecto", "New path within the project"), "wide");
    const path = node("input");
    path.required = true;
    path.placeholder = file.relative_path;
    const options = node("datalist");
    options.id = "atlas-relink-paths";
    path.setAttribute("list", options.id);
    label.append(path, options);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const submit = node("button", tr("Actualizar ubicación", "Update location"), "wide");
    submit.type = "submit";
    form.append(label, submit);
    panel.append(form, status);
    card.querySelector(".file-header").after(panel);

    panel.addEventListener("toggle", async () => {
      if (!panel.open || options.childElementCount) return;
      const [area, app] = file.relative_path.split("/");
      const folder = area === "hoards" ? {area:"hoard", app} : {area:"shared"};
      try {
        const {relative_paths} = await call("files_discover", {project_id:view.project.id, ...folder});
        for (const relative of relative_paths) {
          const option = node("option");
          option.value = relative;
          options.append(option);
        }
      } catch {
        // The new path can still be entered directly.
      }
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = tr("Actualizando ubicación…", "Updating location…");
      try {
        await call("file_relink", {file_id:file.id, relative_path:path.value});
        if (!panel.isConnected) return;
        const refreshed = await refresh();
        if (refreshed) {
          document.getElementById("file-details-title")?.focus();
          message(tr("Ubicación actualizada.", "Location updated."));
        } else {
          status.textContent = tr("Ubicación actualizada. Vuelve a abrir la ficha para verla.", "Location updated. Reopen the file card to see it.");
        }
      } catch (error) {
        status.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    });
  }

  let pinnedProjects = null, projectPinsList, projectPinControl;

  function showProjectPins() {
    if (projectPinsList) {
      projectPinsList.replaceChildren();
      for (const project of pinnedProjects || []) {
        const row = node("p");
        const link = node("a", project.name);
        link.href = "/?project=" + encodeURIComponent(project.id);
        row.append(link);
        projectPinsList.append(row);
      }
      projectPinsList.parentElement.hidden = !pinnedProjects?.length;
    }
    if (projectPinControl) {
      const {id, button} = projectPinControl;
      const pinned = pinnedProjects?.some(project => project.id === id);
      button.textContent = pinned ? tr("Quitar de fijados", "Unpin project") : tr("Fijar proyecto", "Pin project");
      button.disabled = pinnedProjects === null;
    }
  }

  async function installProjectPins() {
    const marker = document.getElementById("project-filter-form") || document.getElementById("projects");
    if (!marker) return;
    const nav = node("nav", undefined, "external-references");
    nav.lang = tr("es", "en");
    nav.setAttribute("aria-label", tr("Proyectos fijados", "Pinned projects"));
    nav.hidden = true;
    projectPinsList = node("div");
    nav.append(node("h3", tr("Proyectos fijados", "Pinned projects")), projectPinsList);
    marker.before(nav);
    try {
      const result = await call("projects", {include_pins:true});
      pinnedProjects = result.pinned_projects || [];
    } catch {
      pinnedProjects = [];
    }
    showProjectPins();
  }

  function projectPinButton(project) {
    const button = node("button", undefined, "quiet");
    button.type = "button";
    projectPinControl = {id:project.id, button};
    button.addEventListener("click", async () => {
      button.disabled = true;
      const pinned = pinnedProjects.some(item => item.id === project.id);
      try {
        const result = await call("project_pin_set", {project_id:project.id, pinned:!pinned});
        pinnedProjects = result.projects;
        message(pinned ? tr("Proyecto retirado de fijados.", "Project unpinned.") :
          tr("Proyecto fijado.", "Project pinned."));
      } catch (error) {
        message(error.message, true);
      } finally {
        showProjectPins();
      }
    });
    showProjectPins();
    return button;
  }

  function attachProjectShortcuts(project, destinations, savedSetsShortcut) {
    const heading = document.getElementById?.("project-title");
    if (!heading) return;
    const nav = node("nav", undefined, "reference-actions");
    nav.lang = tr("es", "en");
    nav.setAttribute("aria-label", tr("Accesos del proyecto", "Project shortcuts"));
    for (const [label, target, selector] of destinations) {
      const shortcut = node("button", label, "quiet");
      shortcut.type = "button";
      shortcut.addEventListener("click", () => {
        if (target.localName === "details") target.open = true;
        const control = target.querySelector(selector);
        control.focus({preventScroll:true});
        control.scrollIntoView({block:"center"});
      });
      nav.append(shortcut);
    }
    const catalogue = node("button", tr("Ir al catálogo de archivos", "Open file catalogue"), "quiet");
    catalogue.type = "button";
    catalogue.setAttribute("aria-keyshortcuts", "Control+K Meta+K");
    catalogue.addEventListener("click", () => focusCatalogue?.());
    const pending = node("a", tr("Envíos sin confirmar", "Unconfirmed sends"));
    pending.href = "/?" + new URLSearchParams({project:project.id, handoffs:"pending"});
    if (savedSetsShortcut) nav.append(savedSetsShortcut);
    nav.append(catalogue, pending, projectPinButton(project));
    heading.append(nav);
  }

  function attachProjectHandoffs(projectId, call) {
    const heading = document.getElementById?.("project-title");
    if (!heading) return;
    const panel = node("details", undefined, "external-references");
    panel.lang = tr("es", "en");
    const summary = node("summary", tr("Intercambios del proyecto", "Project handoffs"));
    const controls = node("div", undefined, "project-filter");
    const label = node("label", tr("Mostrar intercambios", "Show handoffs"), "wide");
    const filter = node("select");
    filter.setAttribute("aria-label", tr("Mostrar intercambios", "Show handoffs"));
    for (const [value, text] of [
      ["all", tr("Todos", "All")],
      ["pending", tr("Envíos sin confirmar", "Unconfirmed sends")],
      ["incoming", tr("Recepciones", "Received")],
    ]) {
      const option = node("option", text);
      option.value = value;
      filter.append(option);
    }
    label.append(filter);
    const share = node("div", undefined, "wide");
    const shareFeedback = node("p", undefined, "reference-feedback");
    shareFeedback.setAttribute("role", "status");
    const queryLabel = node("label", tr("Buscar intercambios", "Search handoffs"), "wide");
    const query = node("input");
    query.type = "search";
    queryLabel.append(query);
    controls.append(label, queryLabel, share, shareFeedback);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div");
    const receiptActions = node("div", undefined, "reference-actions");
    const saveReceipts = node("button", tr("Guardar recepciones como conjunto", "Save received files as a set"), "quiet");
    saveReceipts.type = "button";
    const savedSetLink = node("a", tr("Abrir conjunto guardado", "Open saved set"));
    const setFeedback = node("span", undefined, "reference-feedback");
    setFeedback.setAttribute("role", "status");
    receiptActions.hidden = savedSetLink.hidden = true;
    const chooseSet = node("details");
    const chooseLabel = node("label", tr("Conjunto de destino", "Destination set"));
    const setChoice = node("select");
    chooseLabel.append(setChoice);
    const addReceipts = node("button", tr("Añadir recepciones visibles", "Add visible receipts"), "quiet");
    addReceipts.type = "button";
    const choicesFeedback = node("p", undefined, "reference-feedback");
    choicesFeedback.setAttribute("role", "status");
    chooseSet.append(node("summary", tr("Añadir recepciones a un conjunto", "Add receipts to a saved set")),
      chooseLabel, addReceipts, choicesFeedback);
    chooseSet.addEventListener("toggle", async () => {
      if (!chooseSet.open) return;
      setChoice.replaceChildren();
      chooseLabel.hidden = addReceipts.hidden = true;
      choicesFeedback.textContent = tr("Buscando conjuntos…", "Looking up saved sets…");
      try {
        const {sets} = await call("reference_sets", {project_id:projectId});
        for (const saved of sets) {
          const option = node("option", saved.name);
          option.value = saved.id;
          setChoice.append(option);
        }
        chooseLabel.hidden = addReceipts.hidden = !sets.length;
        choicesFeedback.textContent = sets.length ? "" : tr("No hay conjuntos guardados.", "There are no saved sets.");
      } catch {
        choicesFeedback.textContent = tr("No se pudieron leer los conjuntos.", "Could not read the saved sets.");
      }
    });
    receiptActions.append(saveReceipts, chooseSet, savedSetLink, setFeedback);
    const outgoingActions = node("div", undefined, "reference-actions");
    const resumeVisible = node("button", tr("Retomar envíos visibles", "Resume visible handoffs"), "quiet");
    resumeVisible.type = "button";
    resumeVisible.hidden = true;
    const outgoingFeedback = node("span", undefined, "reference-feedback");
    outgoingFeedback.setAttribute("role", "status");
    outgoingActions.append(resumeVisible, outgoingFeedback);
    panel.append(summary, controls, status, receiptActions, outgoingActions, content);
    heading.append(panel);
    let report, loading = false, visibleReceipts = [], visiblePending = [];

    resumeVisible.addEventListener("click", async () => {
      const ids = [...visiblePending];
      if (!ids.length) return;
      resumeVisible.disabled = true;
      outgoingFeedback.textContent = tr("Consultando envíos visibles…", "Checking visible handoffs…");
      try {
        const response = await call("project_handoffs_resume", {project_id:projectId, request_ids:ids});
        const confirmed = response.receipts.filter(receipt => receipt.status === "done").length;
        const remaining = response.receipts.length - confirmed;
        await load();
        outgoingFeedback.textContent = tr(`Confirmados (${confirmed}) · Sin confirmar (${remaining})`,
          `Confirmed (${confirmed}) · Unconfirmed (${remaining})`);
      } catch {
        outgoingFeedback.textContent = tr("No se pudieron retomar los envíos.", "Could not resume the handoffs.");
      } finally {
        resumeVisible.disabled = false;
      }
    });

    async function saveVisibleReceipts(destination) {
      const requestIds = visibleReceipts.map(item => item.receipt.request_id);
      if (!requestIds.length) return;
      saveReceipts.disabled = addReceipts.disabled = true;
      savedSetLink.hidden = true;
      setFeedback.textContent = tr("Guardando conjunto…", "Saving set…");
      try {
        const result = await call("reference_set_from_deliveries", {
          project_id:projectId, request_ids:requestIds, ...destination,
        });
        savedSetLink.href = result.set.view_url;
        savedSetLink.hidden = false;
        setFeedback.textContent = destination.id
          ? tr(`Recepciones añadidas: ${result.added}.`, `Receipts added: ${result.added}.`)
          : tr("Conjunto guardado.", "Set saved.");
      } catch {
        setFeedback.textContent = tr("No se pudieron guardar las recepciones.", "Could not save the received files.");
      } finally {
        saveReceipts.disabled = addReceipts.disabled = false;
      }
    }
    saveReceipts.addEventListener("click", () => saveVisibleReceipts({
      name:tr("Recepciones del proyecto", "Received files") + " · " + new Date().toLocaleString(),
    }));
    addReceipts.addEventListener("click", () => saveVisibleReceipts({id:setChoice.value}));
    const search = new URLSearchParams(globalThis.location?.search || "");
    const arrival = search.get("project") === projectId && (search.has("handoffs") || search.has("handoff_query"));
    if (arrival) {
      query.value = search.get("handoff_query") || "";
      if ([...filter.options].some(option => option.value === search.get("handoffs"))) {
        filter.value = search.get("handoffs");
      }
    }

    function applyFilters(address) {
      address.searchParams.set("project", projectId);
      address.searchParams.set("handoffs", filter.value);
      const text = query.value.trim();
      if (text) address.searchParams.set("handoff_query", text);
      else address.searchParams.delete("handoff_query");
    }

    function showShareLink() {
      if (!globalThis.location?.href) return;
      const link = new URL(globalThis.location.pathname, globalThis.location.href);
      applyFilters(link);
      share.replaceChildren(copyAddressButton(link.href, shareFeedback,
        tr("Copiar enlace de intercambios", "Copy handoffs link")));
    }

    function rememberFilter() {
      if (!globalThis.location?.href) return;
      const current = new URL(globalThis.location.href);
      if (["file", "anchor", "result", "catalogue"].some(key => current.searchParams.has(key))) return;
      applyFilters(current);
      globalThis.history?.replaceState(globalThis.history.state, "", current);
    }

    showShareLink();

    function section(title, rows) {
      if (!rows.length) return;
      const list = node("ul", undefined, "reference-list");
      list.append(...rows);
      content.append(node("h3", title), list);
    }

    function show() {
      if (!report || loading) return;
      content.replaceChildren();
      const terms = searchText(query.value.trim()).split(/\s+/).filter(Boolean);
      function matches(...fields) {
        const description = searchText(fields.join(" "));
        return terms.every(term => description.includes(term));
      }
      const incoming = filter.value === "pending" ? [] : report.incoming.filter(item => {
        const {origin, label} = item.receipt.details;
        return matches(item.file.title, label, origin?.uri, origin?.locator);
      });
      visibleReceipts = incoming;
      receiptActions.hidden = incoming.length === 0;
      const outgoing = filter.value === "incoming" ? [] : report.outgoing.filter(item =>
        (filter.value !== "pending" || item.receipt.status !== "done") &&
        matches(item.title, item.file?.title, item.app, item.receipt.result?.uri));
      visiblePending = outgoing.filter(item => item.receipt.status !== "done").map(item => item.receipt.request_id);
      resumeVisible.hidden = visiblePending.length === 0;
      section(tr("Recepciones", "Received"), incoming.map(item => {
        const row = node("li");
        const origin = node("a", tr("Abrir origen de la entrega", "Open delivery source"));
        origin.href = familyAddress(item.receipt.details.origin);
        row.append(node("p", item.receipt.details.label), handoffFileLink(item.file), origin,
          deliveryOriginAction(item.receipt, call));
        return row;
      }));
      section(tr("Envíos", "Sent"), outgoing.map(item => outgoingDeliveryRow(item, call, status, async () => {
        await load();
        filter.focus();
      })));
      status.textContent = incoming.length || outgoing.length ? "" :
        tr("No hay intercambios que coincidan.", "No handoffs match.");
    }

    async function load() {
      loading = true;
      status.textContent = tr("Consultando intercambios…", "Looking up handoffs…");
      content.replaceChildren();
      visibleReceipts = [];
      visiblePending = [];
      receiptActions.hidden = resumeVisible.hidden = true;
      try {
        report = await call("project_handoffs", {project_id:projectId});
      } catch {
        report = null;
        status.textContent = tr("No se pudieron leer los intercambios.", "Could not read the handoffs.");
      } finally {
        loading = false;
        show();
      }
    }

    function updateFilters() {
      rememberFilter();
      showShareLink();
      shareFeedback.textContent = "";
      savedSetLink.hidden = true;
      setFeedback.textContent = "";
      outgoingFeedback.textContent = "";
      show();
    }
    filter.addEventListener("change", updateFilters);
    query.addEventListener("input", updateFilters);
    let focusOnArrival = arrival;
    panel.addEventListener("toggle", async () => {
      if (!panel.open) return;
      await load();
      if (focusOnArrival && panel.open && panel.isConnected) {
        const activeFilter = query.value ? query : filter;
        activeFilter.focus({preventScroll:true});
        panel.scrollIntoView({block:"nearest"});
        focusOnArrival = false;
      }
    });
    if (arrival) panel.open = true;
  }

  const STEP_STATES = {
    waiting:["Espera a un paso anterior", "Waiting for an earlier step"], ready:["Listo para hacer", "Ready to do"],
    done:["Hecho", "Done"], changed:["Hecho; la salida se ha editado después", "Done; its output was edited later"],
    failed:["La salida no pasa la comprobación", "Its output does not pass the checks"],
    stale:["Hay que rehacerlo: cambió lo que usa", "Do it again: what it uses has changed"],
    missing:["Falta su salida", "Its output is missing"],
  };
  const CHECK_LABELS = {
    extension:["formato", "format"], min_bytes:["tamaño mínimo", "minimum size"], columns:["columnas", "columns"],
    min_rows:["filas mínimas", "minimum rows"], contains:["texto", "text"],
  };

  function checkProblems(problems) {
    return problems.map(problem => {
      const [es, en] = CHECK_LABELS[problem.check] || [problem.check, problem.check];
      const expected = [].concat(problem.expected ?? []).join(", ");
      const found = problem.found === null || problem.found === undefined ? "" : [].concat(problem.found).join(", ");
      return `${tr(es, en)}: ${tr("se esperaba", "expected")} ${expected}` + (found === "" ? "" : `, ${tr("hay", "found")} ${found}`);
    }).join(" · ");
  }

  function runCard(entry, call, changed) {
    const card = node("details");
    const heading = run => `${run.name} · ${run.done}/${run.total}`;
    const summary = node("summary", heading(entry));
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const steps = node("ol", undefined, "reference-list");
    card.append(summary, status, steps);

    function show(report) {
      const run = report.run;
      summary.textContent = heading(run);
      status.textContent = report.state === "finished" ? tr("Encargo terminado.", "Job finished.") : "";
      steps.replaceChildren(...run.steps.map(step => {
        const row = node("li");
        const [es, en] = STEP_STATES[step.state];
        const state = node("p", tr(es, en), ["failed", "stale", "missing"].includes(step.state) ? "state" : "muted");
        state.dataset.state = step.state;
        row.append(node("strong", `${step.number}. ${step.title}`), state);
        if (step.instructions) row.append(node("p", step.instructions));
        for (const used of step.uses) if (used.path) row.append(node("p", used.path, "path"));
        if (step.problems.length) row.append(node("p", checkProblems(step.problems), "state"));
        if (step.result) {
          const link = node("a", step.result.title);
          link.href = "/?file=" + encodeURIComponent(step.result.file_id);
          row.append(link);
        }
        if (step.key === run.next) {
          const actions = node("div", undefined, "reference-actions");
          const copy = copyAddressButton(step.folder, status, tr("Copiar carpeta de salida", "Copy output folder"));
          const hand = node("button", tr("Comprobar la salida", "Check the output"));
          hand.type = "button";
          hand.addEventListener("click", async () => {
            hand.disabled = true;
            status.textContent = tr("Comprobando…", "Checking…");
            try {
              show(await call("run_step_done", {id:run.id, step:step.key}));
            } catch (failure) {
              status.textContent = failure.message;
              hand.disabled = false;
            }
          });
          actions.append(copy, hand);
          row.append(node("p", step.folder, "path"), actions);
        }
        return row;
      }));
      const remove = node("button", tr("Quitar de la lista", "Remove from the list"), "quiet");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        remove.disabled = true;
        try { await call("run_remove", {id:run.id}); await changed(); }
        catch (failure) { status.textContent = failure.message; remove.disabled = false; }
      });
      card.querySelector(".run-remove")?.remove();
      const foot = node("div", undefined, "reference-actions run-remove");
      foot.append(remove);
      card.append(foot);
    }
    card.addEventListener("toggle", async () => {
      if (!card.open) return;
      status.textContent = tr("Leyendo el encargo…", "Reading the job…");
      try { show(await call("run", {id:entry.id})); }
      catch (failure) { status.textContent = failure.message; }
    });
    return card;
  }

  function playbookCard(playbook, project, files, call, changed) {
    const card = node("details");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const form = node("form", undefined, "project-filter");
    const name = node("input");
    name.value = playbook.name;
    const nameLabel = node("label", tr("Nombre del encargo", "Job name"), "wide");
    nameLabel.append(name);
    form.append(nameLabel);
    const choices = playbook.inputs.map(input => {
      const label = node("label", input.label, "wide");
      const select = node("select");
      const extension = input.checks?.extension;
      const none = node("option", tr("Elige un archivo…", "Choose a file…"));
      none.value = "";
      select.append(none);
      for (const file of files) {
        if (extension && !(file.relative_path || file.path || "").toLowerCase().endsWith(extension)) continue;
        const option = node("option", file.title);
        option.value = file.id;
        select.append(option);
      }
      select.required = true;
      label.append(select);
      form.append(label);
      return [input.key, select];
    });
    const start = node("button", tr("Empezar con estos archivos", "Start with these files"), "wide");
    start.type = "submit";
    form.append(start);
    const list = node("ol");
    for (const step of playbook.steps) list.append(node("li", step.title));
    const remove = node("button", tr("Borrar receta", "Delete recipe"), "quiet");
    remove.type = "button";
    remove.addEventListener("click", async () => {
      remove.disabled = true;
      try { await call("playbook_remove", {id:playbook.id}); await changed(); }
      catch (failure) { status.textContent = failure.message; remove.disabled = false; }
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      start.disabled = true;
      status.textContent = tr("Preparando la carpeta del encargo…", "Preparing the job folder…");
      try {
        const result = await call("playbook_start", {id:playbook.id, project_id:project.id, name:name.value.trim(),
          inputs:Object.fromEntries(choices.map(([key, select]) => [key, select.value]))});
        if (result.state === "input_rejected") {
          status.textContent = `${result.label}: ${checkProblems(result.problems)}`;
        } else {
          await changed(result.run.id);
        }
      } catch (failure) {
        status.textContent = failure.message;
      } finally {
        start.disabled = false;
      }
    });
    card.append(node("summary", `${playbook.name} · ${playbook.steps.length} ${tr("pasos", "steps")}`));
    if (playbook.goal) card.append(node("p", playbook.goal, "muted"));
    card.append(list, form, status, remove);
    return card;
  }

  function playbookForm(project, call, changed) {
    const card = node("details");
    const form = node("form", undefined, "project-filter");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const field = (label, rows) => {
      const wrap = node("label", label, "wide"), input = node(rows ? "textarea" : "input");
      if (rows) input.rows = rows;
      input.required = true;
      wrap.append(input);
      form.append(wrap);
      return input;
    };
    const name = field(tr("Nombre de la receta", "Recipe name"));
    const inputs = field(tr("Entradas, una por línea", "Inputs, one per line"), 3);
    const steps = field(tr("Pasos, uno por línea. Tras dos puntos, cómo se hace", "Steps, one per line. After a colon, how to do it"), 5);
    const save = node("button", tr("Guardar receta", "Save recipe"), "wide");
    save.type = "submit";
    form.append(save);
    const lines = input => input.value.split("\n").map(line => line.trim()).filter(Boolean);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        await call("playbook_save", {project_id:project.id, name:name.value, inputs:lines(inputs).map(label => ({label})),
          steps:lines(steps).map(line => {
            const [title, ...rest] = line.split(":");
            return {title:title.trim(), instructions:rest.join(":").trim()};
          })});
        await changed();
      } catch (failure) {
        status.textContent = failure.message;
        save.disabled = false;
      }
    });
    card.append(node("summary", tr("Escribir una receta", "Write a recipe")), form, status);
    return card;
  }

  function attachPlaybooks(project, files, call) {
    const heading = document.getElementById?.("project-title");
    if (!heading) return;
    const panel = node("details", undefined, "external-references");
    panel.lang = tr("es", "en");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const content = node("div");
    const learn = node("button", tr("Crear receta con los resultados de este proyecto", "Create a recipe from this project's results"), "quiet");
    learn.type = "button";
    panel.append(node("summary", tr("Encargos y recetas", "Jobs and recipes")), status, content, learn);
    const arrival = new URLSearchParams(globalThis.location?.search || "").get("run");

    async function load(openRun) {
      status.textContent = tr("Leyendo encargos…", "Reading jobs…");
      try {
        const [{runs}, {playbooks}] = await Promise.all([call("runs", {project_id:project.id}), call("playbooks", {})]);
        content.replaceChildren();
        if (runs.length) {
          content.append(node("h3", tr("Encargos en marcha y terminados", "Jobs")));
          for (const run of runs) {
            const card = runCard(run, call, load);
            content.append(card);
            if (run.id === openRun) card.open = true;
          }
        }
        if (playbooks.length) content.append(node("h3", tr("Recetas", "Recipes")));
        for (const playbook of playbooks) content.append(playbookCard(playbook, project, files.filter(file => file.exists), call, load));
        content.append(playbookForm(project, call, load));
        status.textContent = runs.length || playbooks.length ? "" :
          tr("Guarda un encargo bien hecho como receta para repetirlo con otros datos.", "Save a job done well as a recipe to repeat it with other data.");
      } catch (failure) {
        status.textContent = failure.message;
      }
    }
    learn.addEventListener("click", async () => {
      learn.disabled = true;
      try {
        await call("playbook_from_project", {project_id:project.id});
        await load();
      } catch {
        status.textContent = tr("Este proyecto todavía no tiene resultados registrados.", "This project has no recorded results yet.");
      } finally {
        learn.disabled = false;
      }
    });
    panel.addEventListener("toggle", () => { if (panel.open) load(arrival); });
    heading.append(panel);
    if (arrival) panel.open = true;
  }

  function attachProjectAttention(projectId, call) {
    const heading = document.getElementById?.("project-title");
    if (!heading) return;
    const panel = node("details", undefined, "external-references");
    panel.lang = tr("es", "en");
    const summary = node("summary", tr("Pendientes del proyecto", "Project items to review"));
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const refresh = node("button", tr("Actualizar pendientes", "Refresh project items"), "quiet");
    refresh.type = "button";
    const results = node("div");
    panel.append(summary, status, results, refresh);
    heading.append(panel);

    function fileLink(file) {
      const link = node("a", file.title);
      link.href = file.view_url || "/?file=" + encodeURIComponent(file.id);
      return link;
    }

    async function load() {
      refresh.disabled = true;
      results.setAttribute("aria-busy", "true");
      status.textContent = tr("Consultando el registro del proyecto…", "Checking project records…");
      try {
        const report = await call("project_attention", {project_id:projectId});
        const {missing_files:files, results_to_review:reviews, derivatives_to_review:derivatives = []} = report;
        results.replaceChildren();
        if (files.length) {
          const list = node("ul", undefined, "reference-list");
          for (const file of files) {
            const row = node("li");
            row.append(fileLink(file));
            list.append(row);
          }
          results.append(node("h3", tr("Archivos ausentes", "Missing files")), list);
        }
        if (reviews.length) {
          const list = node("ul", undefined, "reference-list");
          for (const review of reviews) {
            const row = node("li");
            row.append(fileLink(review.output), node("p", review.operation, "muted"));
            if (review.output_state === "missing") row.append(node("p", tr("No se encuentra la salida.", "The output is missing.")));
            if (review.output_state === "changed") row.append(node("p", tr("La revisión de la salida ha cambiado.", "The output revision has changed.")));
            const sourceLabels = {
              missing:tr("Origen ausente", "Missing source"),
              changed:tr("Origen con una revisión distinta", "Source revision has changed"),
              recorded:tr("Origen", "Source"),
            };
            for (const file of review.inputs) {
              const line = node("p", sourceLabels[file.state] + " · ");
              line.append(fileLink(file));
              row.append(line);
            }
            if (review.recorded_state === "stale" && review.output_state === "recorded" &&
                !review.missing_inputs.length && !review.changed_inputs.length) {
              row.append(node("p", tr("El resultado está marcado para regenerar.", "The result is marked for regeneration.")));
            }
            row.append(resultActions(review.id, call));
            list.append(row);
          }
          results.append(node("h3", tr("Resultados por revisar", "Results to review")), list);
        }
        if (derivatives.length) {
          const list = node("ul", undefined, "reference-list");
          for (const item of derivatives) {
            const row = impactEntry({...item, review:true});
            const origin = node("p", tr("Archivo · ", "File · "));
            origin.append(fileLink(item.file));
            row.append(origin);
            list.append(row);
          }
          results.append(node("h3", tr("Hecho con una revisión anterior", "Made from an earlier revision")), list);
        }
        status.textContent = files.length || reviews.length || derivatives.length
          ? tr("Según la disponibilidad y las revisiones registradas.", "Based on availability and registered revisions.")
          : tr("No hay pendientes en el registro actual.", "No project items to review in the current record.");
      } catch {
        status.textContent = tr("No se pudieron consultar los pendientes.", "Could not check the project items.");
      } finally {
        results.removeAttribute("aria-busy");
        refresh.disabled = false;
      }
    }

    panel.addEventListener("toggle", () => { if (panel.open) load(); });
    refresh.addEventListener("click", load);
  }

  async function downloadArchive(button, status, call, tool, args) {
    button.disabled = true;
    status.textContent = tr("Preparando la descarga…", "Preparing the download…");
    try {
      const archive = await call(tool, args);
      const link = node("a");
      link.href = archive.download_url;
      link.download = archive.filename;
      link.click();
      status.textContent = tr("Descarga del ZIP solicitada.", "ZIP download requested.");
    } catch {
      status.textContent = tr("No se pudo preparar la descarga.", "Could not prepare the download.");
    } finally {
      button.disabled = false;
    }
  }

  function resultPublication(resultId, call) {
    const button = node("button", tr("Publicar vínculos del resultado", "Publish result links"), "quiet");
    button.type = "button";
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    button.addEventListener("click", async () => {
      button.disabled = true;
      status.textContent = tr("Publicando vínculos…", "Publishing links…");
      try {
        const response = await call("result_lineage_publish", {result_id:resultId});
        const remaining = response.links.filter(link => link.state !== "linked");
        const total = response.links.length;
        const linked = total - remaining.length;
        status.textContent = tr(`Vínculos publicados: ${linked} de ${total}.`, `Links published: ${linked} of ${total}.`);
        if (remaining.length) {
          const names = remaining.map(link => link.title).join(", ");
          status.textContent += " " + tr(`Pendientes de confirmar: ${names}.`, `Awaiting confirmation: ${names}.`);
        }
      } catch {
        status.textContent = tr("No se pudieron publicar los vínculos.", "Could not publish the links.");
      } finally {
        button.disabled = false;
      }
    });
    return {button, status};
  }

  function resultActions(resultId, call) {
    const group = node("div");
    const actions = node("div", undefined, "reference-actions");
    const download = node("button", tr("Descargar resultado en ZIP", "Download result as ZIP"), "quiet");
    const keep = node("button", tr("Conservar revisiones del resultado", "Keep result revisions"), "quiet");
    download.type = keep.type = "button";
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const downloadStatus = node("p", undefined, "reference-feedback");
    downloadStatus.setAttribute("role", "status");
    const missing = node("ul", undefined, "reference-list");
    missing.hidden = true;
    download.addEventListener("click", () => downloadArchive(download, downloadStatus, call, "result_bundle", {result_id:resultId}));
    keep.addEventListener("click", async () => {
      keep.disabled = true;
      status.textContent = tr("Conservando revisiones…", "Keeping revisions…");
      missing.hidden = true;
      missing.replaceChildren();
      try {
        const response = await call("result_keep", {result_id:resultId});
        const unavailable = response.files.filter(file => file.state !== "kept");
        const total = response.files.length;
        const saved = total - unavailable.length;
        status.textContent = tr(`Revisiones conservadas: ${saved} de ${total}.`, `Revisions kept: ${saved} of ${total}.`);
        for (const file of unavailable) {
          const label = file.state === "revision_unavailable"
            ? tr("Revisión sin bytes disponibles", "Revision bytes unavailable")
            : tr("No se pudo conservar", "Could not keep");
          const row = node("li", label + " · ");
          const link = node("a", file.title);
          link.href = file.view_url;
          row.append(link);
          missing.append(row);
        }
        missing.hidden = unavailable.length === 0;
      } catch {
        status.textContent = tr("No se pudieron conservar las revisiones.", "Could not keep the revisions.");
      } finally {
        keep.disabled = false;
      }
    });
    const saveSet = node("button", tr("Guardar resultado como conjunto", "Save result as a set"), "quiet");
    saveSet.type = "button";
    const setStatus = node("p", undefined, "reference-feedback");
    setStatus.setAttribute("role", "status");
    const openSet = node("a", tr("Abrir conjunto guardado", "Open saved set"));
    openSet.hidden = true;
    saveSet.addEventListener("click", async () => {
      saveSet.disabled = true;
      openSet.hidden = true;
      setStatus.textContent = tr("Guardando conjunto…", "Saving set…");
      try {
        const response = await call("reference_set_from_result", {result_id:resultId});
        openSet.href = response.set.view_url;
        openSet.hidden = false;
        setStatus.textContent = tr("Conjunto guardado.", "Set saved.");
      } catch {
        setStatus.textContent = tr("No se pudo guardar el conjunto.", "Could not save the set.");
      } finally {
        saveSet.disabled = false;
      }
    });
    const publication = resultPublication(resultId, call);
    actions.append(keep, download, saveSet, publication.button);
    group.append(actions, status, missing, downloadStatus, publication.status, setStatus, openSet);
    return group;
  }

  function referenceSetStudy(projectId, saved, call) {
    const details = node("details");
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const deliveries = node("ul", undefined, "reference-list");
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Cuaderno de destino", "Destination notebook"), "wide");
    const notebook = node("select");
    const submit = node("button", tr("Enviar a Hypatia", "Send to Hypatia"), "wide");
    submit.type = "submit";
    label.append(notebook);
    form.append(label, submit);
    form.hidden = true;
    details.append(node("summary", tr("Enviar pasajes del conjunto", "Send set passages")), status, deliveries, form);
    const args = {project_id:projectId, id:saved.id};
    let destinations = [], loading = false;

    async function read() {
      const result = await call("reference_set_study_passages", args);
      deliveries.replaceChildren(...result.deliveries.map(item => outgoingDeliveryRow(item, call, status, async () => {
        await read();
        status.textContent = "";
      })));
      return result.passage_count;
    }

    async function prepare() {
      if (!details.open || loading) return;
      loading = true;
      form.hidden = true;
      status.textContent = tr("Consultando pasajes del conjunto…", "Looking up set passages…");
      try {
        const count = await read();
        if (!count) {
          status.textContent = tr("El conjunto no tiene pasajes anclados en sus revisiones.", "The saved revisions have no anchored passages.");
          return;
        }
        const catalogue = await call("study_notebooks", {});
        if (catalogue.status !== "available" || !catalogue.notebooks.length) {
          status.textContent = catalogue.status === "available"
            ? tr("Hypatia aún no tiene cuadernos.", "Hypatia has no notebooks yet.")
            : tr("No se pudieron leer los cuadernos de Hypatia.", "Could not read the Hypatia notebooks.");
          return;
        }
        destinations = catalogue.notebooks;
        notebook.replaceChildren(...destinations.map((destination, index) => {
          const option = node("option", destination.title);
          option.value = String(index);
          return option;
        }));
        status.textContent = tr(`Pasajes anclados del conjunto (${count})`, `Anchored set passages (${count})`);
        form.hidden = false;
      } catch {
        status.textContent = tr("No se pudieron preparar los pasajes.", "Could not prepare the passages.");
      } finally {
        loading = false;
      }
    }

    details.addEventListener("toggle", prepare);
    details.addEventListener("atlas:reference-set-edited", prepare);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const destination = destinations[Number(notebook.value)];
      submit.disabled = true;
      status.textContent = tr("Enviando pasajes…", "Sending passages…");
      const unavailable = tr("Hypatia no ha confirmado el envío.", "Hypatia did not confirm the handoff.");
      try {
        const receipt = await call("reference_set_study_send", {...args, notebook:destination.ref, title:destination.title});
        await read();
        status.textContent = receipt.status === "done"
          ? tr("Pasajes del conjunto enviados.", "Set passages sent.") : unavailable;
      } catch {
        status.textContent = unavailable;
      } finally {
        submit.disabled = false;
      }
    });
    return details;
  }

  function referenceSetEntryEditor(saved, projectId, call, onUpdate) {
    const editor = node("details");
    const heading = node("summary", tr("Ordenar y editar referencias", "Order and edit references"));
    const list = node("ol");
    const feedback = node("p", undefined, "reference-feedback");
    feedback.setAttribute("role", "status");
    editor.append(heading, list, feedback);
    let editing = false;

    async function update(button, file, action, position) {
      if (editing) return;
      editing = button.disabled = true;
      feedback.textContent = tr("Guardando referencias…", "Saving references…");
      try {
        const response = await call("reference_set_edit_entries", {
          project_id:projectId, id:saved.id, file:{uri:file.uri, revision:file.revision}, action, position,
        });
        onUpdate(response.set.files);
        paint();
        feedback.textContent = action === "move"
          ? tr("Orden actualizado.", "Order updated.") : tr("Referencia quitada.", "Reference removed.");
        const next = list.children[position]?.querySelector("button:not(:disabled)");
        (next || heading).focus({preventScroll:true});
      } catch {
        button.disabled = false;
        feedback.textContent = tr("No se pudieron guardar las referencias.", "Could not save the references.");
      } finally {
        editing = false;
      }
    }

    function paint() {
      list.replaceChildren(...saved.files.map((file, index) => {
        const item = node("li");
        const actions = node("div", undefined, "reference-actions");
        const up = node("button", tr("Subir", "Move up"), "quiet");
        const down = node("button", tr("Bajar", "Move down"), "quiet");
        const remove = node("button", tr("Quitar referencia", "Remove reference"), "quiet");
        up.type = down.type = remove.type = "button";
        up.disabled = index === 0;
        down.disabled = index === saved.files.length - 1;
        up.addEventListener("click", () => update(up, file, "move", index - 1));
        down.addEventListener("click", () => update(down, file, "move", index + 1));
        remove.addEventListener("click", () => update(remove, file, "remove", index));
        actions.append(up, down, remove);
        item.append(node("strong", file.title), node("p", file.revision, "path"), actions);
        return item;
      }));
      list.hidden = saved.files.length === 0;
    }

    editor.addEventListener("toggle", () => { if (editor.open) paint(); });
    return editor;
  }

  function attachReferenceSets(panel, projectId, call) {
    const section = node("section");
    section.lang = tr("es", "en");
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Nombre del conjunto", "Set name"), "wide");
    const name = node("input");
    label.append(name);
    const save = node("button", tr("Guardar conjunto de referencias", "Save reference set"), "wide");
    save.type = "submit";
    form.append(label, save);
    const feedback = node("p", undefined, "reference-feedback");
    const listing = node("p", undefined, "reference-feedback");
    feedback.setAttribute("role", "status");
    listing.setAttribute("role", "status");
    const searchLabel = node("label", tr("Buscar conjuntos", "Search saved sets"));
    const setQuery = node("input");
    setQuery.type = "search";
    searchLabel.hidden = true;
    searchLabel.append(setQuery);
    const searchFeedback = node("p", undefined, "reference-feedback");
    searchFeedback.setAttribute("role", "status");
    const content = node("ul", undefined, "reference-list");
    const setHeading = node("h3", tr("Conjuntos guardados", "Saved reference sets"));
    setHeading.tabIndex = -1;
    section.append(setHeading, form, feedback, listing, searchLabel, searchFeedback, content);
    panel.append(section);
    const shortcut = node("button", tr("Ir a conjuntos guardados", "Open saved sets"), "quiet");
    shortcut.type = "button";
    shortcut.addEventListener("click", () => {
      panel.open = true;
      const target = searchLabel.hidden ? setHeading : setQuery;
      target.focus({preventScroll:true});
      target.scrollIntoView({block:"center"});
    });
    const browserSearch = globalThis.location?.search;
    const search = browserSearch ? new URLSearchParams(browserSearch) : null;
    let arrival = search?.get("project") === projectId ? search.get("reference_set") : null;
    let loadId = 0, savedRows = [];

    function filterSets() {
      const terms = searchText(setQuery.value.trim()).split(/\s+/).filter(Boolean);
      for (const {saved, row} of savedRows) {
        const fields = [saved.name, ...saved.files.map(file => file.title)];
        const description = searchText(fields.join(" "));
        row.hidden = !terms.every(term => description.includes(term));
      }
      searchFeedback.textContent = terms.length && savedRows.length && savedRows.every(({row}) => row.hidden)
        ? tr("No hay conjuntos que coincidan.", "No saved sets match.") : "";
    }
    setQuery.addEventListener("input", filterSets);

    function referenceSetRow(saved, open) {
      const row = node("li");
      const details = node("details");
      details.open = open;
      const heading = node("summary", saved.name);
      details.append(heading);
      const files = node("ol");
      const fileStates = [], originalStates = [];
      function paintFiles() {
        files.replaceChildren();
        fileStates.length = originalStates.length = 0;
        for (const file of saved.files) {
          const link = node("a", file.title);
          link.href = file.view_url;
          const item = node("li");
          item.append(link);
          if (!file.present_when_saved) item.append(node("p", tr("Revisión no disponible al guardar.", "Revision unavailable when saved."), "muted"));
          const state = node("span", undefined, "muted");
          fileStates.push(state);
          const original = node("p", undefined, "muted");
          original.hidden = true;
          originalStates.push(original);
          item.append(state, original);
          files.append(item);
        }
      }
      paintFiles();
      const actions = node("div", undefined, "reference-actions");
      const copySet = node("button", tr("Copiar conjunto en JSON", "Copy set as JSON"), "quiet");
      const remove = node("button", tr("Quitar conjunto", "Remove set"), "quiet");
      const download = node("button", tr("Descargar conjunto en ZIP", "Download set as ZIP"), "quiet");
      const keep = node("button", tr("Conservar revisiones del conjunto", "Keep set revisions"), "quiet");
      const check = node("button", tr("Comprobar conjunto con los originales", "Check set against originals"), "quiet");
      copySet.type = download.type = keep.type = check.type = remove.type = "button";
      const comparison = node("p", undefined, "reference-feedback");
      comparison.setAttribute("role", "status");
      check.addEventListener("click", async () => {
        check.disabled = true;
        comparison.textContent = tr("Comprobando originales…", "Checking originals…");
        const checkedFiles = saved.files;
        originalStates.forEach(state => { state.hidden = true; });
        try {
          const result = await call("reference_set_check", {project_id:projectId, id:saved.id});
          if (saved.files !== checkedFiles) return;
          const messages = {
            unchanged:tr("Original sin cambios.", "Original unchanged."),
            changed:tr("Original modificado.", "Original changed."),
            missing:tr("Original ausente.", "Original missing."),
            unavailable:tr("No se pudo leer el original.", "Could not read the original."),
          };
          const counts = {unchanged:0, changed:0, missing:0, unavailable:0};
          result.files.forEach((file, index) => {
            counts[file.state]++;
            const state = originalStates[index];
            state.textContent = messages[file.state];
            if (file.state === "changed") {
              const link = node("a", tr("Abrir revisión actual", "Open current revision"));
              link.href = file.current.view_url;
              state.append(" ", link);
            }
            state.hidden = false;
          });
          comparison.textContent = tr(
            `Modificados (${counts.changed}) · Ausentes (${counts.missing}) · Sin cambios (${counts.unchanged})`,
            `Changed (${counts.changed}) · Missing (${counts.missing}) · Unchanged (${counts.unchanged})`);
          if (counts.unavailable) comparison.textContent += tr(` · Sin comprobar (${counts.unavailable})`, ` · Unchecked (${counts.unavailable})`);
        } catch {
          comparison.textContent = tr("No se pudieron comprobar los originales.", "Could not check the originals.");
        } finally {
          check.disabled = false;
        }
      });
      const retention = node("p", undefined, "reference-feedback");
      retention.setAttribute("role", "status");
      keep.addEventListener("click", async () => {
        keep.disabled = true;
        retention.textContent = tr("Conservando revisiones…", "Keeping revisions…");
        const keptFiles = saved.files;
        try {
          const result = await call("reference_set_keep", {project_id:projectId, id:saved.id});
          if (saved.files !== keptFiles) return;
          const messages = {
            kept:tr("Conservada.", "Kept."),
            revision_unavailable:tr("Bytes de la revisión no disponibles.", "Revision bytes unavailable."),
            unavailable:tr("No se pudo conservar.", "Could not keep."),
          };
          result.files.forEach((file, index) => {
            fileStates[index].textContent = " · " + messages[file.state];
          });
          const kept = result.files.filter(file => file.state === "kept").length;
          retention.textContent = tr(`Revisiones conservadas: ${kept} de ${result.files.length}.`,
            `Revisions kept: ${kept} of ${result.files.length}.`);
        } catch {
          retention.textContent = tr("No se pudieron conservar las revisiones.", "Could not keep the revisions.");
        } finally {
          keep.disabled = false;
        }
      });
      download.addEventListener("click", () => downloadArchive(download, feedback, call,
        "reference_set_bundle", {project_id:projectId, id:saved.id}));
      copySet.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(JSON.stringify(saved, null, 2));
          feedback.textContent = tr("Conjunto copiado en JSON.", "Set copied as JSON.");
        } catch {
          feedback.textContent = tr("No se pudo copiar el conjunto.", "Could not copy the set.");
        }
      });
      remove.addEventListener("click", async () => {
        remove.disabled = true;
        try {
          await call("reference_set_remove", {project_id:projectId, id:saved.id});
          feedback.textContent = tr("Conjunto quitado.", "Set removed.");
          await load();
        } catch {
          remove.disabled = false;
          feedback.textContent = tr("No se pudo quitar el conjunto.", "Could not remove the set.");
        }
      });
      const address = new URL(saved.view_url, globalThis.location.href).href;
      const copyLink = copyAddressButton(address, feedback, tr("Copiar enlace al conjunto", "Copy set link"));
      const duplicate = node("button", tr("Duplicar conjunto", "Duplicate set"), "quiet");
      const currentCopy = node("button", tr("Crear copia con las revisiones actuales", "Copy with current revisions"), "quiet");
      duplicate.type = currentCopy.type = "button";
      async function duplicateSet(useCurrent) {
        duplicate.disabled = currentCopy.disabled = true;
        feedback.textContent = tr("Duplicando conjunto…", "Duplicating set…");
        const prefix = useCurrent ? tr("Revisiones actuales de", "Current revisions of") : tr("Copia de", "Copy of");
        const name = Array.from(`${prefix} ${saved.name}`).slice(0, 200).join("");
        try {
          const result = await call("reference_set_copy", {project_id:projectId, id:saved.id, name, use_current:useCurrent});
          globalThis.location.assign(result.set.view_url);
        } catch {
          duplicate.disabled = currentCopy.disabled = false;
          feedback.textContent = tr("No se pudo duplicar el conjunto.", "Could not duplicate the set.");
        }
      }
      duplicate.addEventListener("click", () => duplicateSet(false));
      currentCopy.addEventListener("click", () => duplicateSet(true));
      actions.append(check, keep, duplicate, currentCopy, copyLink, copySet, download, remove);

      const editor = node("details");
      const renameForm = node("form", undefined, "project-filter");
      const renameLabel = node("label", tr("Nuevo nombre", "New name"), "wide");
      const renameValue = node("input");
      renameValue.value = saved.name;
      renameLabel.append(renameValue);
      const rename = node("button", tr("Guardar nombre", "Save name"), "wide");
      rename.type = "submit";
      const renameStatus = node("p", undefined, "reference-feedback");
      renameStatus.setAttribute("role", "status");
      renameForm.append(renameLabel, rename);
      editor.append(node("summary", tr("Cambiar nombre del conjunto", "Rename reference set")), renameForm, renameStatus);
      renameForm.addEventListener("submit", async event => {
        event.preventDefault();
        rename.disabled = true;
        renameStatus.textContent = tr("Guardando nombre…", "Saving name…");
        try {
          const result = await call("reference_set_rename", {project_id:projectId, id:saved.id, name:renameValue.value.trim()});
          saved.name = renameValue.value = heading.textContent = result.set.name;
          filterSets();
          renameStatus.textContent = "";
          editor.open = false;
          (row.hidden ? setQuery : heading).focus();
          feedback.textContent = tr("Nombre del conjunto actualizado.", "Set name updated.");
        } catch {
          renameStatus.textContent = tr("No se pudo guardar el nombre.", "Could not save the name.");
        } finally {
          rename.disabled = false;
        }
      });
      const study = referenceSetStudy(projectId, saved, call);
      const entryEditor = referenceSetEntryEditor(saved, projectId, call, updated => {
        saved.files = updated;
        paintFiles();
        filterSets();
        if (row.hidden) setQuery.focus();
        comparison.textContent = retention.textContent = "";
        study.dispatchEvent(new Event("atlas:reference-set-edited"));
      });
      details.append(files, actions, comparison, retention, editor, entryEditor, study);
      row.append(details);
      return row;
    }

    async function load(openId = arrival) {
      const requestId = ++loadId;
      listing.textContent = tr("Cargando conjuntos…", "Loading sets…");
      try {
        const response = await call("reference_sets", {project_id:projectId});
        if (requestId !== loadId) return;
        let target;
        savedRows = response.sets.map(saved => {
          const row = referenceSetRow(saved, saved.id === openId);
          if (saved.id === openId) target = row.querySelector("summary");
          return {saved, row};
        });
        content.replaceChildren(...savedRows.map(({row}) => row));
        searchLabel.hidden = savedRows.length === 0;
        if (!searchLabel.hidden && document.activeElement === setHeading) setQuery.focus({preventScroll:true});
        filterSets();
        listing.textContent = response.sets.length ? "" : tr("Todavía no hay conjuntos guardados.", "No saved sets yet.");
        if (arrival && panel.open) {
          if (openId === arrival) {
            if (target) {
              target.focus({preventScroll:true});
              target.scrollIntoView({block:"nearest"});
            } else {
              listing.textContent = tr("Este conjunto ya no está disponible.", "This reference set is no longer available.");
            }
          }
          arrival = null;
        }
      } catch {
        if (requestId === loadId) listing.textContent = tr("No se pudieron leer los conjuntos.", "Could not load the sets.");
      }
    }

    form.addEventListener("submit", async event => {
      event.preventDefault();
      const ids = referenceDrafts.get(projectId)?.ids || [];
      if (!ids.length) {
        feedback.textContent = tr("Añade los archivos que quieres guardar.", "Add the files you want to save.");
        return;
      }
      const supplied = name.value;
      save.disabled = true;
      feedback.textContent = tr("Guardando conjunto…", "Saving set…");
      try {
        const result = await call("reference_set_save", {
          project_id:projectId, name:supplied.trim() || tr("Conjunto de referencias", "Reference set"), file_ids:[...ids],
        });
        if (name.value === supplied) name.value = "";
        setQuery.value = "";
        feedback.textContent = tr("Conjunto guardado.", "Set saved.");
        await load(result.set.id);
      } catch {
        feedback.textContent = tr("No se pudo guardar el conjunto.", "Could not save the set.");
      } finally {
        save.disabled = false;
      }
    });
    panel.addEventListener("toggle", () => { if (panel.open) load(); });
    if (panel.open) load();
    else if (arrival) panel.open = true;
    return shortcut;
  }

  function attachProjectBundle(projectId, call) {
    const panel = document.querySelector?.(".context-references");
    if (!panel) return;
    const actions = node("div", undefined, "reference-actions");
    actions.lang = tr("es", "en");
    const button = node("button", tr("Descargar selección en ZIP", "Download selection as ZIP"), "quiet");
    button.type = "button";
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    actions.append(button, status);
    panel.append(actions);
    const savedSetsShortcut = attachReferenceSets(panel, projectId, call);

    status.setAttribute("role", "status");
    button.addEventListener("click", () => {
      const fileIds = referenceDrafts.get(projectId)?.ids || [];
      if (!fileIds.length) {
        status.textContent = tr("Añade los archivos que quieres incluir.", "Add the files you want to include.");
        return;
      }
      return downloadArchive(button, status, call, "project_bundle", {project_id:projectId, file_ids:[...fileIds]});
    });
    return savedSetsShortcut;
  }

  function snapshot() {
    if (!activePanel?.isConnected || !activeDraft?.open) return null;
    return {form:"file_link_source", mode:"create", project_id:activeReferenceProject, fields:{...activeDraft.values}};
  }
  function create({view, call, copy, refresh}) {
    const project=view.project;
    rememberOpened(view);
    attachFileRelink(view, call, refresh);
    attachFileActions(call);
    const savedSetsShortcut = attachProjectBundle(project.id, call);
    let draft=drafts.get(project.id);
    if(!draft){draft={values:defaults(project),open:false,saving:false,requestId:null,error:""};drafts.set(project.id,draft);}
    const panel=node("section",undefined,"external-references");panel.setAttribute("aria-label","Referencias externas del proyecto");
    activePanel=panel;activeDraft=draft;activeReferenceProject=project.id;
    const isCurrent=()=>activeReferenceProject===project.id&&activePanel?.isConnected;
    const heading=node("div",undefined,"file-header"),toggle=node("button",draft.open?"Cerrar formulario":"Añadir referencia externa");toggle.type="button";
    toggle.setAttribute("aria-expanded",String(draft.open));toggle.setAttribute("aria-controls","external-reference-form");
    heading.append(node("h3","Referencias externas del proyecto"),toggle);
    panel.append(heading,node("p","Entradas de sólo lectura que permanecen en su carpeta original. Se muestran en todo el proyecto, independientemente de la carpeta seleccionada.","muted"));
    const form=node("form");form.id="external-reference-form";form.hidden=!draft.open;
    const fields=node("fieldset",undefined,"reference-fields");fields.disabled=draft.saving;
    function field(key,label,tag="input",wide=false){
      const group=node("label",label,wide?"wide":undefined),input=node(tag);input.name=key;
      if(tag==="select")for(const member of project.members){const option=node("option",member);option.value=member;input.append(option);}
      if(key==="app"&&!project.members.includes(draft.values.app)){const old=node("option",draft.values.app+" (ya no participa)");old.value=draft.values.app;input.append(old);}
      input.value=draft.values[key];if(key==="source_path"){input.required=true;input.placeholder="D:\\Documentos\\referencia.txt";}
      if(key==="title")input.maxLength=200;
      input.addEventListener(tag==="select"?"change":"input",()=>{draft.values[key]=input.value;draft.requestId=null;});
      group.append(input);fields.append(group);return input;
    }
    const source=field("source_path","Ruta absoluta del archivo original","input",true);
    const titleInput=field("title","Título (opcional)"),appInput=field("app","Hoard asociado","select");
    fields.append(node("p","Registrar y Comprobar leen el archivo para calcular hash, tamaño y fecha de modificación. No lo copian, modifican ni ejecutan, y no abren ninguna aplicación.","wide muted"));
    const actions=node("div",undefined,"form-actions"),submit=node("button",draft.saving?"Añadiendo…":"Añadir referencia");submit.type="submit";
    const discard=node("button","Descartar borrador","quiet");discard.type="button";
    discard.addEventListener("click",()=>{draft.values=defaults(project);draft.requestId=null;draft.error="";draft.open=false;source.value="";titleInput.value="";appInput.value=project.owner;error.hidden=true;form.hidden=true;toggle.textContent="Añadir referencia externa";toggle.setAttribute("aria-expanded","false");toggle.focus();});
    actions.append(submit,discard);fields.append(actions);form.append(fields);
    const error=node("p",draft.error,"reference-feedback");error.setAttribute("role","alert");error.hidden=!draft.error;form.append(error);panel.append(form);
    toggle.addEventListener("click",()=>{draft.open=!draft.open;form.hidden=!draft.open;toggle.textContent=draft.open?"Cerrar formulario":"Añadir referencia externa";toggle.setAttribute("aria-expanded",String(draft.open));if(draft.open)source.focus();});
    form.addEventListener("submit",async event=>{
      event.preventDefault();draft.saving=true;draft.error="";error.hidden=true;fields.disabled=true;submit.textContent="Añadiendo…";
      draft.requestId ||= crypto.randomUUID();
      try{
        const args={project_id:project.id,source_path:draft.values.source_path,app:draft.values.app,request_id:draft.requestId};
        if(draft.values.title.trim())args.title=draft.values.title.trim();
        const result=await call("file_link_source",args);
        checks.set(result.file.id,{text:"Referencia registrada. El original permanece en su ruta.",busy:false});
        draft.values=defaults(project);draft.open=false;draft.requestId=null;
        if(isCurrent())await refresh();
      }catch(failure){draft.error=failure.message;if(isCurrent()){const current=activePanel.querySelector('[role="alert"]');current.textContent=draft.error;current.hidden=false;}}
      finally{
        draft.saving=false;
        if(isCurrent()){activePanel.querySelector("fieldset").disabled=false;activePanel.querySelector('[type="submit"]').textContent="Añadir referencia";}
      }
    });
    const references=view.files.filter(file=>file.external);
    if(!references.length)panel.append(node("p","Todavía no hay referencias externas registradas en este proyecto.","reference-empty muted"));
    const list=node("ul",undefined,"reference-list");
    for(const file of references){
      const item=node("li"),top=node("div",undefined,"reference-title");
      top.append(node("h4",file.title),node("span","Sólo lectura","muted"));item.append(top,node("p",file.source_path||file.path,"path"));
      item.append(node("p",`${file.app} · ${file.exists?"En su ruta":"No encontrado en disco"}`,file.exists?"muted":"state"));
      const revision=node("p","Revisión registrada: ");revision.append(node("span",file.revision,"path"));item.append(revision,node("p",`Tamaño registrado: ${file.size} bytes. Usa Comprobar para actualizar estos metadatos.`,"muted"));
      const feedback=node("p",checks.get(file.id)?.text||"","reference-feedback");feedback.setAttribute("role","status");
      const buttons=node("div",undefined,"reference-actions"),copyButton=node("button","Copiar ruta original"),check=node("button",checks.get(file.id)?.busy?"Comprobando…":"Comprobar");
      copyButton.type=check.type="button";check.dataset.fileId=file.id;check.disabled=!!checks.get(file.id)?.busy;
      copyButton.addEventListener("click",async()=>{const ok=await copy(file.source_path||file.path);feedback.textContent=ok?"Ruta original copiada.":"No se pudo copiar. Selecciona la ruta y usa Ctrl+C.";});
      check.addEventListener("click",async()=>{
        checks.set(file.id,{text:"Comprobando el archivo original…",busy:true});feedback.textContent=checks.get(file.id).text;check.disabled=true;check.textContent="Comprobando…";
        try{
          const result=await call("file_resolve",{file_id:file.id});
          checks.set(file.id,{busy:false,text:!result.file.exists?"No encontrado en disco. Se conserva la revisión registrada.":result.changed?"El original ha cambiado. Revisión y metadatos actualizados.":"Comprobado. La revisión del original coincide con la registrada."});
          if(isCurrent())await refresh();
        }catch(failure){checks.set(file.id,{busy:false,text:failure.message});feedback.textContent=failure.message;}
        finally{check.disabled=false;check.textContent="Comprobar";if(isCurrent()){const current=activePanel.querySelector(`[data-file-id="${file.id}"]`);if(current){current.disabled=false;current.textContent="Comprobar";}}}
      });
      buttons.append(copyButton,check);item.append(buttons,feedback);list.append(item);
    }
    const upload = fileUpload(project, call, refresh);
    const discovery = fileDiscovery(project, call, refresh);
    const links = familyReferences(project, call);
    const memory = centralMemory(view, call);
    const cards = studyCard(view, call);
    panel.append(list, upload, discovery, links, memory, cards);
    attachProjectShortcuts(project, [
      [tr("Subir archivos", "Upload files"), upload, 'input[type="file"]'],
      [tr("Registro en lote", "Batch registration"), discovery, "select"],
      [tr("Buscar en la familia", "Search across the family"), links, 'input[type="search"]'],
      [tr("Abrir memoria central", "Open central memory"), memory, "select"],
      [tr("Fuentes externas", "External sources"), panel, "button"],
      [tr("Tarjeta de estudio", "Study card"), cards, "input"],
    ], savedSetsShortcut);
    attachPlaybooks(project, view.files, call);
    attachProjectAttention(project.id, call);
    attachProjectHandoffs(project.id, call);
    return panel;
  }


  function familyAddress(reference) {
    return reference.locator ? reference.uri.split("#", 1)[0] + "#" + encodeURIComponent(reference.locator) : reference.uri;
  }

  function refreshOpenFamilyLinks() {
    document.getElementById("atlas-family-links")?.dispatchEvent(new Event("atlas:family-link-saved"));
  }

  const relatedSavers = new WeakMap();

  function offerToSaveRelated(event) {
    const related = event.target;
    if (related.localName !== "hoard-related" || !related.closest("main")) return;
    relatedSavers.get(related)?.remove();
    relatedSavers.delete(related);
    const project = typeof activeProject !== "undefined" ? activeProject : null;
    const items = related.data?.items;
    if (event.detail.state !== "ready" || !project || !items?.length) return;
    const form = node("form", undefined, "project-filter");
    form.lang = tr("es", "en");
    const label = node("label", tr("Relacionado que se va a guardar", "Related item to save"), "wide");
    const choices = node("select");
    for (const [index, item] of items.entries()) {
      const option = node("option", item.title || item.uri);
      option.value = String(index);
      choices.append(option);
    }
    label.append(choices);
    const save = node("button", tr("Guardar relacionado en el proyecto", "Save related item to project"), "wide");
    save.type = "submit";
    const status = node("p", undefined, "reference-feedback wide");
    status.setAttribute("role", "status");
    form.append(label, save, status);
    related.after(form);
    relatedSavers.set(related, form);
    choices.addEventListener("change", () => { status.textContent = ""; });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const item = items[Number(choices.value)];
      choices.disabled = save.disabled = true;
      status.textContent = tr("Guardando relacionado…", "Saving related item…");
      try {
        await call("family_reference_save", {
          project_id:project.id, uri:familyAddress(item), title:(item.title || "").slice(0, 200),
        });
        status.textContent = tr("Relacionado guardado en el proyecto.", "Related item saved to project.");
        if (form.isConnected) {
          refreshOpenFamilyLinks();
        }
      } catch (error) {
        status.textContent = error.message;
      } finally {
        choices.disabled = save.disabled = false;
      }
    });
  }

  function familyLookup(projectId, call, saved) {
    const section = node("section");
    const form = node("form", undefined, "project-filter");
    const label = node("label", tr("Buscar en la familia", "Search across the family"), "wide");
    const term = node("input");
    term.type = "search";
    term.required = true;
    term.maxLength = 200;
    label.append(term);
    const submit = node("button", tr("Buscar en la memoria", "Search central memory"), "wide");
    submit.type = "submit";
    form.append(label, submit);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const list = node("ul", undefined, "reference-list");
    const more = node("button", tr("Ver más resultados", "Show more results"), "quiet");
    more.type = "button";
    more.hidden = true;
    section.append(form, status, list, more);

    let query, offset;
    async function search(start) {
      if (start) {
        query = term.value.trim();
        offset = 0;
        list.replaceChildren();
        more.hidden = true;
      }
      if (!query) return;
      submit.disabled = more.disabled = true;
      list.setAttribute("aria-busy", "true");
      status.textContent = tr("Buscando en la memoria…", "Searching central memory…");
      try {
        const response = await call("family_search", {project_id:projectId, query, offset});
        if (response.state === "unavailable") {
          status.textContent = tr("La memoria central no ha podido contestar.", "Central memory could not answer.");
          return;
        }
        for (const item of response.items) {
          const row = node("li"), address = familyAddress(item);
          const link = node("a", item.title);
          link.href = address;
          row.append(link, node("p", item.app, "muted"));
          if (item.snippet) row.append(node("p", item.snippet, "muted"));
          const save = node("button", tr("Guardar en el proyecto", "Save to project"), "quiet");
          save.type = "button";
          save.addEventListener("click", async () => {
            save.disabled = true;
            try {
              await call("family_reference_save", {project_id:projectId, uri:address, title:item.title});
              save.textContent = tr("Guardado", "Saved");
              await saved(tr("Enlace guardado desde la búsqueda.", "Link saved from search."));
            } catch (error) {
              status.textContent = error.message;
              save.disabled = false;
            }
          });
          row.append(save);
          list.append(row);
        }
        status.textContent = response.state === "cached"
          ? tr("La memoria ha devuelto los últimos resultados disponibles.", "Central memory returned the last available results.")
          : list.childElementCount ? "" : tr("No hay resultados para esta búsqueda.", "No results match this search.");
        offset = response.next_offset;
        more.hidden = offset === null;
      } catch (error) {
        status.textContent = error.message;
      } finally {
        list.removeAttribute("aria-busy");
        submit.disabled = more.disabled = false;
      }
    }

    form.addEventListener("submit", event => {
      event.preventDefault();
      search(true);
    });
    more.addEventListener("click", () => search(false));
    return section;
  }

  function familyReferences(project, call) {
    const project_id = project.id;
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    details.id = "atlas-family-links";
    details.append(node("summary", tr("Enlaces guardados de la familia", "Saved family links")));
    const form = node("form");
    function field(name, label) {
      const field = node("label", label), input = node("input");
      input.name = name;
      field.append(input);
      form.append(field);
      return input;
    }
    const uri = field("uri", tr("Dirección de la familia", "Family address"));
    uri.required = true;
    const title = field("title", tr("Título del enlace (opcional)", "Link title (optional)"));
    title.maxLength = 200;
    const save = node("button", tr("Guardar enlace", "Save link"));
    save.type = "submit";
    form.append(save);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const retry = node("button", tr("Reintentar", "Retry"), "quiet");
    retry.type = "button";
    retry.hidden = true;
    const list = node("ul", undefined, "reference-list");
    details.append(familyLookup(project_id, call, load), form, status, retry, list);

    async function load(message) {
      status.textContent = tr("Cargando enlaces…", "Loading links…");
      retry.hidden = true;
      list.setAttribute("aria-busy", "true");
      try {
        const {references} = await call("family_references", {project_id});
        list.replaceChildren();
        for (const reference of references) {
          const address = familyAddress(reference);
          const row = node("li");
          const link = node("a", reference.title || address);
          link.href = address;
          const remove = node("button", tr("Quitar enlace", "Remove link"), "quiet");
          remove.type = "button";
          remove.addEventListener("click", async () => {
            remove.disabled = true;
            try {
              await call("family_reference_remove", {project_id, uri:address});
              await load(tr("Enlace quitado.", "Link removed."));
              uri.focus();
            } catch (error) {
              status.textContent = error.message;
              remove.disabled = false;
            }
          });
          const line = node("div", undefined, "reference-actions");
          const publish = node("button", tr("Vincular en la memoria", "Link in central memory"), "quiet");
          publish.type = "button";
          publish.addEventListener("click", async () => {
            publish.disabled = true;
            status.textContent = tr("Guardando relación…", "Saving relationship…");
            try {
              const result = await call("family_reference_publish", {project_id, uri:address});
              const messages = {
                linked:tr("Relación guardada en la memoria central.", "Relationship saved in central memory."),
                pending:tr("La publicación del proyecto está pendiente. Puedes reintentar.", "Project publication is pending. You can retry."),
                unavailable:tr("La memoria central no ha confirmado la relación.", "Central memory did not confirm the relationship."),
              };
              status.textContent = messages[result.state] || messages.unavailable;
            } catch (error) {
              status.textContent = error.message;
            } finally {
              publish.disabled = false;
            }
          });
          line.append(link, copyAddressButton(address, status), publish, remove);
          row.append(line);
          list.append(row);
        }
        status.textContent = message || (references.length ? "" : tr("Todavía no hay enlaces guardados.", "There are no saved links yet."));
      } catch (error) {
        status.textContent = error.message;
        retry.hidden = false;
      } finally {
        list.removeAttribute("aria-busy");
      }
    }

    details.addEventListener("atlas:family-link-saved", () => { if (details.open) load(); });
    retry.addEventListener("click", () => load());
    details.addEventListener("toggle", () => { if (details.open) load(); });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        await call("family_reference_save", {project_id, uri:uri.value, title:title.value});
        uri.value = title.value = "";
        await load(tr("Enlace guardado.", "Link saved."));
        uri.focus();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        save.disabled = false;
      }
    });
    return details;
  }

  function centralMemory(view, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    details.append(node("summary", tr("Memoria central", "Central memory")));
    const label = node("label", tr("Elemento que se va a compartir", "Item to share"));
    const select = node("select");
    const project = node("option", tr("Este proyecto", "This project"));
    project.value = "";
    select.append(project);
    const files = node("optgroup"), anchors = node("optgroup");
    files.label = tr("Archivos", "Files");
    anchors.label = tr("Anclas", "Anchors");
    function addOption(group, id, label) {
      const option = node("option", label);
      option.value = id;
      group.append(option);
    }
    for (const file of view.files) addOption(files, "file:" + file.id, file.title);
    if (view.files.length) select.append(files);
    let loadingAnchors = false;
    details.addEventListener("toggle", async () => {
      if (!details.open || anchors.parentNode || loadingAnchors) return;
      loadingAnchors = true;
      try {
        const {anchors:records} = await call("anchor_list", {project_id:view.project.id, limit:500});
        for (const anchor of records) addOption(anchors, "anchor:" + anchor.id, anchor.label);
        if (records.length) select.append(anchors);
      } catch {
        // A later opening can retry loading anchors.
      } finally {
        loadingAnchors = false;
      }
    });
    label.append(select);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const actions = node("div", undefined, "reference-actions");
    const read = node("button", tr("Consultar", "Check"), "quiet");
    const publish = node("button", tr("Publicar referencia", "Publish reference"));
    read.type = publish.type = "button";
    actions.append(read, publish);
    details.append(label, actions, status);
    select.addEventListener("change", () => { status.textContent = ""; });

    async function run(tool) {
      read.disabled = publish.disabled = select.disabled = true;
      status.textContent = tr("Consultando la memoria central…", "Checking central memory…");
      const args = {project_id:view.project.id};
      const [kind, id] = select.value.split(":");
      if (kind) args[kind + "_id"] = id;
      try {
        const result = await call(tool, args);
        const words = {
          available:tr("La referencia está en la memoria central.", "The reference is in central memory."),
          missing:tr("Esta referencia aún no está en la memoria central.", "This reference is not in central memory yet."),
          pending:tr("Publicación pendiente. Puedes reintentar.", "Publication is pending. You can retry."),
          unavailable:tr("La memoria central no ha podido contestar.", "Central memory could not answer.")
        };
        status.textContent = words[result.state] || words.unavailable;
      } catch (error) {
        status.textContent = error.message;
      } finally {
        read.disabled = publish.disabled = select.disabled = false;
      }
    }

    read.addEventListener("click", () => run("memory_status"));
    publish.addEventListener("click", () => run("memory_publish"));
    return details;
  }

  function studyCard(view, call) {
    const details = node("details", undefined, "external-references");
    details.lang = tr("es", "en");
    details.append(node("summary", tr("Crear una tarjeta de estudio", "Create a study card")));
    const form = node("form", undefined, "derived-form");
    function field(tag, label, initial = "") {
      const group = node("label", label, "wide"), control = node(tag);
      control.value = initial;
      group.append(control);
      form.append(group);
      return control;
    }
    const deck = field("input", tr("Asignatura en Hypatia", "Subject in Hypatia"), view.project.name);
    const front = field("textarea", tr("Pregunta", "Question"));
    const back = field("textarea", tr("Respuesta", "Answer"));
    deck.required = front.required = back.required = true;
    const origin = field("select", tr("Referencia de origen", "Source reference"));
    const currentProject = node("option", tr("Este proyecto", "This project"));
    currentProject.value = "";
    origin.append(currentProject);
    for (const file of view.files) {
      const option = node("option", file.title);
      option.value = file.id;
      origin.append(option);
    }
    if (typeof fileDetails !== "undefined" && fileDetails?.projectId === view.project.id) {
      origin.value = fileDetails.file.id;
    }
    const submit = node("button", tr("Crear tarjeta en Hypatia", "Create card in Hypatia"), "wide");
    submit.type = "submit";
    form.append(submit);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    details.append(form, status);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      submit.disabled = true;
      status.textContent = tr("Creando tarjeta…", "Creating card…");
      const args = {project_id:view.project.id, deck:deck.value, front:front.value, back:back.value};
      if (origin.value) args.file_id = origin.value;
      try {
        const response = await call("study_card_create", args);
        if (response.state === "created") {
          status.textContent = tr("Tarjeta creada en Hypatia.", "Card created in Hypatia.");
          front.value = back.value = "";
          front.focus();
        } else {
          status.textContent = tr("No se pudo confirmar la creación de la tarjeta.", "Card creation could not be confirmed.");
        }
      } catch (error) {
        status.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    });
    return details;
  }
  function addCatalogueLinkButton(file, status) {
    const button = node("button", tr("Añadir enlace al proyecto abierto", "Add link to open project"), "quiet");
    button.type = "button";
    button.addEventListener("click", async () => {
      const destination = typeof activeProject !== "undefined" ? activeProject : null;
      if (!destination) {
        status.textContent = tr("Abre un proyecto para añadir el enlace.", "Open a project to add the link.");
        return;
      }
      button.disabled = true;
      status.textContent = tr("Guardando enlace…", "Saving link…");
      try {
        await call("family_reference_save", {
          project_id:destination.id, uri:file.uri, title:file.title.slice(0, 200),
        });
        status.textContent = tr(`Enlace añadido a ${destination.name}.`, `Link added to ${destination.name}.`);
        if (activeProject?.id === destination.id) refreshOpenFamilyLinks();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });
    return button;
  }

  function installCatalogueSearch() {
    const marker = document.getElementById("project-filter-status");
    if (!marker) return;
    const section = node("details", undefined, "external-references");
    section.lang = tr("es", "en");
    section.append(node("summary", tr("Buscar archivos en todos los proyectos", "Find files across projects")));
    const form = node("form", undefined, "project-filter");
    const queryLabel = node("label", tr("Título o ruta", "Title or path"), "wide");
    const query = node("input");
    query.type = "search";
    query.maxLength = 200;
    queryLabel.append(query);
    const filtersPanel = node("details", undefined, "wide");
    filtersPanel.append(node("summary", tr("Filtros", "Filters")));
    function options(label, values) {
      const field = node("label", label, "wide"), select = node("select");
      select.setAttribute("aria-label", label);
      for (const [value, title] of values) {
        const option = node("option", title);
        option.value = value;
        select.append(option);
      }
      field.append(select);
      filtersPanel.append(field);
      return select;
    }
    form.append(queryLabel);
    const sphere = options(tr("Ámbito", "Scope"), [
      ["", tr("Todos", "All")], ["personal", tr("Personal", "Personal")],
      ["work", tr("Trabajo", "Work")], ["freelance", tr("Autónomo", "Freelance")]
    ]);
    const availability = options(tr("Disponibilidad", "Availability"), [
      ["all", tr("Todos", "All")], ["present", tr("En su ruta", "Present")], ["missing", tr("No encontrado", "Missing")]
    ]);
    const submit = node("button", tr("Buscar archivos", "Search files"), "wide");
    submit.type = "submit";
    form.append(submit, filtersPanel);
    const status = node("p", undefined, "reference-feedback");
    status.setAttribute("role", "status");
    const hits = node("ul", undefined, "reference-list");
    const more = node("button", tr("Cargar más", "Load more"), "quiet");
    more.type = "button";
    more.hidden = true;
    const pin = node("button", tr("Fijar búsqueda", "Pin search"), "quiet");
    pin.type = "button";
    pin.hidden = true;
    const pins = node("details");
    const pinsStatus = node("p", undefined, "reference-feedback");
    pinsStatus.setAttribute("role", "status");
    const pinsList = node("ul", undefined, "reference-list");
    pins.append(node("summary", tr("Búsquedas fijadas", "Pinned searches")), pinsStatus, pinsList);
    section.append(pins, form, status, pin, hits, more);
    marker.after(section);
    focusCatalogue = () => {
      section.open = true;
      query.focus();
    };
    document.addEventListener("keydown", event => {
      if (event.defaultPrevented || event.isComposing || event.shiftKey || event.altKey ||
          !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k") return;
      event.preventDefault();
      focusCatalogue();
    });
    let offset = 0, filters;
    const saved = new URLSearchParams(location.search);
    const queryParam = "catalogue";
    const sphereParam = "catalogue_scope";
    const availabilityParam = "catalogue_availability";

    function searchAddress(filters) {
      const address = new URL(location.pathname, location.href);
      address.searchParams.set(queryParam, filters.query);
      if (filters.sphere) address.searchParams.set(sphereParam, filters.sphere);
      if (filters.availability !== "all") address.searchParams.set(availabilityParam, filters.availability);
      return address;
    }

    async function loadPins() {
      pinsStatus.textContent = tr("Cargando búsquedas fijadas…", "Loading pinned searches…");
      try {
        const response = await call("catalogue_pins", {});
        pinsList.replaceChildren();
        for (const savedSearch of response.pins) {
          const row = node("li");
          const link = node("a", savedSearch.query || tr("Todos los archivos", "All files"));
          link.href = searchAddress(savedSearch);
          const labels = [
            savedSearch.sphere && [...sphere.options].find(option => option.value === savedSearch.sphere)?.label,
            savedSearch.availability !== "all" &&
              [...availability.options].find(option => option.value === savedSearch.availability)?.label,
          ].filter(Boolean);
          row.append(link);
          if (labels.length) row.append(node("p", labels.join(" · "), "muted"));
          const remove = node("button", tr("Quitar búsqueda", "Unpin search"), "quiet");
          remove.type = "button";
          remove.addEventListener("click", async () => {
            remove.disabled = true;
            try {
              await call("catalogue_unpin", {id:savedSearch.id});
              await loadPins();
              pins.querySelector("summary").focus();
            } catch (error) {
              pinsStatus.textContent = error.message;
              remove.disabled = false;
            }
          });
          row.append(remove);
          pinsList.append(row);
        }
        pinsStatus.textContent = response.pins.length ? "" : tr("Todavía no hay búsquedas fijadas.", "No pinned searches yet.");
      } catch {
        pinsStatus.textContent = tr("No se pudieron cargar las búsquedas fijadas.", "Could not load pinned searches.");
      }
    }

    pins.addEventListener("toggle", () => { if (pins.open) loadPins(); });
    pin.addEventListener("click", async () => {
      pin.disabled = true;
      status.textContent = tr("Guardando búsqueda…", "Saving search…");
      try {
        await call("catalogue_pin", filters);
        status.textContent = tr("Búsqueda fijada.", "Search pinned.");
        if (pins.open) await loadPins();
        else pins.open = true;
      } catch (error) {
        status.textContent = error.message;
      } finally {
        pin.disabled = false;
      }
    });

    async function search(replace) {
      if (replace) {
        offset = 0;
        filters = {query:query.value, sphere:sphere.value, availability:availability.value || "all"};
        hits.replaceChildren();
        history.replaceState(history.state, "", searchAddress(filters));
      }
      submit.disabled = more.disabled = pin.disabled = true;
      status.textContent = tr("Buscando archivos…", "Looking for files…");
      hits.setAttribute("aria-busy", "true");
      try {
        const result = await call("catalogue_search", {...filters, offset});
        pin.hidden = false;
        for (const file of result.files) {
          const row = node("li");
          const link = node("a", file.title, "path");
          link.href = "/?file=" + encodeURIComponent(file.id);
          const actions = node("div", undefined, "reference-actions");
          actions.append(copyAddressButton(file.uri, status), addCatalogueLinkButton(file, status));
          if (file.exists) actions.append(fileDownload(file));
          row.append(link, node("p", file.project, "muted"), actions, filePreview(file, call));
          if (!file.exists) row.append(node("small", tr("No encontrado en disco", "Missing from disk")));
          hits.append(row);
        }
        offset += result.files.length;
        more.hidden = !result.has_more;
        status.textContent = result.total
          ? tr(`Resultados: ${result.total}.`, `Results: ${result.total}.`)
          : tr("No hay archivos que coincidan.", "No files match.");
      } catch (error) {
        status.textContent = error.message;
      } finally {
        hits.removeAttribute("aria-busy");
        submit.disabled = more.disabled = pin.disabled = false;
      }
    }
    form.addEventListener("submit", event => {
      event.preventDefault();
      more.hidden = true;
      search(true);
    });
    more.addEventListener("click", () => search(false));
    if (saved.has(queryParam)) {
      query.value = saved.get(queryParam);
      sphere.value = saved.get(sphereParam) || "";
      availability.value = saved.get(availabilityParam) || "all";
      section.open = true;
      search(true);
    }
  }


  const RECENT_KEY = "atlas.recent-items";
  let recentItems = [], recentList, recentPanel;

  function showRecentItems() {
    if (!recentList) return;
    recentPanel.hidden = recentItems.length === 0;
    recentList.replaceChildren();
    for (const item of recentItems) {
      const row = node("li"), link = node("a", item.title);
      link.href = item.url;
      row.append(link);
      recentList.append(row);
    }
  }

  function installRecentItems() {
    const marker = document.getElementById("project-filter-status");
    if (!marker) return;
    try {
      recentItems = JSON.parse(localStorage.getItem(RECENT_KEY)) || [];
    } catch {
      recentItems = [];
    }
    recentPanel = node("details", undefined, "external-references");
    recentPanel.lang = tr("es", "en");
    recentList = node("ul", undefined, "reference-list");
    recentPanel.append(node("summary", tr("Abiertos recientemente", "Recently opened")), recentList);
    marker.after(recentPanel);
    showRecentItems();
  }

  function rememberOpened(view) {
    if (!recentPanel) return;
    const project = view.project;
    const opened = [{url:"/?project=" + encodeURIComponent(project.id), title:project.name}];
    if (typeof fileDetails !== "undefined" && fileDetails?.projectId === project.id) {
      const file = fileDetails.file;
      opened.unshift({url:"/?file=" + encodeURIComponent(file.id), title:file.title});
    }
    const next = opened.concat(recentItems.filter(item => !opened.some(open => open.url === item.url))).slice(0, 8);
    if (next.length === recentItems.length && next.every((item, index) =>
      item.url === recentItems[index].url && item.title === recentItems[index].title)) return;
    recentItems = next;
    try {
      localStorage.setItem(RECENT_KEY, JSON.stringify(recentItems));
    } catch {
      // The session still retains recently opened items.
    }
    showRecentItems();
  }

  document.addEventListener?.("hoard-related-state", offerToSaveRelated);
  document.addEventListener?.("DOMContentLoaded", installProjectPins);
  document.addEventListener?.("DOMContentLoaded", installRecentItems);
  document.addEventListener?.("DOMContentLoaded", installCatalogueSearch);
  root.atlasExternalReferences={create,snapshot};
})(typeof globalThis!=="undefined"?globalThis:this);
