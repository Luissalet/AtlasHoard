"""Copy exact file revisions without changing the registered original."""

import hashlib
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

from .store import StoreError, app_id


def copy_verified(source, target, revision, size, *, capture=None):
    hasher = hashlib.sha256()
    remaining = size
    while remaining:
        chunk = source.read(min(remaining, 64 * 1024))
        if not chunk:
            return False
        hasher.update(chunk)
        if capture is None:
            target.write(chunk)
        elif capture:
            sample = chunk[:capture]
            target.write(sample)
            capture -= len(sample)
        remaining -= len(chunk)
    return not source.read(1) and revision == "sha256:" + hasher.hexdigest()


class RevisionCopies:
    def _init_revision_copies(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS revision_working_copies (
            file_id TEXT PRIMARY KEY REFERENCES files(id), source_id TEXT NOT NULL REFERENCES files(id),
            source_revision TEXT NOT NULL)""")
        self.db.execute("""CREATE INDEX IF NOT EXISTS revision_working_copies_source
                           ON revision_working_copies(source_id, source_revision)""")

    @staticmethod
    def _revision_view_url(file_id, revision):
        return "/?" + urlencode({"file": file_id, "revision": revision})

    def _working_copies(self, file_id, revision):
        rows = self.db.execute(
            """SELECT f.id, f.title FROM revision_working_copies AS c
               JOIN files AS f ON f.id=c.file_id
               WHERE c.source_id=? AND c.source_revision=? ORDER BY c.rowid DESC""",
            (file_id, revision),
        )
        return [{"id": row["id"], "title": row["title"], "uri": f"hoard://atlas/file/{row['id']}"} for row in rows]

    def _working_copy_origin(self, file_id):
        row = self.db.execute(
            """SELECT f.id, f.title, c.source_revision FROM revision_working_copies AS c
               JOIN files AS f ON f.id=c.source_id WHERE c.file_id=?""", (file_id,),
        ).fetchone()
        if row is None:
            return None
        return {"id": row["id"], "uri": f"hoard://atlas/file/{row['id']}", "title": row["title"],
                "revision": row["source_revision"], "view_url": self._revision_view_url(row["id"], row["source_revision"])}

    def file_revision_copy(self, args, caller):
        caller = app_id(caller)
        temporary, linked = None, None

        def create():
            nonlocal temporary, linked
            file, project = self._file(args["file_id"], caller)
            revision = self.db.execute(
                """SELECT seq, revision, size FROM file_revisions WHERE file_id=? AND (revision=? OR CAST(seq AS TEXT)=?)
                   ORDER BY seq DESC LIMIT 1""", (file["id"], str(args["revision"]), str(args["revision"])),
            ).fetchone()
            if revision is None:
                raise StoreError("revision is not registered", 404)
            source, filename, _ = self.download_source(file["id"], caller, revision["revision"])
            name = Path(filename)
            relative = self._reserve_upload_path(project, f"{name.stem} - r{revision['seq']}{name.suffix}")
            target = self._path(project, relative, must_exist=False)
            try:
                with source.open("rb") as stream, NamedTemporaryFile(dir=target.parent, delete=False) as stage:
                    temporary = Path(stage.name)
                    if not copy_verified(stream, stage, revision["revision"], revision["size"]):
                        raise StoreError("revision is no longer available", 409)
                os.link(temporary, target)
            except FileNotFoundError:
                raise StoreError("revision is no longer available", 409) from None
            except FileExistsError:
                raise StoreError("the destination was occupied while creating the copy", 409) from None
            linked = target
            copied = self._register(project, relative, project["owner"], target.name)
            self.db.execute("INSERT INTO revision_working_copies VALUES (?, ?, ?)",
                            (copied["id"], file["id"], revision["revision"]))
            return {"ok": True, "file": copied, "source": self._working_copy_origin(copied["id"])}

        try:
            return self._mutate("atlas_file_revision_copy", args, caller, create)
        except Exception:
            if linked is not None and linked.is_file() and temporary.is_file() and linked.samefile(temporary):
                linked.unlink()
            raise
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _revision_copy_path(self, file_id, revision):
        if not isinstance(revision, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", revision):
            return None
        return self.data_dir / "revisions" / file_id / revision.split(":", 1)[1]

    def _registered_source_path(self, file_id, caller, revision=None):
        with self._lock:
            file, project = self._file(file_id, caller)
            source = self._file_view(file, project)
            original = Path(source["path"])
            kept = self._revision_copy_path(file["id"], revision)
            if kept is not None and kept.is_file():
                return kept, original.name, True
            if not source["exists"]:
                raise StoreError("file is missing from disk", 404)
            return original, original.name, False

    def file_revision_keep(self, args, caller):
        selected = self.file_revision(args, caller)
        if selected["state"] != "available" or selected["kept"]:
            return selected
        file_id, revision = args["file_id"], selected["ref"]["revision"]
        target = self._revision_copy_path(file_id, revision)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            original = self.registered_original(file_id, caller)
            with original.open("rb") as source, NamedTemporaryFile(dir=target.parent, delete=False) as stage:
                temporary = stage.name
                if not copy_verified(source, stage, revision, selected["size_bytes"]):
                    return {**selected, "state": "revision_unavailable", "download_url": None}
            with self._lock:
                if not target.is_file():
                    os.replace(temporary, target)
            return {**selected, "kept": True}
        except FileNotFoundError:
            return {**selected, "state": "revision_unavailable", "download_url": None}
        finally:
            if temporary is not None:
                Path(temporary).unlink(missing_ok=True)
