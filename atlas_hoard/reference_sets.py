"""Save ordered snapshots of a project's registered file references."""

import json
import secrets
import time
from urllib.parse import urlencode

from .hoard_link import fam_open
from .store import StoreError, app_id, canonical, text


class ReferenceSets:
    def _init_reference_sets(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS reference_sets (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL, files TEXT NOT NULL, created REAL NOT NULL)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS reference_set_deliveries (
            set_id TEXT NOT NULL REFERENCES reference_sets(id) ON DELETE CASCADE,
            request_id TEXT NOT NULL REFERENCES outgoing_deliveries(request_id),
            PRIMARY KEY (set_id, request_id))""")

    @staticmethod
    def _reference_set(row):
        fields = {"project": row["project_id"], "reference_set": row["id"]}
        return {**dict(row), "files": json.loads(row["files"]), "view_url": "/?" + urlencode(fields)}

    def _reference_set_record(self, args, caller):
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            row = self.db.execute(
                "SELECT * FROM reference_sets WHERE project_id=? AND id=?",
                (project["id"], args.get("id")),
            ).fetchone()
            if row is None:
                raise StoreError("reference set not found", 404)
            return self._reference_set(row), project

    def reference_sets(self, args, caller):
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            rows = self.db.execute(
                "SELECT * FROM reference_sets WHERE project_id=? ORDER BY created DESC, id",
                (project["id"],),
            )
            return {"ok": True, "sets": [self._reference_set(row) for row in rows]}

    def reference_set_get(self, args, caller):
        saved, _ = self._reference_set_record(args, caller)
        return {"ok": True, "set": saved}

    def reference_set_save(self, args, caller):
        name = text(args.get("name", ""), "name") or "Reference set"
        with self._lock, self.db:
            context = self.context(args, app_id(caller))["context"]
            files = [{
                "uri": file["uri"], "title": file["title"], "revision": file["revision"],
                "view_url": self._revision_view_url(file["id"], file["revision"]),
                "present_when_saved": file["exists"],
            } for file in context["files"]]
            return self._write_reference_set(context["project_id"], name, files)

    def _write_reference_set(self, project_id, name, files):
        set_id = secrets.token_hex(8)
        self.db.execute(
            "INSERT INTO reference_sets VALUES (?, ?, ?, ?, ?)",
            (set_id, project_id, name, canonical(files), time.time()),
        )
        row = self.db.execute("SELECT * FROM reference_sets WHERE id=?", (set_id,)).fetchone()
        return {"ok": True, "set": self._reference_set(row)}

    def reference_set_from_deliveries(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            if args.get("id") is not None:
                saved, project = self._reference_set_record(args, caller)
            else:
                saved = None
                project = self._project(args.get("project_id"), caller)
            files = saved["files"] if saved is not None else []
            seen = {(entry["uri"], entry["revision"]) for entry in files}
            previous_count = len(files)
            for request_id in args.get("request_ids", []):
                record = self._delivery_record(request_id)
                if record is None or record["project_id"] != project["id"]:
                    raise StoreError("delivery not found in this project", 404)
                reference = json.loads(record["receipt"])["result"]
                file_id, revision = record["file_id"], reference["revision"]
                key = (f"hoard://atlas/file/{file_id}", revision)
                if key in seen:
                    continue
                seen.add(key)
                files.append(self._snapshot_reference(file_id, revision, project, caller))
            if saved is not None:
                added = len(files) - previous_count
                if added:
                    self._store_reference_set_files(saved)
                return {"ok": True, "set": saved, "added": added}
            name = text(args.get("name", ""), "name") or "Received files"
            return self._write_reference_set(project["id"], name, files)

    def _snapshot_reference(self, file_id, revision, project, caller):
        file, _ = self._file(file_id, caller, project["id"])
        copy = self._revision_copy_path(file_id, revision)
        available = bool(copy and copy.is_file())
        if not available:
            try:
                current = self._refresh(file, project)
                available = current["state"] == "available" and current["revision"] == revision
            except (OSError, StoreError):
                available = False
        return {"uri": f"hoard://atlas/file/{file_id}", "title": file["title"], "revision": revision,
                "view_url": self._revision_view_url(file_id, revision), "present_when_saved": available}

    def reference_set_from_result(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            result, project, output = self._result_record(args.get("result_id"), caller)
            refs = [{"id": output["id"], "revision": result["output_revision"]}, *json.loads(result["sources"])]
            files = [self._snapshot_reference(ref["id"], ref["revision"], project, caller) for ref in refs]
            name = text(args.get("name", ""), "name") or output["title"]
            return self._write_reference_set(project["id"], name, files)

    def reference_set_copy(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            saved, project = self._reference_set_record(args, caller)
            files = saved["files"]
            prefix = "Copy of"
            if args.get("use_current"):
                prefix = "Current revisions of"
                files = self._current_reference_entries(saved, project, caller)
            name = text(args.get("name", ""), "name") or f"{prefix} {saved['name']}"[:200]
            return self._write_reference_set(project["id"], name, files)

    def _current_reference_entries(self, saved, project, caller):
        entries = {}
        for file in self._compare_reference_entries(saved, project, caller):
            current = file.pop("current")
            file.pop("state")
            if current is None:
                file_id = file["uri"].rsplit("/", 1)[-1]
                kept = self._revision_copy_path(file_id, file["revision"])
                file["present_when_saved"] = bool(kept and kept.is_file())
            else:
                file.update(current, present_when_saved=True)
            entries.setdefault((file["uri"], file["revision"]), file)
        return list(entries.values())

    def reference_set_check(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            saved, project = self._reference_set_record(args, caller)
            files = self._compare_reference_entries(saved, project, caller)
            return {"ok": True, "id": saved["id"], "files": files}

    def _compare_reference_entries(self, saved, project, caller):
        originals, files = {}, []
        for reference in saved["files"]:
            file_id = reference["uri"].rsplit("/", 1)[-1]
            if file_id not in originals:
                registered, _ = self._file(file_id, caller, project["id"])
                try:
                    originals[file_id] = self._refresh(registered, project)
                except FileNotFoundError:
                    originals[file_id] = {"state": "missing"}
                except (OSError, StoreError):
                    originals[file_id] = {"state": "unavailable"}
            original = originals[file_id]
            state = original["state"]
            current = None
            if state == "available":
                revision = original["revision"]
                state = "unchanged" if revision == reference["revision"] else "changed"
                current = {"revision": revision, "view_url": self._revision_view_url(file_id, revision)}
            files.append({**reference, "state": state, "current": current})
        return files

    def reference_set_keep(self, args, caller):
        saved, _ = self._reference_set_record(args, caller)
        files = []
        for reference in saved["files"]:
            file_id = reference["uri"].rsplit("/", 1)[-1]
            try:
                selection = self.file_revision_keep({"file_id": file_id, "revision": reference["revision"]}, caller)
                state = "kept" if selection["kept"] else "revision_unavailable"
            except OSError:
                state = "unavailable"
            files.append({**reference, "state": state})
        return {"ok": True, "id": saved["id"], "files": files}

    def reference_set_add_revision(self, args, caller):
        caller = app_id(caller)
        requested = args["file"]
        address = fam_open.parse(requested["uri"])
        if not address or (address["app"], address["kind"]) != ("atlas", "file"):
            raise StoreError("use an Atlas file reference")
        with self._lock, self.db:
            saved, project = self._reference_set_record(args, caller)
            file, _ = self._file(address["id"], caller, project["id"])
            selection = self.file_revision({"file_id": file["id"], "revision": requested["revision"]}, caller)
            if "view_url" not in selection:
                return {"ok": True, "state": "revision_unavailable"}
            reference = selection["ref"]
            existing = next((entry for entry in saved["files"] if entry["uri"] == reference["uri"]
                             and entry["revision"] == reference["revision"]), None)
            if existing is None:
                saved["files"].append({**reference, "title": file["title"], "view_url": selection["view_url"],
                                       "present_when_saved": selection["state"] == "available"})
                self._store_reference_set_files(saved)
            return {"ok": True, "state": "saved", "set": saved}

    def _store_reference_set_files(self, saved):
        self.db.execute(
            "UPDATE reference_sets SET files=? WHERE project_id=? AND id=?",
            (canonical(saved["files"]), saved["project_id"], saved["id"]),
        )

    def reference_set_edit_entries(self, args, caller):
        file = args["file"]
        action = args["action"]
        with self._lock, self.db:
            saved, _ = self._reference_set_record(args, caller)
            files = saved["files"]
            index = next((i for i, entry in enumerate(files)
                          if entry["uri"] == file["uri"] and entry["revision"] == file["revision"]), None)
            if index is None:
                return {"ok": True, "set": saved}
            if action == "move":
                position = max(0, min(args.get("position", index), len(files) - 1))
                files.insert(position, files.pop(index))
            elif action == "remove":
                files.pop(index)
            else:
                raise StoreError("unknown set edit")
            self._store_reference_set_files(saved)
            return {"ok": True, "set": saved}

    def reference_set_rename(self, args, caller):
        with self._lock, self.db:
            saved, project = self._reference_set_record(args, caller)
            name = text(args.get("name", ""), "name") or saved["name"]
            self.db.execute(
                "UPDATE reference_sets SET name=? WHERE project_id=? AND id=?",
                (name, project["id"], saved["id"]),
            )
            return {"ok": True, "set": {**saved, "name": name}}

    def reference_set_remove(self, args, caller):
        with self._lock, self.db:
            project = self._project(args.get("project_id"), app_id(caller))
            result = self.db.execute(
                "DELETE FROM reference_sets WHERE project_id=? AND id=?",
                (project["id"], args.get("id")),
            )
            return {"ok": True, "removed": bool(result.rowcount)}
