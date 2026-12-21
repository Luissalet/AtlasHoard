"use strict";
// What the views share: words in two languages, how a file reads (kind, size, date) and small pieces of the page.
(function (root) {
  // The language of the browser, unless the page came with another than Spanish.
  if (document.documentElement?.lang === "es" && /^en/i.test(root.navigator?.language || "")) document.documentElement.lang = "en";
  const english = () => /^en/i.test(document.documentElement?.lang || "");
  const say = (es, en) => english() ? en : es;
  const make = (tag, props = {}, ...children) => {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") el.className = value;
      else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
      else if (key in el && typeof value !== "string") el[key] = value;
      else el.setAttribute(key, value === true ? "" : value);
    }
    el.append(...children.flat().filter(child => child !== undefined && child !== null && child !== false));
    return el;
  };
  const SVG = "http://www.w3.org/2000/svg";
  const PATHS = {
    text: "M3 4h10M3 7h10M3 10h7M3 13h5", document: "M4 1.8h5.4L12.4 5v9.2H4zM9.2 1.8V5h3.2", table: "M2.5 3.5h11v9h-11zM2.5 6.5h11M2.5 9.5h11M6.2 3.5v9",
    image: "M2.5 3h11v10h-11zM2.5 11l3.2-3.2 2.4 2.4 2-2 3.4 3.3M5.4 5.8h.01", audio: "M2.5 7v2M4.7 5v6M6.9 3v10M9.1 5.5v5M11.3 4v8M13.5 7v2", video: "M2.5 3.5h11v9h-11zM6.8 6v4l3.4-2z",
    mesh: "M8 1.8l5.4 3v6.4L8 14.2l-5.4-3V4.8zM2.6 4.8L8 8l5.4-3.2M8 8v6.2", deck: "M2 3h12v7.6H2zM8 10.6v2.6M5.4 13.4h5.2", link: "M6.6 9.4l2.8-2.8M7.4 4.6l1.4-1.4a2.6 2.6 0 0 1 3.8 3.8l-1.4 1.4M8.6 11.4l-1.4 1.4a2.6 2.6 0 0 1-3.8-3.8l1.4-1.4",
    code: "M5.6 4.4L2 8l3.6 3.6M10.4 4.4L14 8l-3.6 3.6", data: "M3 4.2c0-1.1 2.2-2 5-2s5 .9 5 2-2.2 2-5 2-5-.9-5-2zM3 4.2v7.6c0 1.1 2.2 2 5 2s5-.9 5-2V4.2M3 8c0 1.1 2.2 2 5 2s5-.9 5-2",
    close: "M4 4l8 8M12 4l-8 8", back: "M9.6 3.4L5 8l4.6 4.6", more: "M3.5 8h.01M8 8h.01M12.5 8h.01", list: "M2.5 4h11M2.5 8h11M2.5 12h11", board: "M2.5 2.5h4.6v6.2H2.5zM9 2.5h4.5v4H9zM9 8.6h4.5v4.9H9zM2.5 10.8h4.6v2.7H2.5z", eye: "M1.6 8S4 3.8 8 3.8 14.4 8 14.4 8 12 12.2 8 12.2 1.6 8 1.6 8zM8 6.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z",
    plus: "M8 3v10M3 8h10", play: "M5 3.2v9.6l7.4-4.8z", stop: "M4.5 4.5h7v7h-7z", person: "M8 8.2a2.6 2.6 0 1 0 0-5.2 2.6 2.6 0 0 0 0 5.2zM3 13.6c.6-2.4 2.5-3.6 5-3.6s4.4 1.2 5 3.6", ok: "M3.4 8.4l3 3 6.2-6.8",
  };
  const icon = (name, cls = "") => {
    const svg = document.createElementNS(SVG, "svg"), path = document.createElementNS(SVG, "path");
    svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", "h-ic " + cls);
    path.setAttribute("d", PATHS[name] || PATHS.document); svg.append(path);
    return svg;
  };
  const KINDS = {
    text: ["Texto", "Text", "txt md markdown srt vtt"], document: ["Documento", "Document", "pdf docx odt epub rtf doc"], table: ["Tabla", "Table", "csv tsv xlsx ods parquet"],
    image: ["Imagen", "Image", "png jpg jpeg webp svg gif avif tif tiff heic psd bmp"], audio: ["Audio", "Audio", "wav mp3 ogg oga m4a flac opus"], video: ["Vídeo", "Video", "mp4 m4v webm mov mkv avi"],
    mesh: ["Pieza 3D", "3D model", "stl 3mf glb gltf obj ply step stp blend vox fbx gcode"], deck: ["Presentación", "Presentation", "pptx"], link: ["Enlace", "Link", "url html htm"], code: ["Código", "Code", "py js ts css json"],
    data: ["Datos", "Data", "zip sqlite db"],
  };
  const extension = file => (/\.([a-z0-9]+)$/i.exec(file.relative_path || file.source_path || file.path || "")?.[1] || "").toLowerCase();
  const kindOf = file => { const ext = extension(file); return Object.keys(KINDS).find(kind => KINDS[kind][2].split(" ").includes(ext)) || "data"; };
  const kindName = kind => say(KINDS[kind][0], KINDS[kind][1]);
  const size = bytes => {
    let value = Number(bytes) || 0, unit = 0;
    while (value >= 1024 && unit < 3) { value /= 1024; unit += 1; }
    return new Intl.NumberFormat(english() ? "en" : "es-ES", {maximumFractionDigits:unit && value < 10 ? 1 : 0}).format(value) + " " + ["B", "KB", "MB", "GB"][unit];
  };
  const when = seconds => {
    const date = new Date(seconds * 1000), now = new Date(), lang = english() ? "en-GB" : "es-ES";
    const days = Math.round((new Date(now.toDateString()) - new Date(date.toDateString())) / 864e5);
    const time = date.toLocaleTimeString(lang, {hour:"2-digit", minute:"2-digit"});
    if (days === 0) return say("Hoy", "Today") + ", " + time;
    if (days === 1) return say("Ayer", "Yesterday") + ", " + time;
    return date.toLocaleDateString(lang, {day:"numeric", month:"short", ...(date.getFullYear() !== now.getFullYear() ? {year:"numeric"} : {})}).replace(".", "");
  };
  const plain = value => String(value || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

  // Dark or light, kept in this browser.
  try { const kept = localStorage.getItem("hoard.theme"); if (kept) document.documentElement.dataset.theme = kept; } catch { /* a private window */ }
  const shade = () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("hoard.theme", next); } catch { /* a private window */ }
  };
  addEventListener("pointermove", event => { const b = event.target.closest?.(".h-btn"); if (b) b.style.setProperty("--x", event.clientX - b.getBoundingClientRect().x + "px"); }, {passive:true});
  if (english()) {
    for (const el of document.querySelectorAll?.("[data-en]") || []) el.textContent = el.dataset.en;
    for (const el of document.querySelectorAll?.("[data-en-label]") || []) for (const name of ["aria-label", "title", "placeholder"]) if (el.hasAttribute(name)) el.setAttribute(name, el.dataset.enLabel);
  }
  // Words of the older forms, written once in Spanish and read in the language of the page.
  const EN = {
    "Registrar archivo":"Register file", "Archivo guardado dentro del proyecto":"File saved inside the project", "Ruta del archivo ya guardado. Atlas lee sus bytes para registrar la revisión; no modifica su contenido.":"Path of the saved file. Atlas reads it to record its revision and does not change it.",
    "Título descriptivo (opcional)":"Title (optional)", "Identifica el archivo en Atlas; no cambia su nombre ni su ruta. Vacío: se utiliza el nombre del archivo.":"Names the file in Atlas, not on the disk. Empty: the name of the file.",
    "Si esta ruta ya está registrada, se actualiza su revisión y se conservan el título y la aplicación anteriores.":"If the path is already registered, its revision is updated and its title and app are kept.",
    "Registrando…":"Registering…", "Registrar":"Register", "Cancelar":"Cancel", "Registro confirmado":"Registered", "Datos del proyecto":"Project data", "Nombre, objetivo y organización":"Name, goal and members", "Nombre":"Name",
    "Otros Hoards que participan":"Other apps taking part", "Objetivo (opcional)":"Goal (optional)", "Estado":"State", "En curso":"Active", "Archivado":"Archived", "Archivar conserva los archivos y permite reactivar el proyecto desde esta misma ficha.":"Archiving keeps the files, and the project can be active again from here.",
    "Añadir un Hoard prepara su carpeta. Retirarlo restringe su acceso por la API; sus archivos y carpetas se conservan.":"Adding an app prepares its folder. Taking it out limits its access; its files and folders stay.", "Guardar cambios":"Save changes", "Guardando…":"Saving…", "Descartar cambios":"Discard changes",
    "Preparar referencias":"Prepare references", "Elige archivos de todo el proyecto, en el orden que quieras compartirlos. Los filtros y las carpetas no cambian esta selección.":"Choose files of the whole project, in the order to share them.", "Archivo registrado":"Registered file", "Selecciona un archivo…":"Choose a file…",
    "Añadir a la selección":"Add to the selection", "Quitar":"Remove", "Sin archivos, se preparan sólo los datos del proyecto.":"With no files, only the project data is prepared.", "Preparar JSON":"Prepare JSON", "Preparando referencias…":"Preparing references…",
    "Preparar lee los originales para actualizar hash, tamaño y fecha de modificación de los archivos elegidos. No los modifica ni abre aplicaciones. El JSON contiene referencias y metadatos, no el contenido de los archivos.":"Preparing reads the originals to update their hash, size and date. The JSON holds references, not the content of the files.",
    "Referencias preparadas":"References ready", "Copiar JSON":"Copy JSON", "Descargar JSON":"Download JSON", "Ver texto JSON completo":"See the whole JSON", "Respuesta JSON de Atlas":"Atlas JSON answer", "Sin objetivo indicado.":"No goal set.",
    "Resultados reutilizables":"Reusable results", "Registrar resultado":"Register result", "Archivo de salida":"Output file", "Selecciona la salida ya registrada":"Choose the registered output", "Archivos de origen":"Source files", "Operación":"Operation", "Versión de la operación":"Operation version", "Modelo y opciones (opcional)":"Model and options (optional)",
    "Revisión del modelo":"Model revision", "Opciones de la receta (objeto JSON)":"Recipe options (JSON object)", "Registrar revisiones actuales":"Register the current revisions", "Declara que esta salida se obtuvo con la versión actual de los orígenes. Si cambiaron desde que la generaste, vuelve a generarla antes. Atlas registra la relación; no ejecuta la operación.":"States that this output came from the current version of its sources. If they changed since, make it again first.",
    "Todavía no hay resultados registrados. Guarda y registra tu salida en Archivos; después vincúlala aquí con sus orígenes y receta.":"No results recorded yet. Register the output in Files, then link it here to its sources and recipe.", "Pendiente de comprobar":"Not checked", "Ver orígenes y receta":"See sources and recipe", "Salida":"Output", "Revisión de salida registrada":"Recorded output revision",
    "Revisión de origen registrada":"Recorded source revision", "Receta completa":"Whole recipe", "Comprobar ahora":"Check now", "Comprobando archivos…":"Checking files…", "Copiar ruta de salida":"Copy output path", "Reintentar":"Retry",
    "Añadir referencia externa":"Add external reference", "Cerrar formulario":"Close the form", "Ruta absoluta del archivo original":"Full path of the original file", "Título (opcional)":"Title (optional)", "Hoard asociado":"App", "Añadir referencia":"Add reference", "Añadiendo…":"Adding…", "Descartar borrador":"Discard draft",
    "Registrar y Comprobar leen el archivo para calcular hash, tamaño y fecha de modificación. No lo copian, modifican ni ejecutan, y no abren ninguna aplicación.":"Registering and checking read the file to compute its hash, size and date. They never copy, change or run it.", "Sólo lectura":"Read only", "Copiar ruta original":"Copy original path", "Comprobar":"Check", "Comprobando…":"Checking…", "Revisión registrada: ":"Recorded revision: ",
  };
  const word = text => english() && Object.hasOwn(EN, text) ? EN[text] : text;
  root.atlasLook = {word, say, english, make, icon, kindOf, kindName, extension, size, when, plain, shade};
})(typeof globalThis !== "undefined" ? globalThis : this);
