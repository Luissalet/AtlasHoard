"""Build a portable archive from registered files in one project."""

import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode
from zipfile import ZIP_DEFLATED, ZipFile

from .store import StoreError, app_id


PROJECT_BUNDLE_PATH = "/api/project-bundle"


class ProjectBundles:
    def _bundle_selection(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            project = self._project(args.get("project_id"), caller)
            ids = args.get("file_ids")
            if not isinstance(ids, list) or not ids:
                raise StoreError("select at least one registered file")
            files = [self._file_view(self._file(file_id, caller, project["id"])[0], project)
                     for file_id in dict.fromkeys(ids)]
        return project, files

    @staticmethod
    def _bundle_filename(project):
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", project["name"]).strip(" .")
        return f"{title or 'project'} - Atlas.zip"

    def project_bundle(self, args, caller):
        project, files = self._bundle_selection(args, caller)
        query = urlencode({"project_id": project["id"], "file_id": [file["id"] for file in files]}, doseq=True)
        return {"ok": True, "download_url": f"{PROJECT_BUNDLE_PATH}?{query}",
                "filename": self._bundle_filename(project), "file_count": len(files)}

    def write_project_bundle(self, args, caller, stream):
        project, files = self._bundle_selection(args, caller)
        manifest = {"project": {"uri": f"hoard://atlas/project/{project['id']}", "title": project["name"]},
                    "files": []}
        with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
            for file in files:
                manifest["files"].append(self._bundle_entry(archive, file))
            archive.writestr("atlas-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return self._bundle_filename(project)

    @staticmethod
    def _bundle_entry(archive, file):
        entry = {"uri": file["uri"], "title": file["title"], "registered_revision": file["revision"]}
        source = Path(file["path"])
        name = file["relative_path"] or f"external/{file['id']}/{source.name}"
        try:
            original = source.open("rb")
        except FileNotFoundError:
            return {**entry, "state": "missing"}
        except OSError:
            return {**entry, "state": "unavailable"}
        digest = hashlib.sha256()
        size = 0
        with original, archive.open(name, "w", force_zip64=True) as member:
            remaining = os.fstat(original.fileno()).st_size
            while remaining:
                chunk = original.read(min(remaining, 64 * 1024))
                if not chunk:
                    break
                member.write(chunk)
                digest.update(chunk)
                size += len(chunk)
                remaining -= len(chunk)
        return {**entry, "state": "included", "entry": name, "size_bytes": size,
                "revision": "sha256:" + digest.hexdigest()}
