# Atlas's Hoard

Local shared storage for the Hoard family: ordinary project folders that hold shared live files and each application's native files.

[Leer en español](README.es.md)

## What it is

Atlas's Hoard gives projects a common place on disk. Every member application of a project resolves the same original path by file ID, so registering a PNG never copies or edits it, and the originals stay openable with their normal paths even when Atlas is stopped. Metadata (projects, file IDs, revisions, anchors, derived results) lives separately in `data/`. Membership governs the API, not Windows permissions: a process with access to the disk can open the files; Atlas is not a sandbox.

```text
HoardStorage/
  autumn-collection-<id>/
    shared/
      cover.png
      references.pdf
    hoards/
      writer/
      lumiere/
      prospero/
```

Applications keep their own databases. Atlas tracks live paths and updates recorded revisions when a file is registered, resolved or explicitly checked. The storage and metadata run locally.

## What it does

**The page**
- On the left, the projects with their filter, the pinned and recent ones, and the search across projects. In the middle, the open project with **Files**, **Jobs**, **Results** and **Anchors**. On the right, the detail of the chosen file or of the project.
- Files show as a list, sorted by any column, or as a board with the content of each one. The filter looks at name and path while you type, together with the folder and whether they are in place.
- Opening a file (double click or Enter) shows a text on paper, edited right there, a table changed cell by cell (`atlas_table_edit`), and anything else at its size. Every save can be undone. What an app proposes shows in its sentence or its cell.
- **Space** previews what is chosen and **Ctrl+K** holds the actions of Atlas, the search of files and projects, and what the chosen thing can be turned into. Files are dragged to other apps, to the tray, or from the desktop into the project. Ctrl or Shift choose several.
- Light and dark, in Spanish or English after the browser, and on a phone one panel at a time.

**Projects**
- Create a project with a name, an owner, an optional goal, a scope and the IDs of the participating Hoards. Each participant gets a native folder under `hoards/`.
- **Editar proyecto** changes the name, goal, participants and active or archived state. Atlas sends only changed fields. Drafts survive closing the editor and in-page refreshes. Renaming or archiving keeps paths, file IDs and revisions stable. Removing a participant keeps its folder and files.
- A sidebar search filters projects by name and goal (all words, ignoring case and accents), state and sphere, without losing open forms.

- **Pinned projects** keeps direct links to projects in the sidebar. Pin or unpin the open project from its detail or with Ctrl+K.
- **Recently opened** keeps direct links to projects and file cards in the same browser.
- **Project items to review** lists missing registered files and reusable outputs affected by a missing file or a changed recorded revision. Result links open the exact input and output revisions.
- The detail of the project gathers what there is **to review**, the ways to **bring files in** and what **prepares and links** them. **Unconfirmed sends** opens the handoffs with that filter. **Open saved sets** opens the panel and focuses its search when there are sets.

**Files**
- **Upload files to Shared** adds one or more files from the browser and registers each finished upload. If the name is already in use, Atlas selects an available name.
- **Registrar archivo** takes a relative path such as `shared/cover.png` and an optional descriptive title. Registering an existing path keeps its ID and refreshes the revision. Files get an ID, a `hoard://atlas/file/<id>` URI, a SHA-256 revision and a size.
- The detail of a file shows its preview, type, size, path, application and revision. **Copy address** copies its URI. **Read again** reads the original and refreshes the registered metadata (a missing file keeps its last registered revision, shown as such). Hash inspection is limited to 512 MiB per file; larger files can still be used in the project folders.
- **Sources and derived files** in the file card opens the registered inputs and outputs, with the operation and version of each result. **Publish dependency** links an output to its source in central memory and includes their exact revisions. **Publish result links** publishes all source links from project items to review or a revision's outputs.
- **Download original** saves the registered file to your device from the search result or the file card.
- **Image preview** displays a browser-supported image from its search result or file card. The image loads when the preview opens. In **Revisions and their outputs**, the image preview displays the selected revision.
- **Keep result revisions** saves the available bytes for the output and all recorded sources in one step. It lists any revisions it could not keep and links to their file cards.
- **Download result as ZIP**, from project items to review or a revision's outputs, includes the recorded revisions of the output and its sources. The manifest includes the recipe and identifies unavailable revisions. **Save result as a set** gathers its exact references and opens the saved set from the result.
- **Save reference set** keeps a named selection in order with the revisions observed when it was saved. From **Saved reference sets**, open each revision, copy the set as JSON, download its available revisions as a ZIP, or remove it. The ZIP manifest lists revisions whose bytes are unavailable. **Check set against originals** identifies changed or missing files and links to the current revision of changed originals. **Keep set revisions** saves the bytes that are still available in one step and reports each file's status. **Copy set link** opens and focuses that set in its project. **Search saved sets** filters saved sets by name or file title. **Rename reference set** preserves the link and saved revisions. **Order and edit references** changes the order or removes a revision from the set. **Duplicate set** opens an independent copy with the same revisions in order. **Copy with current revisions** takes the available originals at their latest revision. For missing originals, the copy keeps the saved revision and indicates whether its bytes are still available.
- **Download selection as ZIP** uses the files selected under **Prepare references**. The archive includes the available originals and a manifest with fingerprints and missing files.
- **Project handoffs** brings together the project's sent and received items. Filter to unconfirmed sends, resume them from the project and open the exact file revision or receiving app. **Search handoffs** filters by file, source, destination, or label. **Resume visible handoffs** checks or resumes the matching unconfirmed requests together. **Save received files as a set** gathers the visible deliveries with their confirmed revisions. **Add receipts to a saved set** appends the missing exact revisions to an existing set. **Copy handoffs link** opens that project with the chosen search and filter.
- **Family handoffs** shows pending, unconfirmed and completed sends from the file. Check or resume the same request after returning to the card, and open the confirmed result.
- **Deliveries from other apps** shows the source and confirmed fingerprint of each received file. A family app can confirm an already uploaded file and recover the same receipt. **Save source to the project** adds the source link and locator to the project's family references from the file or project handoff view. **Publish source to memory** links the file to its origin using the received revision and the source locator supplied by the app. Design table receipts also show the exact design revision, its link and the column names.
- **Revisions and their outputs** shows the observed file fingerprints, the results built from the selected revision, and a download when its bytes are still available. **Keep revision** saves those bytes in Atlas storage so the exact download survives edits to the original. **Copy revision link** opens the selected fingerprint and its outputs directly in Atlas. **Add revision to a set** appends the chosen version to a saved selection.
- **Create and open working copy** registers fresh shared bytes from the selected revision. The source revision and the new file link to each other. **Publish copy origin** shares that exact revision with central memory.
- **Compare revisions** shows added and removed lines from two available text revisions. A notice identifies a partial comparison or missing bytes.
- **PDF preview** shows the first page from a search result or file card when PyMuPDF is available. It can also open the entire PDF in a new tab. In **Revisions and their outputs**, both actions use the selected revision's bytes.
- **Table preview** shows the header and first rows of a CSV or TSV from a search result or the file card. In **Revisions and their outputs**, the table preview reads the selected revision.
- **Text preview** shows the beginning of a registered UTF-8 or UTF-16 file from a search result or its file card. **Preview this revision** reads the version selected in **Revisions and their outputs** and indicates when the sample is partial. **Preview lines** reads a numbered range anywhere in that revision and shows the total line count.
- **Relink moved file** opens from a missing file card. It updates the location of a renamed or moved file inside the project while keeping its URI, anchors and revision history.
- **What depends on this file** lists what was made from a registered file: reusable results, working copies, the datasets and notebooks it was sent to, and the figures, stories and models made from them, with the documents each figure reached. After a change it names the ones left behind, keeps those the change does not affect, and leaves out work in other projects. One button sends the current revision to Nightingale with the schema used last time (`atlas_file_impact`).
- **Jobs** turns a finished job into a recipe with named inputs, ordered steps and outputs that can be checked (`atlas_playbook_from_project`, `atlas_playbook_save`). Starting it with other files creates a folder with one subfolder per step and an `ENCARGO.md` guide. Each output is checked for format, columns, rows or text before it counts, and the job resumes at the next step. If an input changes, only the steps that used it ask to be done again (`atlas_playbook_start`, `atlas_run`, `atlas_run_step_done`).
- **Register files from a folder** finds unregistered files in a shared or native folder. Select several to register in one operation. Each file keeps its own result, so files that still need attention remain selected.
- **Find files across projects** searches registered references in all available projects from the sidebar, filters by scope or availability, and opens the exact file card. **Copy address** copies its family reference. **Add link to open project** saves the address in a project while the file remains in its original folder. The browser address retains the search and active filters when you go back from a result.
- **Find files across projects** also opens with **Ctrl+K** or **⌘K** from any view.
- **Pinned searches** keeps catalogue queries and their filters in Atlas. Pin a search from its results and open or remove it from the pinned list.
- Search registered files by title or path (all words, ignoring case and accents), by shared or native folder and by presence. This searches registered metadata, not file contents or unregistered folders.
- **External source references** (**Añadir referencia externa**): a file that must stay in another folder is linked read-only; Atlas records its absolute path, size and SHA-256 without copying it. **Comprobar** refreshes the revision, **Copiar ruta original** copies the path. Linked sources can be inputs of derived results but never outputs. `atlas_file_import` is the explicit one-time copy for the operator (it never overwrites and needs a file system with hard links). See [docs/EXTERNAL-SOURCES.md](docs/EXTERNAL-SOURCES.md).

**Reusable results**
- Atlas stores references to results already produced by the applications that do the OCR, transcription, indexing or inference. In **Resultados reutilizables**, **Registrar resultado** links a registered output to its source files and recipe. Each saved entry shows its source and output revisions and full recipe. **Comprobar ahora** checks those revisions against the files on disk.
- Lookup takes a project, source IDs and a recipe. A hit requires matching source and output hashes and the exact recipe, with an operation and version plus options and a model revision when applicable. Publishing records the source revisions used to produce the output. If those revisions differ from the current ones, Atlas rejects publication.

**Jobs that do themselves**
- A step of a recipe can say what it makes (`make: {"to": "deck/pptx"}`): starting the job asks the Hub for the conversion, brings the result to the step's folder, checks it and goes on with the next step. The job stops at a step for a person or at a problem, and goes on from there (`atlas_run_work`). `atlas_step_options` lists what the family can make from a file or a kind of material.
- A followed job looks at its inputs: when one changes, only the steps that used it are done again, over the same files. The outputs they replace stay among the revisions.

**From other apps and back**
- Anything another app holds can be saved in a project (`atlas_material_save`): a document, a picture, a recording, a piece, a text or a link. The file keeps the address and revision it came from, and the same content is not saved twice.
- Projects, files, jobs and marked passages can be looked at and taken from the Hub, each as what it is: a photo is an image, a CSV a table, a DOCX also Markdown (`x-family.materials`).

**Changes an app proposes**
- An app can change a text, a table or a project's details without touching them: each sentence, cell, row or detail is kept apart with its value before and after, to keep or discard one by one, and any decision can be undone. What an assistant writes at once is also noted sentence by sentence and cell by cell, and the Hub's Changes page takes it back without touching what you edited later.
- `atlas_file_write` replaces the text of a file in its encoding and keeps the revision it had. In a table, only the rows that change are written.

**Multimodal anchors**
- Mark a precise place in a registered file revision: text range, spreadsheet cells, PDF page and rectangle, image region, audio/video time range, 3D part (GLB, glTF, OBJ or STL) or code symbol, with comments.
- When a new revision is registered or refreshed, Atlas re-locates every anchor and records it as intact, moved, changed or lost for that revision; anchors and comments stay pinned to the revision they were made on. The project's **Anclas / Anchors** tab lists them per file and revision and creates text, cell, PDF and other anchors from form fields. PDF text positions and the page of the preview need the optional packages of `pip install ".[documents]"`. See [docs/ANCHORS.md](docs/ANCHORS.md).

**Context**
- `atlas_context` builds a bounded context with the project goal, scope, participants and up to twenty selected file references. It refreshes their revisions and returns metadata. The `trust` field tells the agent to use file contents strictly as working material and excludes them as a source of instructions.
- In **Archivos**, **Preparar referencias** lets you select registered files from the project, including external references, and copy or download the JSON returned by Atlas. With an empty selection it exports only project context.

## How to run it

On Windows, open **Iniciar Atlas's Hoard.cmd**, or run:

```sh
git clone https://github.com/Luissalet/AtlasHoard.git
cd AtlasHoard
python -m atlas_hoard   # http://127.0.0.1:5203
```

On Linux and macOS, use `python3` instead of `python`.

The local server requires Python 3.11+ and runs on the standard library. The interface is in Spanish and in English, after the language of the browser. The server listens on loopback at `http://127.0.0.1:5203` by default. Use `--port PORT` to change the port, `--data-dir PATH` to choose another metadata directory, and `--no-browser` to start without opening a browser.

`--root PATH` sets the shared storage location, which is remembered in the metadata directory. On Windows the default is `HoardStorage` under the development directory when that directory exists. Otherwise it is `HoardStorage` in the user's home directory. Keep the existing root for an installation with projects unless you migrate its files.

1. Create a project and type the IDs of the participating Hoards.
2. Copy the **Compartidos** path and save your file there with any editor.
3. Register it by relative path, for example `shared/cover.png`.
4. Participants resolve the same file by ID; nobody receives a copy.

## Connection with Faustus and the Hub

The Hub integration is declared in `faustus-plugin.json`. Atlas uses the caller identity supplied by the Hub to check project access. The Python family client is `hoard_link.fam_workspace`. Atlas exposes `GET /api/health` for readiness and authenticated `GET /api/status`, `GET /api/agent/tools` and `POST /api/agent/call` for status, discovery and calls. File results carry `path`, `uri`, `project_id` and the SHA-256 `revision` in their file metadata.

The stdio MCP bridge is `mcp_server.py`. It connects to the local HTTP server through `ATLAS_URL` (defaults to `http://127.0.0.1:5203`) and uses the Atlas token file set by `ATLAS_TOKEN_FILE` (defaults to `data/mcp-token` next to the bridge). Match both values to the instance when changing its port or metadata directory.

The family connection reads `HOARD_HUB_URL`. Its events use the Atlas token file by default. Set `HOARD_TOKEN_FILE` for the event credential path and `HOARD_EVENTS=0` to disable those events.

Tools, by group:
- Projects: `atlas_projects` (optional `query`, `state`, `sphere`), `atlas_project`, `atlas_project_create`, `atlas_project_update` (merges only the fields it receives), `atlas_location`, `atlas_context`.
- Files: `atlas_file_register`, `atlas_file_upload`, `atlas_file_download`, `atlas_file_lineage`, `atlas_file_preview`, `atlas_file_relink`, `atlas_file_resolve`, `atlas_files_search`, `atlas_catalogue_search`, `atlas_files_discover`, `atlas_files_register_batch`, `atlas_file_link_source`, `atlas_file_import`, `atlas_file_text`, `atlas_file_write`, `atlas_table_edit`.
- Derived results: `atlas_derived_lookup`, `atlas_derived_publish`, `atlas_derived_results`.
- Anchors: `atlas_anchor_create`, `atlas_anchor_get`, `atlas_anchor_list`, `atlas_anchor_resolve`, `atlas_anchor_comment`.

Tools whose schema includes `request_id` accept it as an optional value. Reusing the same ID with identical arguments returns the original persistent receipt for that caller. The receipt covers one Atlas mutation. A transaction that spans multiple services requires separate coordination.

**Faustus assistant.** The shared Hoard Link button opens the family's Faustus panel. Faustus runs the conversation, model and tools. Set `ATLAS_FAUSTUS_URL` to direct Atlas's panel relay to a particular Faustus endpoint. The shared configuration also reads `HOARD_FAUSTUS_URL` and `HOARD_FAUSTUS_TOKEN`.
- The panel receives metadata for the open project, up to 50 file references, the current folder and tab, project filters and any open file details or search result summary.
- Open forms can share draft fields through the `atlas:context-request` event (project creation and editing, file registration, external references, reference export and reusable results). After a turn the app refreshes the project in place, keeping focus and the cursor in the project editor or file registration form.
- The relay is mounted under `/api/copilot/*` (session or token required, except the launcher script) and the page script is served at `/copilot-context.js`. The content security policy stays strict.
- `GET /api/copilot/info` serves local metadata and the last known destination. The launcher requests `?recheck=1` when the panel opens to discover the current destination.

**Related across the family.** At the end of the detail of a project or a file, **Relacionado en la familia** lists what the other Hoards know about the project (saved links, meeting minutes, documents...), grouped by app; each entry opens the exact place in its app (keyboard: arrows, Home, End, Enter). The page sends only the project's URI (`hoard://atlas/project/<id>`). The server builds the question from the stored project name and goal and always asks in the project's own sphere, whatever the request carries; `title`, `text` and `scope` from the page are ignored. The standard-library server answers `GET /api/family/related?uri=` (or `?project=<id>`) and `GET /api/family/related/open?uri=&locator=` behind the same session or token check as the rest of the API, and serves the shared `<hoard-related>` element at `GET /api/family/related.js` without a session (it is a static script). The memory gets 1.5 s; a slow or absent memory gives a short notice with **Reintentar** and never holds a request thread longer. App icons from the hub are left out (the page's policy only loads images from Atlas itself), so each app shows its initial. The page asks nothing when it carries `data-private`.

**Central memory.** Open **Central memory** in the project view to look up or publish its reference, or that of a registered file or anchor. Atlas shares the stable address, title and scope and keeps existing cards.

**Datasets by revision.** In **Revisions and their outputs**, open **Send table revision** and choose the row key of a CSV or TSV. Atlas keeps the bytes and links the confirmed dataset to that revision.

**Datasets.** From a tabular file card, use **Create dataset in Nightingale** to send the original. The source card and the project's saved references keep direct links to the datasets. **Publish source link** records the connection from a dataset to this file in central memory.

**Anchored passages.** Open **Send anchored passages** on a file card, choose a notebook and select the passages in the order to send them. Atlas keeps each anchor's original revision and the confirmed notebook link. **Send set passages** sends the passages from its saved revisions in order and keeps the receipt in the set. **Send passages from this revision** shows the anchors and confirmed notebooks for the selected revision.

**Notebook sources.** Use **Add notebook source** from a file card to register the original with a subject in Hypatia. Hypatia reads it in place and handles indexing.

**Study cards.** Create a card in Hypatia from the project or a registered file. The card keeps a link to its Atlas source.

**Family links.** **Link in central memory** publishes the relationship from the project to a saved address and includes its locator in the relationship label. Save a suggestion from the related panel to keep its exact address and title on the project. Search central memory in the project scope. Open a match directly or save it to the project from the result. Save a family address under **Saved family links** to keep it on the project and reopen the same element and location. Other apps can save an address with `atlas_family_reference_save`. A `hoard://<app>/<type>/<id>` written in a project's goal, a file's card or an anchor's comments becomes a link «app · title» that opens the exact place in its app (the standard-library server answers `GET`/`POST /api/family/open`, `/api/family/open/describe` behind its session and serves `/api/family/uri-links.js`). Identifiers and a file's own reference stay plain text. An unknown or foreign project or file is declined on purpose by the related panel's route (no Retry).

**Open by URI.** Family addresses open a shared project, a registered file, an anchor or a saved derived result. Atlas selects and highlights the addressed item in its project.

**Skills.** The manifest requests `shared-project-files`, `revision-aware-media` and `verification-loop` from the family's skill library. When skills are available, the stdio bridge offers prompts and the tools `skills_list`, `skill_read`, `skills_library` and `skills_assign`. Use `HOARD_SKILLS=0` to turn off this integration for the bridge.

## Project layout

| Path | Contents |
|---|---|
| `atlas_hoard/` | server, store, anchors, contracts, related across the family (`family_related.py`) |
| `atlas_hoard/ui/` | web interface |
| `atlas_hoard/hoard_link/` | vendored family library (keeps its licence and attribution) |
| `mcp_server.py` | stdio MCP bridge |
| `faustus-plugin.json` | plugin manifest |
| `docs/` | anchors and external source references (English and Spanish) |
| `tests/` | Python and JS tests |
| `data/` | metadata and token (not tracked) |

## Tests

Install the Python test extras in a development environment and use Node.js for the JavaScript tests.

```powershell
python -m pip install ".[test]"
python -m pytest tests
node --test tests/copilot-context.test.mjs tests/anchors-ui.test.mjs tests/external-references.test.mjs
```

Tests use isolated folders and synthetic data.

## Licence

MIT.

The read-only `atlas_link_health` tool takes no arguments. It returns the app ID and version through the authenticated HTTP tool call without reading projects.
