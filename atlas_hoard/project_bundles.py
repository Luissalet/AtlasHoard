"""Build a portable archive from registered files in one project."""

import hashlib
import json
import os
from pathlib import Path
import re
from shutil import copyfileobj
from tempfile import TemporaryFile
from urllib.parse import urlencode
from zipfile import ZIP_DEFLATED, ZipFile

from .revision_copies import copy_verified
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
    def _bundle_filename(title):
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")
        return f"{title or 'project'} - Atlas.zip"

    def project_bundle(self, args, caller):
        project, files = self._bundle_selection(args, caller)
        query = urlencode({"project_id": project["id"], "file_id": [file["id"] for file in files]}, doseq=True)
        return {"ok": True, "download_url": f"{PROJECT_BUNDLE_PATH}?{query}",
                "filename": self._bundle_filename(project["name"]), "file_count": len(files)}

    def write_project_bundle(self, args, caller, stream):
        project, files = self._bundle_selection(args, caller)
        manifest = {"project": {"uri": f"hoard://atlas/project/{project['id']}", "title": project["name"]},
                    "files": []}
        with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
            for file in files:
                manifest["files"].append(self._bundle_entry(archive, file))
            archive.writestr("atlas-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return self._bundle_filename(project["name"])

    def reference_set_bundle(self, args, caller):
        saved, project = self._reference_set_record(args, caller)
        query = urlencode({"project_id": project["id"], "set_id": saved["id"]})
        return {"ok": True, "download_url": f"{PROJECT_BUNDLE_PATH}?{query}",
                "filename": self._bundle_filename(saved["name"]), "file_count": len(saved["files"])}

    def write_reference_set_bundle(self, args, caller, stream):
        caller = app_id(caller)
        saved, project = self._reference_set_record(args, caller)
        manifest = {
            "project": {"uri": f"hoard://atlas/project/{project['id']}", "title": project["name"]},
            "set": {key: saved[key] for key in ("id", "name", "created")},
            "files": [],
        }
        with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
            for index, file in enumerate(saved["files"], start=1):
                file_id = file["uri"].rsplit("/", 1)[-1]
                reference = {"id": file_id, "revision": file["revision"]}
                entry = self._bundle_revision(archive, project, reference, caller,
                                              role="reference", folder=f"files/{index}")
                manifest["files"].append({**entry, "title": file["title"], "view_url": file["view_url"],
                                          "present_when_saved": file["present_when_saved"]})
            archive.writestr("atlas-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return self._bundle_filename(saved["name"])

    def result_bundle(self, args, caller):
        record, _, output = self._result_record(args.get("result_id"), app_id(caller))
        return {"ok": True, "download_url": PROJECT_BUNDLE_PATH + "?" + urlencode({"result_id": record["id"]}),
                "filename": self._bundle_filename(output["title"]), "result_uri": f"hoard://atlas/result/{record['id']}"}

    def write_result_bundle(self, result_id, caller, stream):
        caller = app_id(caller)
        record, project, output = self._result_record(result_id, caller)
        manifest = {
            "project": {"uri": f"hoard://atlas/project/{project['id']}", "title": project["name"]},
            "result": {"uri": f"hoard://atlas/result/{record['id']}", "recipe": json.loads(record["recipe"])},
            "files": [],
        }
        original = {"id": output["id"], "revision": record["output_revision"]}
        with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=3) as archive:
            manifest["files"].append(self._bundle_revision(archive, project, original, caller,
                                                           role="output", folder="output"))
            for source in json.loads(record["sources"]):
                manifest["files"].append(self._bundle_revision(archive, project, source, caller,
                                                               role="source", folder=f"sources/{source['id']}"))
            archive.writestr("atlas-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        return self._bundle_filename(output["title"])

    def _bundle_revision(self, archive, project, reference, caller, *, role, folder):
        file_id, revision = reference["id"], reference["revision"]
        with self._lock:
            file, _ = self._file(file_id, caller, project["id"])
        entry = {
            "role": role, "uri": f"hoard://atlas/file/{file_id}", "title": file["title"],
            "revision": revision, "view_url": self._revision_view_url(file_id, revision),
            "state": "revision_unavailable",
        }
        try:
            path, filename, _ = self.download_source(file_id, caller, revision)
            source = path.open("rb")
        except StoreError as exc:
            if exc.status != 404:
                raise
            return entry
        except FileNotFoundError:
            return entry
        except OSError:
            return {**entry, "state": "unavailable"}
        with source, TemporaryFile() as staging:
            try:
                size = os.fstat(source.fileno()).st_size
                if not copy_verified(source, staging, revision, size):
                    return entry
            except OSError:
                return {**entry, "state": "unavailable"}
            staging.seek(0)
            name = f"{folder}/{filename}"
            with archive.open(name, "w", force_zip64=True) as member:
                copyfileobj(staging, member, length=64 * 1024)
        return {**entry, "state": "included", "entry": name, "size_bytes": size}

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
