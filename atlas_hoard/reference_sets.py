"""Save ordered snapshots of a project's registered file references."""

import json
import secrets
import time
from urllib.parse import urlencode

from .store import StoreError, app_id, canonical, text


class ReferenceSets:
    def _init_reference_sets(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS reference_sets (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL, files TEXT NOT NULL, created REAL NOT NULL)""")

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
            set_id = secrets.token_hex(8)
            self.db.execute(
                "INSERT INTO reference_sets VALUES (?, ?, ?, ?, ?)",
                (set_id, context["project_id"], name, canonical(files), time.time()),
            )
            row = self.db.execute("SELECT * FROM reference_sets WHERE id=?", (set_id,)).fetchone()
            return {"ok": True, "set": self._reference_set(row)}

    def reference_set_remove(self, args, caller):
        with self._lock, self.db:
            project = self._project(args.get("project_id"), app_id(caller))
            result = self.db.execute(
                "DELETE FROM reference_sets WHERE project_id=? AND id=?",
                (project["id"], args.get("id")),
            )
            return {"ok": True, "removed": bool(result.rowcount)}
