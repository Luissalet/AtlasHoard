"""Catalogue operations over existing project folders and registered files."""

from pathlib import Path
import base64
import codecs
from concurrent.futures import ThreadPoolExecutor
import csv
from difflib import unified_diff
import hashlib
import hmac
import io
import json
import os
import secrets
from urllib.parse import urlencode

from .file_handoffs import FileHandoffs
from .file_impact import FileImpact
from .file_text import FileText
from .hoard_link import fam_know, fam_open, family
from .outgoing_deliveries import OutgoingDeliveries
from .playbooks import Playbooks
from .project_bundles import ProjectBundles
from .received import Received
from .reference_sets import ReferenceSets
from .revision_copies import RevisionCopies, copy_verified
from .run_worker import RunWorker
from .store import MAX_FILE_BYTES, StoreError, Workspace, app_id, canonical, search_text, text


IMAGE_PREVIEWS = {
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".ico": "image/vnd.microsoft.icon",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def image_preview_type(path):
    return IMAGE_PREVIEWS.get(Path(path).suffix.lower())


class LinePreview:
    """Collect just the selected lines while copy_verified hashes the same bytes."""

    def __init__(self, first, last):
        self.first, self.last = first, last
        self.decoder = None
        self.number = 1
        self.trailing = False
        self.unsupported = False
        self.parts = []
        self.captured = 0

    def write(self, chunk, final=False):
        if self.unsupported:
            return
        if self.decoder is None:
            encoding = "utf-16" if chunk.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
            self.decoder = io.IncrementalNewlineDecoder(codecs.getincrementaldecoder(encoding)(), True)
        try:
            decoded = self.decoder.decode(chunk, final)
        except UnicodeDecodeError:
            self.unsupported = True
            return
        if "\x00" in decoded:
            self.unsupported = True
            return
        if not decoded:
            return
        self.trailing = not decoded.endswith("\n")
        lines = decoded.split("\n")
        start = max(0, self.first - self.number)
        stop = min(len(lines), self.last - self.number + 1)
        if start < stop:
            selected = "\n".join(lines[start:stop])
            if self.captured < 8192:
                self.parts.append(selected[:8192 - self.captured])
            self.captured += len(selected)
        self.number += len(lines) - 1

    def result(self):
        self.write(b"", final=True)
        if self.unsupported:
            return {"state": "unsupported"}
        total = self.number - 1 + int(self.trailing)
        if self.first > total:
            return {"state": "out_of_range", "total_lines": total}
        # A terminal newline ends the last line, it does not start another.
        length = self.captured - int(not self.trailing and self.last > total)
        lines = "".join(self.parts)[:length].split("\n")
        return {"state": "ready", "lines": lines, "first_line": self.first,
                "last_line": self.first + len(lines) - 1, "total_lines": total, "truncated": length > 8192}


class _Catalogue(FileHandoffs, FileText, OutgoingDeliveries, Playbooks, ProjectBundles, Received, ReferenceSets, RevisionCopies, RunWorker, Workspace):
    def __init__(self, data_dir, root):
        super().__init__(data_dir, root)
        self._download_key = secrets.token_bytes(32)
        with self.db:
            self._init_file_handoffs()
            self._init_outgoing_deliveries()
            self._init_revision_copies()
            self._init_reference_sets()
            self._init_playbooks()
            self._init_run_worker()
            self.db.execute("""CREATE TABLE IF NOT EXISTS family_references (
                project_id TEXT NOT NULL REFERENCES projects(id),
                uri TEXT NOT NULL, locator TEXT NOT NULL, title TEXT NOT NULL,
                PRIMARY KEY (project_id, uri, locator))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS catalogue_pins (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL, sphere TEXT NOT NULL, availability TEXT NOT NULL,
                UNIQUE (query, sphere, availability))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS file_uploads (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                name TEXT NOT NULL, relative_path TEXT NOT NULL, size INTEGER NOT NULL,
                file_id TEXT REFERENCES files(id))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS project_pins (
                project_id TEXT PRIMARY KEY REFERENCES projects(id))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS file_datasets (
                file_id TEXT NOT NULL REFERENCES files(id), uri TEXT NOT NULL, title TEXT NOT NULL, revision TEXT,
                PRIMARY KEY (file_id, uri))""")
            if "revision" not in {row["name"] for row in self.db.execute("PRAGMA table_info(file_datasets)")}:
                self.db.execute("ALTER TABLE file_datasets ADD COLUMN revision TEXT")

    def dispatch(self, tool, args=None, caller="hub"):
        handlers = {
            "atlas_files_discover": self.discover_files,
            "atlas_file_upload": self.file_upload,
            "register_work_file": self.register_work_file,
            "register_design_table": self.register_design_table,
            "family_delivery_get": self.family_delivery_get,
            "atlas_file_deliveries": self.file_deliveries,
            "atlas_delivery_origin_save": self.delivery_origin_save,
            "atlas_delivery_origin_publish": self.delivery_origin_publish,
            "atlas_file_outgoing_deliveries": self.file_outgoing_deliveries,
            "atlas_file_delivery_resume": self.file_delivery_resume,
            "atlas_files_register_batch": self.register_files,
            "atlas_file_relink": self.relink_file,
            "atlas_file_preview": self.file_preview,
            "atlas_file_lines": self.file_lines,
            "atlas_file_table_preview": self.file_table_preview,
            "atlas_file_download": self.file_download,
            "atlas_file_revision": self.file_revision,
            "atlas_file_impact": self.file_impact,
            "atlas_playbooks": self.playbooks,
            "atlas_playbook_save": self.playbook_save,
            "atlas_playbook_from_project": self.playbook_from_project,
            "atlas_playbook_remove": self.playbook_remove,
            "atlas_playbook_start": self.playbook_start,
            "atlas_runs": self.runs,
            "atlas_run": self.run_get,
            "atlas_run_step_done": self.run_step_done,
            "atlas_run_remove": self.run_remove,
            "atlas_run_work": self.run_work,
            "atlas_step_options": self.step_options,
            "atlas_material_save": self.material_save,
            "atlas_file_text": self.file_text,
            "atlas_file_write": self.file_write,
            "atlas_table_edit": self.table_edit,
            "atlas_file_revision_keep": self.file_revision_keep,
            "atlas_file_revision_compare": self.file_revision_compare,
            "atlas_file_revision_copy": self.file_revision_copy,
            "atlas_file_lineage": self.file_lineage,
            "atlas_file_lineage_publish": self.file_lineage_publish,
            "atlas_file_revision_origin_publish": self.file_revision_origin_publish,
            "atlas_catalogue_search": self.search_catalogue,
            "atlas_catalogue_pins": self.catalogue_pins,
            "atlas_catalogue_pin": self.catalogue_pin,
            "atlas_catalogue_unpin": self.catalogue_unpin,
            "atlas_project_attention": self.project_attention,
            "atlas_project_bundle": self.project_bundle,
            "atlas_reference_sets": self.reference_sets,
            "atlas_reference_set_get": self.reference_set_get,
            "atlas_reference_set_save": self.reference_set_save,
            "atlas_reference_set_from_deliveries": self.reference_set_from_deliveries,
            "atlas_reference_set_from_result": self.reference_set_from_result,
            "atlas_reference_set_copy": self.reference_set_copy,
            "atlas_reference_set_remove": self.reference_set_remove,
            "atlas_reference_set_rename": self.reference_set_rename,
            "atlas_reference_set_add_revision": self.reference_set_add_revision,
            "atlas_reference_set_edit_entries": self.reference_set_edit_entries,
            "atlas_reference_set_keep": self.reference_set_keep,
            "atlas_reference_set_study_passages": self.reference_set_study_passages,
            "atlas_reference_set_study_send": self.reference_set_study_send,
            "atlas_reference_set_check": self.reference_set_check,
            "atlas_reference_set_bundle": self.reference_set_bundle,
            "atlas_result_bundle": self.result_bundle,
            "atlas_result_keep": self.result_keep,
            "atlas_result_lineage_publish": self.result_lineage_publish,
            "atlas_project_handoffs": self.project_handoffs,
            "atlas_project_handoffs_resume": self.project_handoffs_resume,
            "atlas_project_pins": self.project_pins,
            "atlas_project_pin_set": self.project_pin_set,
            "atlas_family_references": self.family_references,
            "atlas_family_search": self.family_search,
            "atlas_family_reference_save": self.family_reference_save,
            "atlas_family_reference_publish": self.family_reference_publish,
            "atlas_family_reference_remove": self.family_reference_remove,
            "atlas_memory_status": self.memory_status,
            "atlas_memory_publish": self.memory_publish,
            "atlas_study_card_create": self.study_card_create,
            "atlas_study_notebooks": self.study_notebooks,
            "atlas_file_study_passages": self.file_study_passages,
            "atlas_study_passages_send": self.study_passages_send,
            "atlas_study_source_add": self.study_source_add,
            "atlas_file_dataset_create": self.file_dataset_create,
            "atlas_file_dataset_send_revision": self.file_dataset_send_revision,
            "atlas_file_dataset_list": self.file_dataset_list,
            "atlas_file_dataset_publish": self.file_dataset_publish,
        }
        if tool not in handlers:
            return super().dispatch(tool, args, caller)
        if args is not None and not isinstance(args, dict):
            raise StoreError("arguments must be an object")
        return handlers[tool](args or {}, caller)

    def file_upload(self, args, caller):
        upload_id = text(args.get("upload_id"), "upload_id", 128, required=True)
        name = text(args.get("name"), "name", required=True)
        if name != Path(name).name or any(char in name for char in "/\\:"):
            raise StoreError("give a filename, not a path")
        size, offset = args.get("size"), args.get("offset")
        if type(size) is not int or size < 0 or type(offset) is not int or offset < 0:
            raise StoreError("size and offset must be nonnegative integers")
        if size > MAX_FILE_BYTES:
            raise StoreError("file exceeds the existing inspection size limit", 413)
        try:
            chunk = base64.b64decode(args.get("data", ""), validate=True)
        except (ValueError, TypeError):
            raise StoreError("data must be base64") from None
        if offset + len(chunk) > size:
            raise StoreError("chunk extends beyond the declared file size")

        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            row = self.db.execute("SELECT * FROM file_uploads WHERE id=?", (upload_id,)).fetchone()
            if row:
                if (row["project_id"], row["name"], row["size"]) != (project["id"], name, size):
                    raise StoreError("upload id belongs to a different file", 409)
                if row["file_id"]:
                    file, _ = self._file(row["file_id"], caller, project["id"])
                    return {"ok": True, "written": size, "file": self._file_view(file, project)}
                relative = row["relative_path"]
            else:
                if offset:
                    raise StoreError("start the upload at offset zero", 409)
                relative = self._reserve_upload_path(project, name)
                with self.db:
                    self.db.execute(
                        "INSERT INTO file_uploads (id, project_id, name, relative_path, size) VALUES (?, ?, ?, ?, ?)",
                        (upload_id, project["id"], name, relative, size),
                    )

            stage_dir = self._folder(project) / ".atlas-uploads"
            stage_dir.mkdir(exist_ok=True)
            staged = stage_dir / hashlib.sha256(upload_id.encode()).hexdigest()
            with staged.open("a+b") as stream:
                written = stream.seek(0, os.SEEK_END)
                if offset > written:
                    raise StoreError(f"next upload offset is {written}", 409)
                stream.seek(offset)
                previous = stream.read(len(chunk))
                if not chunk.startswith(previous):
                    raise StoreError("chunk differs from the bytes already uploaded", 409)
                stream.seek(0, os.SEEK_END)
                written += stream.write(chunk[len(previous):])
            if written < size:
                return {"ok": True, "written": written}
            file = self._finish_upload(project, relative, upload_id, staged)
            return {"ok": True, "written": written, "file": file}

    def _reserve_upload_path(self, project, name):
        unavailable = {os.path.normcase(row[0]) for row in self.db.execute(
            """SELECT relative_path FROM files WHERE project_id=? AND external_path IS NULL
               UNION SELECT relative_path FROM file_uploads WHERE project_id=? AND file_id IS NULL""",
            (project["id"], project["id"]),
        )}
        stem, suffix = Path(name).stem, Path(name).suffix
        number = 1
        while True:
            relative = "shared/" + (name if number == 1 else f"{stem} ({number}){suffix}")
            target = self._folder(project) / relative
            if os.path.normcase(relative) not in unavailable and not target.exists():
                return relative
            number += 1

    def _finish_upload(self, project, relative, upload_id, staged):
        target = self._path(project, relative, must_exist=False)
        created = False
        try:
            try:
                os.link(staged, target)
                created = True
            except FileExistsError:
                if not target.samefile(staged):
                    raise StoreError("the destination was occupied during upload", 409) from None
            with self.db:
                file = self._register(project, relative, project["owner"], target.name)
                self.db.execute("UPDATE file_uploads SET file_id=? WHERE id=?", (file["id"], upload_id))
        except Exception:
            if created and target.is_file() and target.samefile(staged):
                target.unlink()
            raise
        staged.unlink(missing_ok=True)
        return file

    def discover_files(self, args, caller):
        location = super().dispatch("atlas_location", args, caller)
        project_id = location["project_id"]
        folder = Path(location["path"])
        prefix = location["relative_path"]
        with self._lock:
            rows = self.db.execute(
                "SELECT relative_path FROM files WHERE project_id=? AND external_path IS NULL",
                (project_id,),
            )
            registered = {os.path.normcase(row[0]) for row in rows}
        candidates = []
        for directory, subfolders, files in os.walk(folder):
            directory = Path(directory)
            subfolders[:] = [
                name for name in subfolders
                if (directory / name).resolve() == directory / name
            ]
            for name in files:
                path = directory / name
                if path.is_symlink() or not path.is_file():
                    continue
                relative = prefix + "/" + path.relative_to(folder).as_posix()
                if os.path.normcase(relative) not in registered:
                    candidates.append(relative)
        candidates.sort(key=str.casefold)
        return {"ok": True, "project_id": project_id, "relative_paths": candidates}

    def register_files(self, args, caller):
        args = args or {}
        paths = args.get("relative_paths")
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise StoreError("relative_paths must be an array of file paths")
        common = {"project_id": args.get("project_id")}
        if args.get("app"):
            common["app"] = args["app"]
        files, errors = [], []
        for path in dict.fromkeys(paths):
            try:
                result = super().dispatch("atlas_file_register", {**common, "relative_path": path}, caller)
                files.append(result["file"])
            except (StoreError, OSError) as exc:
                errors.append({"relative_path": path, "error": str(exc)})
        return {"ok": True, "files": files, "errors": errors}

    def _file_view(self, row, project):
        file = super()._file_view(row, project)
        if file["exists"]:
            if image_preview_type(file["path"]):
                file["image_preview_url"] = f"/api/files/{file['id']}/image"
            suffix = Path(file["path"]).suffix.lower()
            if suffix in (".csv", ".tsv"):
                file["table_preview"] = True
            if suffix == ".pdf":
                file["pdf_preview_url"] = f"/api/files/{file['id']}/pdf"
                file["pdf_page_url"] = f"/api/files/{file['id']}/pdf-page"
        return file

    def registered_original(self, file_id, caller):
        return self._registered_source_path(file_id, app_id(caller))[0]

    def download_source(self, file_id, caller, revision):
        return self._registered_source_path(file_id, app_id(caller), revision)

    def file_download(self, args, caller):
        file_id, caller = args.get("file_id"), app_id(caller)
        if args.get("revision") is not None:
            reader = self._exact_reader(file_id, caller, args["revision"])
            result = self.file_revision(args, reader)
            response = {"ok": True, "state": result["state"], "ref": result["ref"]}
            if result["state"] == "available":
                url = self._ticketed(result["download_url"], file_id, reader, result["ref"]["revision"], caller)
                response.update(download_url=url, filename=result["filename"])
            return response
        original = self.registered_original(file_id, caller)
        url = self._ticketed(f"/api/files/{file_id}/download", file_id, caller, None, caller)
        return {"ok": True, "download_url": url, "filename": original.name}

    def _exact_reader(self, file_id, caller, revision):
        """An app that was handed an exact reference (address and full digest) reads that revision, member or not."""
        with self._lock:
            known = str(revision).startswith("sha256:") and self.db.execute(
                "SELECT 1 FROM file_revisions WHERE file_id=? AND revision=?", (str(file_id), revision)).fetchone()
        return "hub" if known else caller

    def _ticket(self, file_id, reader, revision):
        message = canonical([str(file_id), reader, revision or ""]).encode()
        return reader + "." + hmac.new(self._download_key, message, hashlib.sha256).hexdigest()

    def _ticketed(self, url, file_id, reader, revision, caller):
        """Apps fetch the bytes with a plain GET: the link itself carries who asked for it. The page has its cookie."""
        if caller == "ui":
            return url
        query = urlencode({"ticket": self._ticket(file_id, reader, revision)})
        return url + ("&" if "?" in url else "?") + query

    def ticket_reader(self, file_id, revision, ticket):
        reader = (ticket or "").partition(".")[0]
        valid = reader and hmac.compare_digest(self._ticket(file_id, reader, revision).encode(), ticket.encode())
        return reader if valid else None

    def file_revision(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            row, project = self._file(args.get("file_id"), caller)
            row = self._refresh(row, project)
            source = self._file_view(row, project)
            history = [dict(revision) for revision in self.db.execute(
                "SELECT seq, revision, size FROM file_revisions WHERE file_id=? ORDER BY seq DESC", (row["id"],),
            )]
            requested = args.get("revision")
            if requested is None:
                selected = history[0] if history else None
            else:
                selected = next((entry for entry in history
                                 if str(requested) == str(entry["seq"]) or requested == entry["revision"]), None)
            revision = selected["revision"] if selected else requested
            copy_path = self._revision_copy_path(row["id"], revision)
            kept = bool(selected and copy_path is not None and copy_path.is_file())
            available = kept or bool(selected and source["exists"] and revision == source["revision"])
            result = {
                "ok": True, "state": "available" if available else "revision_unavailable",
                "kept": kept, "size_bytes": selected["size"] if selected else None,
                "ref": {"uri": source["uri"], "revision": revision}, "history": history,
                "current": source["revision"] if source["exists"] else None,
                "copies": self._working_copies(row["id"], revision) if revision else [],
                "datasets": self._sent_file_rows(row["id"], "dataset_from_revision", revision) if revision else [],
                "derived": [entry for entry in self.file_lineage(args, caller)["outputs"]
                            if entry["source_revision"] == revision],
            }
            if selected:
                result["view_url"] = self._revision_view_url(row["id"], revision)
                result["has_study_passages"] = self.db.execute(
                    "SELECT 1 FROM anchors WHERE file_id=? AND revision=? AND kind='text' LIMIT 1",
                    (row["id"], revision),
                ).fetchone() is not None
            if available:
                params = urlencode({"revision": revision})
                filename = Path(source["path"]).name
                result.update(download_url=f"/api/files/{row['id']}/download?{params}", filename=filename)
                if image_preview_type(filename):
                    result["image_preview_url"] = f"/api/files/{row['id']}/image?{params}"
                elif Path(filename).suffix.lower() == ".pdf":
                    result.update(pdf_preview_url=f"/api/files/{row['id']}/pdf?{params}",
                                  pdf_page_url=f"/api/files/{row['id']}/pdf-page?{params}")
            return result

    def file_lines(self, args, caller):
        first, last = args.get("first_line"), args.get("last_line")
        if type(first) is not int or type(last) is not int or not 1 <= first <= last:
            raise StoreError("Choose a positive, inclusive line range")
        caller = app_id(caller)
        revision = text(args.get("revision"), "revision", required=True)
        unavailable = {"ok": True, "state": "revision_unavailable"}
        with self._lock:
            file, _ = self._file(args.get("file_id"), caller)
            entry = self.db.execute(
                "SELECT size FROM file_revisions WHERE file_id=? AND revision=?", (file["id"], revision),
            ).fetchone()
        if entry is None:
            return unavailable
        sample = LinePreview(first, last)
        try:
            path, _, kept = self.download_source(file["id"], caller, revision)
            with path.open("rb") as stream:
                if not copy_verified(stream, sample, revision, entry["size"]):
                    return unavailable
        except StoreError as exc:
            if exc.status != 404:
                raise
            return unavailable
        except FileNotFoundError:
            return unavailable
        except OSError:
            return {"ok": True, "state": "unavailable"}
        return {"ok": True, "revision": revision, "file_id": file["id"], "kept": kept, **sample.result()}

    def file_preview(self, args, caller):
        caller = app_id(caller)
        requested = args.get("revision")
        limit = 8192
        if requested is not None:
            return self._exact_text_excerpt(args.get("file_id"), caller, requested, limit)
        with self._lock:
            file, project = self._file(args.get("file_id"), caller)
            source = self._file_view(file, project)
        if not source["exists"]:
            return {"ok": True, "state": "missing"}
        return self._file_excerpt(Path(source["path"]), limit)

    def _exact_text_excerpt(self, file_id, caller, requested, limit):
        with self._lock:
            file, _ = self._file(file_id, caller)
            entry = self.db.execute(
                "SELECT revision, size FROM file_revisions WHERE file_id=? AND (revision=? OR CAST(seq AS TEXT)=?)",
                (file["id"], requested, str(requested)),
            ).fetchone()
        if entry is None:
            return {"ok": True, "state": "revision_unavailable"}
        sample = self._revision_text_sample(file["id"], caller, entry, limit=limit)
        return {**sample, "revision": entry["revision"]}

    def _file_excerpt(self, path, limit):
        try:
            with path.open("rb") as stream:
                raw = stream.read(limit + 1)
        except FileNotFoundError:
            return {"ok": True, "state": "missing"}
        except OSError:
            return {"ok": True, "state": "unavailable"}
        return self._decode_excerpt(raw, limit)

    @staticmethod
    def _decode_excerpt(raw, limit):
        truncated = len(raw) > limit
        encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
        try:
            preview = codecs.getincrementaldecoder(encoding)().decode(raw[:limit], final=not truncated)
        except UnicodeDecodeError:
            return {"ok": True, "state": "unsupported"}
        if "\x00" in preview:
            return {"ok": True, "state": "unsupported"}
        return {"ok": True, "state": "ready", "text": preview, "truncated": truncated}

    def _revision_text_sample(self, file_id, caller, entry, *, current=None, limit=32768):
        revision = entry["revision"]
        unavailable = {"ok": True, "state": "revision_unavailable"}
        try:
            path, _, kept = self.download_source(file_id, caller, revision)
            if not kept and current is not None and revision != current:
                return unavailable
            with path.open("rb") as source:
                if kept:
                    raw = source.read(limit + 1)
                else:
                    sample = io.BytesIO()
                    if os.fstat(source.fileno()).st_size != entry["size"]:
                        return unavailable
                    if not copy_verified(source, sample, revision, entry["size"], capture=limit + 1):
                        return unavailable
                    raw = sample.getvalue()
        except StoreError as exc:
            if exc.status != 404:
                raise
            return unavailable
        except FileNotFoundError:
            return unavailable
        except OSError:
            return {"ok": True, "state": "unavailable"}
        return self._decode_excerpt(raw, limit)

    def file_revision_compare(self, args, caller):
        file_id = args.get("file_id")
        live = self.file_revision({"file_id": file_id}, caller)
        entries, samples = [], []
        for key in ("before", "after"):
            requested = str(args[key])
            revision = next((entry for entry in live["history"]
                             if requested in (str(entry["seq"]), entry["revision"])), None)
            if revision is None:
                return {"ok": True, "state": "revision_unavailable", "side": key}
            sample = self._revision_text_sample(file_id, caller, revision, current=live["current"])
            if sample["state"] != "ready":
                return {**sample, "side": key}
            entries.append(revision)
            samples.append(sample)
        before, after = entries
        old, new = samples
        lines = list(unified_diff(old["text"].splitlines(), new["text"].splitlines(),
                                  fromfile=f"r{before['seq']}", tofile=f"r{after['seq']}", n=2, lineterm=""))
        return {"ok": True, "state": "ready", "before": before["revision"], "after": after["revision"],
                "lines": lines, "truncated": old["truncated"] or new["truncated"]}

    def file_table_preview(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            file, project = self._file(args.get("file_id"), caller)
            source = self._file_view(file, project)
        path = Path(source["path"])
        suffix = path.suffix.lower()
        if suffix not in (".csv", ".tsv"):
            return {"ok": True, "state": "unsupported"}
        requested = args.get("revision")
        if requested is not None:
            excerpt = self._exact_text_excerpt(file["id"], caller, requested, 32768)
        elif source["exists"]:
            excerpt = self._file_excerpt(path, 32768)
        else:
            return {"ok": True, "state": "missing"}
        if excerpt["state"] != "ready":
            return excerpt
        sample, truncated = excerpt["text"], excerpt["truncated"]
        if truncated:
            last_line = max(sample.rfind("\n"), sample.rfind("\r"))
            sample = sample[:last_line + 1]
        delimiter = "\t" if suffix == ".tsv" else ","
        if sample and delimiter == ",":
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=",;").delimiter
            except csv.Error:
                pass

        rows = []
        try:
            for row in csv.reader(io.StringIO(sample, newline=""), delimiter=delimiter, strict=True):
                if not row:
                    continue
                if len(rows) == 13:
                    truncated = True
                    break
                rows.append(row)
        except csv.Error:
            if not truncated:
                return {"ok": True, "state": "unsupported"}

        preview = {"ok": True, "state": "ready", "columns": rows[0] if rows else [],
                   "rows": rows[1:], "truncated": truncated}
        if requested is not None:
            preview["revision"] = excerpt["revision"]
        return preview

    def _result_record(self, result_id, caller):
        with self._lock:
            record = self.db.execute("SELECT * FROM results WHERE id=?", (result_id,)).fetchone()
            if record is None:
                raise StoreError("unknown result", 404)
            project = self._project(record["project_id"], caller)
            output, _ = self._file(record["output_id"], caller, project["id"])
        return record, project, output

    def result_keep(self, args, caller):
        caller = app_id(caller)
        result, project, output = self._result_record(args.get("result_id"), caller)
        references = [{"id": output["id"], "revision": result["output_revision"]}, *json.loads(result["sources"])]
        files = []
        for reference in references:
            file_id, revision = reference["id"], reference["revision"]
            with self._lock:
                row, _ = self._file(file_id, caller, project["id"])
                file = self._file_view(row, project)
            try:
                selection = self.file_revision_keep({"file_id": file_id, "revision": revision}, caller)
                state = "kept" if selection["kept"] else "revision_unavailable"
            except OSError:
                state = "unavailable"
            files.append({**self._attention_file(file, revision), "state": state})
        return {"ok": True, "result_id": result["id"], "files": files}

    def file_lineage(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            selected, project = self._file(args.get("file_id"), caller)
            summaries = {}

            def summary(file_id):
                if file_id not in summaries:
                    row, _ = self._file(file_id, caller, project["id"])
                    view = self._file_view(row, project)
                    summaries[file_id] = {**self._attention_file(view), "exists": view["exists"]}
                return summaries[file_id]

            origins, outputs = [], []
            rows = self.db.execute(
                "SELECT * FROM results WHERE project_id=? ORDER BY created DESC, id",
                (project["id"],),
            )
            for result in rows:
                output_id = result["output_id"]
                sources = json.loads(result["sources"])
                is_output = output_id == selected["id"]
                selected_sources = sources if is_output else [source for source in sources if source["id"] == selected["id"]]
                if not selected_sources:
                    continue
                recipe = json.loads(result["recipe"])
                target = origins if is_output else outputs
                for source in selected_sources:
                    target.append({
                        "result_id": result["id"], "operation": recipe["operation"], "version": recipe["version"],
                        "source": summary(source["id"]), "source_revision": source["revision"],
                        "output": summary(output_id), "output_revision": result["output_revision"],
                        "source_view_url": self._revision_view_url(source["id"], source["revision"]),
                        "output_view_url": self._revision_view_url(output_id, result["output_revision"]),
                    })
            return {"ok": True, "file_id": selected["id"], "origins": origins, "outputs": outputs,
                    "copied_from": self._working_copy_origin(selected["id"])}

    def _result_lineage_edges(self, result_id, caller, source_id=None):
        with self._lock:
            result, project, output = self._result_record(result_id, caller)
            inputs = json.loads(result["sources"])
            if source_id is not None:
                inputs = [reference for reference in inputs if reference["id"] == source_id]
                if not inputs:
                    raise StoreError("file is not an origin of this result", 404)
            output_item = self._reference_item({"project_id": project["id"], "file_id": output["id"]}, caller)
            output_ref = {"uri": output_item["uri"], "revision": result["output_revision"],
                          "view_url": self._revision_view_url(output["id"], result["output_revision"])}
            recipe = json.loads(result["recipe"])
            edges = []
            for reference in inputs:
                source = self._reference_item({"project_id": project["id"], "file_id": reference["id"]}, caller)
                origin = {"uri": source["uri"], "revision": reference["revision"],
                          "view_url": self._revision_view_url(reference["id"], reference["revision"])}
                provenance = {"operation": recipe["operation"], "version": recipe["version"],
                              "result_uri": f"hoard://atlas/result/{result['id']}",
                              "origin": origin, "result": output_ref}
                edges.append((source, provenance))
        return output_item, edges

    def file_lineage_publish(self, args, caller):
        output, edges = self._result_lineage_edges(args.get("result_id"), app_id(caller), args.get("source_id") or "")
        source, provenance = edges[0]
        return self._publish_lineage_pair(output, source, provenance)

    def result_lineage_publish(self, args, caller):
        result_id = args.get("result_id")
        output, edges = self._result_lineage_edges(result_id, app_id(caller))
        published = self._publish_memory_item(output)

        def publish(edge):
            source, provenance = edge
            response = published
            if published["state"] == "available":
                response = self._publish_lineage_source(output, source, provenance)
            return {"state": response["state"], "title": source["title"], **provenance["origin"]}

        with ThreadPoolExecutor(max_workers=4) as executor:
            links = list(executor.map(publish, edges))
        return {"ok": True, "result_id": result_id, "links": links}

    def file_revision_origin_publish(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            copy, project = self._file(args.get("file_id"), caller)
            origin = self._working_copy_origin(copy["id"])
            if origin is None:
                raise StoreError("working copy origin not found", 404)
            output = self._reference_item({"project_id": project["id"], "file_id": copy["id"]}, caller)
            source = self._reference_item({"project_id": project["id"], "file_id": origin["id"]}, caller)
        provenance = {
            "operation": "atlas_file_revision_copy",
            "origin": {"uri": origin["uri"], "revision": origin["revision"], "view_url": origin["view_url"]},
            "result": {"uri": output["uri"], "revision": origin["revision"],
                       "view_url": self._revision_view_url(copy["id"], origin["revision"])},
        }
        return {**self._publish_lineage_pair(output, source, provenance),
                "source_revision": origin["revision"], "source_view_url": origin["view_url"]}

    def _publish_lineage_pair(self, output, source, provenance=None):
        published = self._publish_memory_item(output)
        if published["state"] != "available":
            return published
        return self._publish_lineage_source(output, source, provenance)

    def _publish_lineage_source(self, output, source, provenance):
        published = self._publish_memory_item(source)
        if published["state"] != "available":
            return published
        relation = {
            "from_uri": output["uri"], "to_uri": source["uri"], "rel": "derived_from",
            "scope": output["scope"], "from_label": output["title"], "to_label": source["title"],
        }
        if provenance is not None:
            relation["source"] = provenance
        return {"ok": True, "state": self._publish_memory_relation(relation),
                "from_uri": output["uri"], "to_uri": source["uri"]}

    def relink_file(self, args, caller):
        caller = app_id(caller)

        def relink():
            file, project = self._file(args.get("file_id"), caller)
            if file["external_path"]:
                raise StoreError("this operation relinks files inside a project")
            path = self._path(project, args.get("relative_path"))
            relative = path.relative_to(self._folder(project)).as_posix()
            existing = self.db.execute(
                "SELECT id FROM files WHERE project_id=? AND relative_path=?",
                (project["id"], relative),
            ).fetchone()
            if existing and existing["id"] != file["id"]:
                raise StoreError("the new path is already registered as another file", 409)
            self.db.execute("UPDATE files SET relative_path=? WHERE id=?", (relative, file["id"]))
            row, _ = self._file(file["id"], caller)
            updated = self._refresh(row, project)
            if updated["state"] == "missing":
                raise StoreError("the file moved while it was being relinked", 409)
            return {"ok": True, "file": self._file_view(updated, project)}

        return self._mutate("atlas_file_relink", args, caller, relink)

    @staticmethod
    def _catalogue_filters(args):
        availability = args.get("availability", "all")
        if availability not in ("all", "present", "missing"):
            raise StoreError("availability must be all, present or missing")
        return {"query": text(args.get("query", ""), "query"),
                "sphere": args.get("sphere") or "", "availability": availability}

    def search_catalogue(self, args, caller):
        filters = self._catalogue_filters(args)
        terms = search_text(filters["query"]).split()
        availability = filters["availability"]
        offset = args.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise StoreError("offset must be a nonnegative integer")
        limit = 20
        results, total = [], 0
        with self._lock:
            projects = super().dispatch("atlas_projects", {"sphere": filters["sphere"]}, caller)
            for project in projects["projects"]:
                rows = self.db.execute(
                    "SELECT * FROM files WHERE project_id=? ORDER BY title COLLATE NOCASE, id",
                    (project["id"],),
                )
                for row in rows:
                    haystack = search_text(" ".join((row["title"], row["external_path"] or row["relative_path"])))
                    if not all(term in haystack for term in terms):
                        continue
                    in_page = offset <= total < offset + limit
                    if availability != "all" or in_page:
                        file = self._file_view(row, project)
                        if availability != "all" and file["exists"] != (availability == "present"):
                            continue
                        if in_page:
                            results.append({
                                "id": file["id"], "uri": file["uri"], "title": file["title"],
                                "exists": file["exists"], "project_id": project["id"],
                                "project": project["name"], "sphere": project["sphere"],
                                "image_preview_url": file.get("image_preview_url"),
                                "pdf_preview_url": file.get("pdf_preview_url"),
                                "pdf_page_url": file.get("pdf_page_url"),
                                "table_preview": file.get("table_preview", False),
                            })
                    total += 1
        return {"ok": True, "files": results, "total": total, "has_more": offset + limit < total}

    def catalogue_pins(self, args, caller):
        with self._lock:
            rows = self.db.execute("SELECT id, query, sphere, availability FROM catalogue_pins ORDER BY id DESC")
            return {"ok": True, "pins": [dict(row) for row in rows]}

    def catalogue_pin(self, args, caller):
        filters = self._catalogue_filters(args)
        with self._lock, self.db:
            self.db.execute(
                """INSERT INTO catalogue_pins (query, sphere, availability) VALUES (:query, :sphere, :availability)
                   ON CONFLICT(query, sphere, availability) DO NOTHING""",
                filters,
            )
            row = self.db.execute(
                """SELECT id, query, sphere, availability FROM catalogue_pins
                   WHERE query=:query AND sphere=:sphere AND availability=:availability""", filters,
            ).fetchone()
            return {"ok": True, "pin": dict(row)}

    def catalogue_unpin(self, args, caller):
        with self._lock, self.db:
            deleted = self.db.execute("DELETE FROM catalogue_pins WHERE id=?", (args.get("id"),))
            return {"ok": True, "removed": bool(deleted.rowcount)}

    def project_list(self, args, caller):
        result = super().project_list(args, caller)
        if args.get("include_pins"):
            result["pinned_projects"] = self._pinned_projects(result["projects"])
        return result

    def _pinned_projects(self, projects):
        by_id = {project["id"]: project for project in projects}
        rows = self.db.execute("SELECT project_id FROM project_pins ORDER BY rowid DESC")
        pins = []
        for row in rows:
            project_id = row["project_id"]
            if project_id in by_id:
                pins.append({"id": project_id, "name": by_id[project_id]["name"],
                             "uri": f"hoard://atlas/project/{project_id}"})
        return pins

    def project_pins(self, args, caller):
        with self._lock:
            projects = super().project_list({}, app_id(caller))["projects"]
            return {"ok": True, "projects": self._pinned_projects(projects)}

    def project_pin_set(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            project = self._project(args.get("project_id"), caller)
            if args.get("pinned", True):
                self.db.execute("INSERT OR IGNORE INTO project_pins VALUES (?)", (project["id"],))
            else:
                self.db.execute("DELETE FROM project_pins WHERE project_id=?", (project["id"],))
        return self.project_pins({}, caller)

    def project_handoffs(self, args, caller):
        def file_link(row, revision):
            file_id = row["file_id"]
            return {"id": file_id, "title": row["file_title"], "uri": f"hoard://atlas/file/{file_id}",
                    "view_url": self._revision_view_url(file_id, revision)}

        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            received = self.db.execute(
                """SELECT d.file_id, d.receipt, f.title AS file_title
                   FROM file_deliveries AS d JOIN files AS f ON f.id=d.file_id
                   WHERE d.project_id=? ORDER BY d.rowid DESC""", (project["id"],),
            )
            incoming = []
            for row in received:
                receipt = json.loads(row["receipt"])
                incoming.append({"file": file_link(row, receipt["result"]["revision"]), "receipt": receipt})
            sent = self.db.execute(
                """SELECT d.*, f.title AS file_title
                   FROM outgoing_deliveries AS d JOIN files AS f ON f.id=d.file_id
                   WHERE f.project_id=? ORDER BY d.rowid DESC""", (project["id"],),
            )
            outgoing = [{**self._outgoing_view(row, row["file_title"]), "file": file_link(row, row["revision"])}
                        for row in sent]
            return {"ok": True, "incoming": incoming, "outgoing": outgoing}

    def project_handoffs_resume(self, args, caller):
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            items = [
                (request_id, self.db.execute(
                    "SELECT d.* FROM outgoing_deliveries d JOIN files f ON f.id=d.file_id "
                    "WHERE d.request_id=? AND f.project_id=?",
                    (request_id, project["id"]),
                ).fetchone())
                for request_id in dict.fromkeys(args.get("request_ids", []))
            ]

        def resume(item):
            request_id, row = item
            if row is None:
                return {"status": "missing", "request_id": request_id}
            try:
                return self._advance_delivery(row, project, recheck=True)
            except OSError:
                return {"status": "unavailable", "request_id": request_id}

        with ThreadPoolExecutor(max_workers=4) as executor:
            receipts = list(executor.map(resume, items))
        return {"ok": True, "receipts": receipts}

    def project_attention(self, args, caller):
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            rows = self.db.execute(
                "SELECT * FROM files WHERE project_id=? ORDER BY title COLLATE NOCASE, id",
                (project["id"],),
            )
            files = {row["id"]: self._file_view(row, project) for row in rows}
            missing = [self._attention_file(file) for file in files.values() if not file["exists"]]
            results = []
            rows = self.db.execute(
                "SELECT * FROM results WHERE project_id=? ORDER BY created DESC, id",
                (project["id"],),
            )
            for record in rows:
                output = files[record["output_id"]]
                if not output["exists"]:
                    output_state = "missing"
                elif output["revision"] != record["output_revision"]:
                    output_state = "changed"
                else:
                    output_state = "recorded"
                sources = json.loads(record["sources"])
                inputs, missing_inputs, changed_inputs = [], [], []
                for source in sources:
                    file = files[source["id"]]
                    entry = self._attention_file(file, source["revision"])
                    if not file["exists"]:
                        entry["state"] = "missing"
                        missing_inputs.append(entry)
                    elif file["revision"] != source["revision"]:
                        entry["state"] = "changed"
                        changed_inputs.append(entry)
                    else:
                        entry["state"] = "recorded"
                    inputs.append(entry)
                if output_state != "recorded" or missing_inputs or changed_inputs or record["state"] == "stale":
                    results.append({
                        "id": record["id"], "operation": json.loads(record["recipe"])["operation"],
                        "output": self._attention_file(output, record["output_revision"]), "output_state": output_state,
                        "inputs": inputs, "missing_inputs": missing_inputs, "changed_inputs": changed_inputs,
                        "recorded_state": record["state"],
                    })
            return {"ok": True, "missing_files": missing, "results_to_review": results}

    def _attention_file(self, file, revision=None):
        entry = {"id": file["id"], "title": file["title"], "uri": file["uri"]}
        if revision is not None:
            entry.update(revision=revision, view_url=self._revision_view_url(file["id"], revision))
        return entry

    def family_search(self, args, caller):
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            scope = {"sphere": project["sphere"]}
        offset = args.get("offset", 0)
        query = text(args.get("query"), "query", required=True)
        response = fam_know.recall(
            query, scope=scope, offset=offset, limit=12, granularity="passage",
            per_document=1, timeout_s=5,
        )
        if not response["ok"]:
            return {"ok": True, "state": "unavailable", "items": [], "next_offset": None}
        result = response["result"]
        hits, items = result.get("hits", []), []
        for hit in hits:
            address = fam_open.parse(hit.get("uri"))
            if address and address["id"]:
                items.append({
                    "uri": address["uri"], "app": address["app"],
                    "locator": hit.get("locator") or address["locator"],
                    "title": (hit.get("title") or address["uri"])[:200],
                    "snippet": (hit.get("snippet") or "")[:320],
                })
        next_offset = offset + len(hits) if hits and result.get("has_more") else None
        return {"ok": True, "state": "cached" if response.get("cached") else "ready",
                "items": items, "next_offset": next_offset}

    def family_references(self, args, caller):
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            rows = self.db.execute(
                "SELECT uri, locator, title FROM family_references WHERE project_id=? ORDER BY title COLLATE NOCASE, uri, locator",
                (project["id"],),
            )
            return {"ok": True, "references": [dict(row) for row in rows]}

    def family_reference_save(self, args, caller, *, preserve_title=False):
        address = fam_open.parse(args.get("uri"))
        if not address or not address["id"]:
            raise StoreError("use a family element address")
        title = text(args.get("title", ""), "title")
        with self._lock, self.db:
            project = self._project(args.get("project_id"), app_id(caller))
            uri, locator = address["uri"], address["locator"] or ""
            self._save_family_reference(project["id"], uri, locator, title, preserve_title=preserve_title)
            row = self.db.execute(
                "SELECT uri, locator, title FROM family_references WHERE project_id=? AND uri=? AND locator=?",
                (project["id"], uri, locator),
            ).fetchone()
            return {"ok": True, "reference": dict(row)}

    def _save_family_reference(self, project_id, uri, locator, title, *, preserve_title=False):
        self.db.execute(
            """INSERT INTO family_references VALUES (?, ?, ?, ?)
               ON CONFLICT(project_id, uri, locator) DO UPDATE SET title=excluded.title
               WHERE excluded.title != '' AND ? = 0""",
            (project_id, uri, locator, title, preserve_title),
        )

    def family_reference_publish(self, args, caller):
        target = fam_open.parse(args.get("uri"))
        if not target or not target["id"]:
            raise StoreError("use a family element address")
        project_args = {"project_id": args.get("project_id")}
        origin = self._reference_item(project_args, caller)
        published = self._publish_memory_item(origin)
        if published["state"] != "available":
            return published
        with self._lock:
            saved = self.db.execute(
                "SELECT title FROM family_references WHERE project_id=? AND uri=? AND locator=?",
                (origin["scope"]["project"], target["uri"], target["locator"] or ""),
            ).fetchone()
        label = (saved["title"] if saved else "") or target["uri"]
        if target["locator"]:
            label += " · " + target["locator"]
        relation = {
            "from_uri": origin["uri"], "to_uri": target["uri"],
            "rel": "references", "scope": origin["scope"],
            "from_label": origin["title"], "to_label": label,
        }
        return {"ok": True, "state": self._publish_memory_relation(relation),
                "from_uri": origin["uri"], "to_uri": target["uri"], "locator": target["locator"]}

    def _publish_memory_relation(self, relation):
        key = hashlib.sha256(canonical(relation).encode()).hexdigest()
        response = family.call("mopple", "mopple_relate", {**relation, "idempotency_key": key}, timeout=6)
        result = response.get("result")
        accepted = response.get("ok") and not (
            isinstance(result, dict) and (result.get("ok") is False or result.get("isError"))
        )
        return "linked" if accepted else "unavailable"

    def family_reference_remove(self, args, caller):
        address = fam_open.parse(args.get("uri"))
        if not address or not address["id"]:
            raise StoreError("use a family element address")
        with self._lock, self.db:
            project = self._project(args.get("project_id"), app_id(caller))
            result = self.db.execute(
                "DELETE FROM family_references WHERE project_id=? AND uri=? AND locator=?",
                (project["id"], address["uri"], address["locator"] or ""),
            )
            return {"ok": True, "removed": bool(result.rowcount)}

    def _reference_item(self, args, caller):
        with self._lock:
            caller = app_id(caller)
            project = self._project(args.get("project_id"), caller)
            kind, item_id, title = "project", project["id"], project["name"]
            if args.get("file_id"):
                file, _ = self._file(args["file_id"], caller, project_id=project["id"])
                kind, item_id, title = "file", file["id"], file["title"]
            if args.get("anchor_id"):
                anchor = self._anchor_row(args["anchor_id"], caller)
                if anchor["project_id"] != project["id"]:
                    raise StoreError("anchor belongs to a different project", 404)
                kind, item_id, title = "anchor", anchor["id"], anchor["label"]
            return {
                "uri": f"hoard://atlas/{kind}/{item_id}", "kind": kind, "title": title,
                "scope": {"sphere": project["sphere"], "project": project["id"]},
            }

    def _memory_card(self, item):
        response = fam_know.get(
            item["uri"], scope={"sphere": item["scope"]["sphere"]},
            include_silenced=True, timeout_s=4,
        )
        if not response["ok"]:
            return {"ok": True, "uri": item["uri"], "state": "unavailable"}
        for existing in response["result"].get("items", []):
            if existing["uri"] == item["uri"]:
                return {"ok": True, "uri": item["uri"], "state": "available", "title": existing["title"]}
        return {"ok": True, "uri": item["uri"], "state": "missing"}

    def memory_status(self, args, caller):
        return self._memory_card(self._reference_item(args, caller))

    def memory_publish(self, args, caller):
        return self._publish_memory_item(self._reference_item(args, caller))

    def _publish_memory_item(self, item):
        card = self._memory_card(item)
        if card["state"] != "missing":
            return card
        key = hashlib.sha256(canonical(item).encode()).hexdigest()
        response = fam_know.remember(item, idempotency_key=key, timeout_s=4)
        state = "available" if response["ok"] else "pending" if response.get("queued") else "unavailable"
        return {"ok": True, "uri": item["uri"], "state": state}

    def study_card_create(self, args, caller):
        item = self._reference_item(args, caller)
        front = text(args.get("front"), "front", maximum=8000, required=True)
        back = text(args.get("back"), "back", maximum=16000, required=True)
        deck = text(args.get("deck"), "deck", required=True)
        source_ref = item["uri"]
        response = family.call("hypatia", "cards_add", {
            "deck": deck,
            "cards": [{"front": front, "back": back, "source_ref": source_ref, "source": item["title"]}],
        }, timeout=12)
        result = response.get("result")
        if not response.get("ok") or isinstance(result, dict) and (
            result.get("ok") is False or result.get("isError")
        ):
            return {"ok": True, "state": "unconfirmed", "source_ref": source_ref}
        return {"ok": True, "state": "created", "source_ref": source_ref, "result": result}

    def file_dataset_create(self, args, caller):
        with self._lock:
            file, project = self._file(args.get("file_id"), app_id(caller))
            source = self._file_view(file, project)
            project_id = project["id"]
        if not source["exists"]:
            return {"ok": True, "state": "missing", "source_ref": source["uri"], "datasets": []}
        with self._lock, self.db:
            source = self._file_view(self._refresh(file, project), project)

        name = f"atlas_{source['id']}_{Path(source['path']).stem}"[:200]
        response = family.call("nightingale", "data_ingest", {
            "kind": "file", "path": source["path"], "name": name,
        }, timeout=100)
        result = response.get("result")
        datasets = []
        if response.get("ok") and isinstance(result, dict) and result.get("ok") is not False and not result.get("isError"):
            for dataset in result.get("datasets", [result]):
                if not isinstance(dataset, dict) or type(dataset.get("id")) is not int:
                    continue
                uri = f"hoard://nightingale/dataset/{dataset['id']}"
                datasets.append({"uri": uri, "title": dataset["name"]})
        if datasets:
            with self._lock, self.db:
                for dataset in datasets:
                    self._save_family_reference(project_id, dataset["uri"], "", dataset["title"])
                    self.db.execute(
                        """INSERT INTO file_datasets (file_id, uri, title, revision) VALUES (?, ?, ?, ?)
                           ON CONFLICT(file_id, uri) DO UPDATE SET title=excluded.title, revision=excluded.revision""",
                        (file["id"], dataset["uri"], dataset["title"], source["revision"]),
                    )
        return {"ok": True, "state": "created" if datasets else "unavailable",
                "source_ref": source["uri"], "datasets": datasets}

    def file_dataset_list(self, args, caller):
        with self._lock:
            file, _ = self._file(args.get("file_id"), app_id(caller))
            rows = self.db.execute(
                "SELECT uri, title FROM file_datasets WHERE file_id=? ORDER BY title COLLATE NOCASE, uri",
                (file["id"],),
            )
            return {"ok": True, "datasets": [dict(row) for row in rows]}

    def file_dataset_publish(self, args, caller):
        with self._lock:
            file, project = self._file(args.get("file_id"), app_id(caller))
            dataset = self.db.execute(
                "SELECT uri, title FROM file_datasets WHERE file_id=? AND uri=?",
                (file["id"], args.get("uri")),
            ).fetchone()
            if dataset is None:
                raise StoreError("dataset not found for this file", 404)
            source = self._reference_item({"project_id": project["id"], "file_id": file["id"]}, caller)
            output = {**dict(dataset), "scope": source["scope"], "kind": "dataset"}

        for item in (source, output):
            card = self._publish_memory_item(item)
            if card["state"] != "available":
                return card
        relation = {
            "from_uri": output["uri"], "to_uri": source["uri"], "rel": "derived_from",
            "scope": source["scope"], "from_label": output["title"], "to_label": source["title"],
        }
        return {"ok": True, "state": self._publish_memory_relation(relation),
                "from_uri": output["uri"], "to_uri": source["uri"]}

    def study_source_add(self, args, caller):
        subject = text(args.get("subject"), "subject", required=True)
        with self._lock:
            file, project = self._file(args.get("file_id"), app_id(caller))
            source = self._file_view(file, project)
        if not source["exists"]:
            return {"ok": True, "state": "missing", "source_ref": source["uri"]}
        response = family.call("hypatia", "source_add", {
            "subject": subject, "path": source["path"], "wait_s": 0,
        }, timeout=12)
        result = response.get("result")
        accepted = response.get("ok") and not (
            isinstance(result, dict) and (result.get("ok") is False or result.get("isError"))
        )
        return {"ok": True, "state": "registered" if accepted else "unavailable",
                "source_ref": source["uri"], "result": result}


class CatalogueWorkspace(FileImpact, _Catalogue):
    """The whole catalogue, with what each change leaves out of date."""
