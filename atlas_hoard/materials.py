"""The projects, files and jobs Atlas holds, their preview and their exports (``x-family.materials``), over the standard
library server. A file is offered as what it is: a photo is an image, a CSV a table."""

import asyncio
from contextvars import ContextVar
import json
import mimetypes
import os
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlsplit

from .file_text import decode
from .hoard_link import fam_materials as fm
from .store import StoreError

TEXT_OF = {".docx", ".odt", ".rtf", ".epub", ".html", ".htm"}
MANIFEST = Path(__file__).resolve().parents[1] / "faustus-plugin.json"
_formats = ContextVar("atlas_file_formats", default=None)


def file_formats(path):
    own = fm.type_of_file(path)
    formats = [own] if "/" in own else []
    if Path(path).suffix.lower() in TEXT_OF:
        formats.append("text/markdown")
    return formats


def size_text(size):
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" or size >= 10 else f"{size:.1f} {unit}".replace(".", ",")
        size /= 1024


class Materials(fm.Provider):
    def __init__(self, store):
        super().__init__("atlas", self.list_things, self.look, self.export, str(MANIFEST))
        self.store = store

    def kinds(self):
        known, formats = super().kinds(), _formats.get()
        return {**known, "file": {**known.get("file", {"type": "document"}), "formats": formats}} if formats is not None else known

    async def things(self, params):
        """A file is what it holds, so ``type=image`` looks at each one and not at its class."""
        types = [t for t in (params.get("type") or "").split(",") if fm.is_type(t)]
        if not types:
            return await super().things(params)
        status, body = await super().things({**{k: v for k, v in params.items() if k != "type"}, "limit": str(fm.MAX_THINGS)})
        if body.get("ok"):
            limit = int(params["limit"]) if str(params.get("limit") or "").isdigit() else fm.DEFAULT_THINGS
            rows = [r for r in body["things"] if any(fm.fits(have, t) for t in types for have in (r["type"], *r["formats"]))]
            body.update(things=rows[:limit], more=len(rows) > limit)
        return status, body

    async def material(self, uri, wanted="", raw=False):
        ref = fm.parse_uri(uri)
        if ref is not None and ref.kind == "file":
            try:
                _formats.set(file_formats(self.file(ref.id)["path"]))
            except StoreError:
                return 404, {"ok": False, "reason": "not_found"}
        return await super().material(uri, wanted, raw)

    def file(self, file_id):
        with self.store._lock:
            row, project = self.store._file(file_id, "hub")
            return self.store._file_view(row, project)

    # ---- things
    def list_things(self, q):
        out, store = [], self.store
        with store._lock:
            projects = {r["id"]: r for r in store.db.execute("SELECT * FROM projects")}
            if q.wants("project"):
                tally = {r["project_id"]: r for r in store.db.execute("SELECT project_id, COUNT(*) AS n, MAX(updated) AS at FROM files GROUP BY project_id")}
                for p in projects.values():
                    if q.id and p["id"] != q.id:
                        continue
                    has = tally.get(p["id"])
                    n = has["n"] if has else 0
                    out.append(fm.thing("project", p["id"], p["name"], created=p["created"], updated=max(p["created"], has["at"] if has else 0),
                                        revision=f"{n}-{int(has['at']) if has else 0}-{abs(hash((p['name'], p['goal'], p['state']))) % 10**8}",
                                        summary=f"{n} {'archivo' if n == 1 else 'archivos'}" + (f", {p['goal']}" if p["goal"] else ""), archived=p["state"] == "archived"))
            if q.wants("file"):
                for r in store.db.execute("SELECT * FROM files WHERE (? IS NULL OR id=?) ORDER BY updated DESC LIMIT ?", (q.id, q.id, 100000 if q.text else q.limit * 2)):
                    name = r["external_path"] or r["relative_path"]
                    project = projects[r["project_id"]]
                    out.append(fm.thing("file", r["id"], r["title"], type=fm.type_of_file(name).partition("/")[0], updated=r["updated"], revision=r["revision"],
                                        summary=(Path(name).suffix.lstrip(".").upper() or "Archivo") + ", " + size_text(r["size"]) + ("" if r["state"] == "available" else ", no está en el disco"),
                                        project={"uri": fm.uri_of("atlas", "project", project["id"]), "title": project["name"]}, formats=file_formats(name)))
            if q.wants("run"):
                for r in store.db.execute("SELECT * FROM playbook_runs WHERE (? IS NULL OR id=?) ORDER BY created DESC LIMIT ?", (q.id, q.id, q.limit)):
                    done, total = len(json.loads(r["steps"])), len(json.loads(r["spec"])["steps"])
                    project = projects[r["project_id"]]
                    out.append(fm.thing("run", r["id"], r["name"], created=r["created"], updated=r["created"], revision=fm.hashlib.sha1(r["steps"].encode()).hexdigest()[:16],
                                        summary=f"{done} de {total} pasos", project={"uri": fm.uri_of("atlas", "project", project["id"]), "title": project["name"]}))
            if q.wants("anchor"):
                for r in store.db.execute("""SELECT a.*, f.title AS file_title, f.project_id AS p, (SELECT COUNT(*) FROM anchor_comments c WHERE c.anchor_id=a.id) AS notes
                                             FROM anchors a JOIN files f ON f.id=a.file_id WHERE (? IS NULL OR a.id=?) ORDER BY a.created DESC LIMIT ?""", (q.id, q.id, q.limit)):
                    quoted = self.passage(r)
                    if quoted or q.id:
                        out.append(fm.thing("anchor", r["id"], r["label"] or quoted[:80] or "Marca", created=r["created"], updated=r["created"], revision=f"{r['revision'][-12:]}-{r['notes']}",
                                            summary=f"{r['file_title']}: {quoted}", project={"uri": fm.uri_of("atlas", "project", r["p"]), "title": projects[r["p"]]["name"]}))
        return out

    @staticmethod
    def passage(row):
        """The words an anchor marks, when it marks words."""
        kept, chosen = json.loads(row["snapshot"] or "{}"), json.loads(row["selector"] or "{}")
        return " ".join(str(chosen.get("quote") or kept.get("quote") or kept.get("text") or "").split())

    def anchor(self, anchor_id):
        with self.store._lock:
            row = self.store.db.execute("SELECT a.*, f.title AS file_title FROM anchors a JOIN files f ON f.id=a.file_id WHERE a.id=?", (anchor_id,)).fetchone()
            notes = [r["body"] for r in self.store.db.execute("SELECT body FROM anchor_comments WHERE anchor_id=? ORDER BY id", (anchor_id,))]
        return row, notes

    # ---- what is inside
    def look(self, ref):
        try:
            if ref.kind == "file":
                return self.look_file(self.file(ref.id))
            if ref.kind == "project":
                return self.look_project(ref.id)
            if ref.kind == "run":
                return [fm.text(self.guide(ref.id), format="markdown")]
            if ref.kind == "anchor":
                row, notes = self.anchor(ref.id)
                return row and [fm.text("\n\n".join([self.passage(row) or row["label"], *notes])), fm.facts([(("Archivo", "File"), row["file_title"]), (("Marca", "Mark"), row["label"])])]
        except StoreError as error:
            if error.status != 404:
                raise
        return None

    def look_file(self, file):
        path = Path(file["path"])
        about = fm.facts([(("Tamaño", "Size"), size_text(file["size"])), (("Carpeta", "Folder"), str(path.parent)), (("Aplicación", "App"), file["app"])])
        if not file["exists"]:
            return [fm.facts([(("Estado", "State"), "No está en el disco"), (("Carpeta", "Folder"), str(path.parent))])]
        kind, suffix = fm.type_of_file(path).partition("/")[0], path.suffix.lower()
        if kind == "image" and suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".avif", ".bmp"):
            return [fm.image(path, file["title"]), about]
        if suffix == ".pdf":
            page = f"/api/files/{file['id']}/pdf-page"
            return [fm.document(path, image=page if has_pdf_renderer() else None), about]
        if suffix in (".csv", ".tsv"):
            return [fm.table_file(path), about]
        if kind == "audio":
            return [fm.audio(path), about]
        if kind == "video":
            return [fm.video(path), about]
        if suffix in (".stl", ".glb"):
            return [fm.mesh(path), about]
        if suffix in TEXT_OF - {".html", ".htm"}:
            return [fm.text(document_text(path), format="markdown"), about]
        with path.open("rb") as stream:
            found = decode(stream.read(32768).rsplit(b"\n", 1)[0]) if path.stat().st_size > 32768 else decode(stream.read(32768))
        if found and found[0].strip():
            return [fm.code(found[0], suffix.lstrip(".")) if kind == "code" or suffix in (".json", ".css", ".html") else
                    fm.text(found[0], format="markdown" if suffix in (".md", ".markdown") else "plain"), about]
        return [about]

    def look_project(self, project_id):
        found = self.store.dispatch("atlas_project", {"project_id": project_id}, "hub")
        files = sorted(found["files"], key=lambda f: f["updated"], reverse=True)
        images = [fm.image(f["path"], f["title"]) for f in files if f.get("image_preview_url")][:6]
        rows = [[f["title"], size_text(f["size"]), fm.iso(f["updated"])[:10]] for f in files]
        blocks = [fm.table(["Archivo", "Tamaño", "Cambiado"], rows)]
        if images:
            blocks.insert(0, fm.gallery(images, total=len(images)))
        if found["project"]["goal"]:
            blocks.append(fm.text(found["project"]["goal"]))
        return blocks

    def guide(self, run_id):
        run = self.store.dispatch("atlas_run", {"id": run_id}, "hub")["run"]
        return (Path(run["folder"]) / "ENCARGO.md").read_text(encoding="utf-8")

    # ---- taking it away
    def export(self, ref, type_):
        try:
            if ref.kind == "file":
                file = self.file(ref.id)
                path = Path(file["path"])
                if not file["exists"]:
                    return None
                if type_ == fm.type_of_file(path):
                    if path.suffix.lower() == ".url":
                        found = decode(path.read_bytes())
                        line = next((l for l in (found[0] if found else "").splitlines() if l.lower().startswith("url=")), "")
                        return fm.url(line[4:].strip(), title=file["title"]) if line else None
                    title = file["title"]
                    return fm.file(path, title=title[:-len(path.suffix)] if path.suffix and title.lower().endswith(path.suffix.lower()) else title)
                return fm.content(document_text(path))
            if ref.kind == "run":
                return fm.content(self.guide(ref.id))
            if ref.kind == "anchor":
                row, _notes = self.anchor(ref.id)
                quoted = self.passage(row) if row else ""
                if not quoted:
                    return None
                return fm.data({"uri": ref.uri, "title": row["file_title"], "text": quoted, "revision": row["revision"]}) if type_ == "quote/json" else fm.content(quoted)
            if ref.kind == "project":
                found = self.store.dispatch("atlas_project", {"project_id": ref.id}, "hub")
                if type_ == "data/zip":
                    if not found["files"]:
                        return None
                    folder = Path(self.store.data_dir) / "exports"
                    folder.mkdir(exist_ok=True)
                    target = folder / f"{ref.id}.zip"
                    with target.open("w+b") as stream:
                        name = self.store.write_project_bundle({"project_id": ref.id, "file_ids": [f["id"] for f in found["files"]]}, "hub", stream)
                    return fm.file(target, name=name, title=found["project"]["name"])
                lines = [f"# {found['project']['name']}", ""] + ([found["project"]["goal"], ""] if found["project"]["goal"] else [])
                lines += [f"- [{f['title']}]({f['uri']}), {size_text(f['size'])}" for f in found["files"]]
                return fm.content("\n".join(lines) + "\n")
        except StoreError as error:
            if error.status != 404:
                raise
        return None


def document_text(path):
    from .hoard_link.docs.readers_lite import read_any
    found = read_any(path.name, path.read_bytes(), max_chars=400_000)
    return "\n\n".join(str(u.get("text", "")) for u in found.get("units", [])) or str(found.get("text", ""))


def has_pdf_renderer():
    from importlib.util import find_spec
    return find_spec("pymupdf") is not None


PATHS = (fm.THINGS_PATH, fm.PREVIEW_PATH, fm.ASSET_PATH, fm.MATERIAL_PATH)


def answer(provider, path, query):
    """``(status, body, file)`` of a route of the contract; ``file`` is ``(path, mime, name)`` when bytes are asked for."""
    params = dict(parse_qsl(query, keep_blank_values=True))
    try:
        if path == fm.THINGS_PATH:
            return (*asyncio.run(provider.things(params)), None)
        if path == fm.PREVIEW_PATH:
            return (*asyncio.run(provider.preview(params.get("uri", ""))), None)
        if path == fm.ASSET_PATH:
            status, body = asyncio.run(provider.asset(params.get("uri", ""), params.get("n", "0")))
            return (status, body, (body["file"], mimetypes.guess_type(body["file"])[0] or "application/octet-stream", None)) if "file" in body else (status, body, None)
        status, body = asyncio.run(provider.material(params.get("uri", ""), params.get("type", "")))
        if params.get("raw") in ("1", "true") and body.get("ok"):
            return (status, body, (body["path"], fm.mime_of(body["type"]), body["name"])) if body.get("path") else (status, body, (fm.raw_bytes(body), fm.mime_of(body["type"]), body["name"]))
        return status, body, None
    except Exception as error:  # noqa: BLE001 - one answer for any failure, as in the other apps
        import logging
        logging.getLogger("atlas").exception("%s failed", path)
        return 500, {"ok": False, "reason": "error", "error": f"{type(error).__name__}: {error}"[:300]}, None


def send(handler, source, mime, name):
    """Send a file (with byte ranges, so sound and video can jump) or some bytes."""
    if isinstance(source, bytes):
        return handler.reply(source, content_type=mime)
    size, start, end = os.path.getsize(source), 0, None
    asked = (handler.headers.get("Range") or "").removeprefix("bytes=")
    if asked and "," not in asked and "-" in asked:
        first, _, last = asked.partition("-")
        try:
            start, end = (max(0, size - int(last)), size - 1) if not first else (int(first), int(last) if last else size - 1)
        except ValueError:
            start, end = 0, None
        if start >= size:
            start, end = 0, None
    last = min(end, size - 1) if end is not None else size - 1
    handler.send_response(206 if end is not None else 200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("X-Content-Type-Options", "nosniff")
    if end is not None:
        handler.send_header("Content-Range", f"bytes {start}-{last}/{size}")
    handler.send_header("Content-Length", str(last - start + 1))
    if name:
        handler.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name, safe='')}")
    handler.end_headers()
    left = last - start + 1
    try:
        with open(source, "rb") as stream:
            stream.seek(start)
            while left > 0 and (chunk := stream.read(min(left, 64 * 1024))):
                handler.wfile.write(chunk)
                left -= len(chunk)
    except OSError:
        handler.close_connection = True


__all__ = ["Materials", "PATHS", "answer", "send", "urlsplit"]
