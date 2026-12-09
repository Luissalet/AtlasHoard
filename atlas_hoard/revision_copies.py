"""Copy exact file revisions without changing the registered original."""

import hashlib
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .store import StoreError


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
