"""Send family handoffs and keep the confirmed destination on the source card."""

import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from .hoard_link import fam_open, family
from .store import app_id, canonical


HANDOFF_APPS = {"dataset_from_revision": "nightingale", "study_import_passages": "hypatia"}


class OutgoingDeliveries:
    def _init_outgoing_deliveries(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS outgoing_deliveries (
            request_id TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES files(id), operation TEXT NOT NULL,
            revision TEXT NOT NULL, receipt TEXT NOT NULL, envelope TEXT,
            title TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'done')""")
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(outgoing_deliveries)")}
        for name, definition in (("envelope", "TEXT"), ("title", "TEXT NOT NULL DEFAULT ''"),
                                 ("state", "TEXT NOT NULL DEFAULT 'done'")):
            if name not in columns:
                self.db.execute(f"ALTER TABLE outgoing_deliveries ADD COLUMN {name} {definition}")

    def _sent_file_rows(self, file_id, operation, revision=None):
        query = "SELECT receipt FROM outgoing_deliveries WHERE file_id=? AND operation=? AND state='done'"
        params = (file_id, operation)
        if revision is not None:
            query += " AND revision=?"
            params += (revision,)
        rows = self.db.execute(query + " ORDER BY rowid DESC", params)
        return [json.loads(row["receipt"]) for row in rows]

    def _outgoing_row(self, request_id):
        return self.db.execute("SELECT * FROM outgoing_deliveries WHERE request_id=?", (request_id,)).fetchone()

    @staticmethod
    def _outgoing_view(row, title):
        return {"app": HANDOFF_APPS[row["operation"]], "title": row["title"] or title,
                "revision": row["revision"], "receipt": json.loads(row["receipt"])}

    def file_outgoing_deliveries(self, args, caller):
        with self._lock:
            file, _ = self._file(args.get("file_id"), app_id(caller))
            rows = self.db.execute(
                "SELECT * FROM outgoing_deliveries WHERE file_id=? ORDER BY rowid DESC", (file["id"],),
            )
            return {"ok": True, "deliveries": [self._outgoing_view(row, file["title"]) for row in rows]}

    def file_delivery_resume(self, args, caller):
        with self._lock:
            row = self._outgoing_row(args["request_id"])
            if row is None:
                return {"status": "missing", "request_id": args["request_id"]}
            _, project = self._file(row["file_id"], app_id(caller))
        return self._advance_delivery(row, project, recheck=True)

    def _send_file_handoff(self, file, project, operation, origin, payload, flow_id, title, *, set_id=None):
        app = HANDOFF_APPS[operation]
        envelope = {
            "v": 1, "origin": origin, "scope": {"sphere": project["sphere"], "project": project["id"]},
            "project": {"uri": f"hoard://atlas/project/{project['id']}", "revision": str(project["created"])},
            "payload": payload,
        }
        request_id = "atlas-" + hashlib.sha256(canonical([app, operation, envelope, flow_id]).encode()).hexdigest()
        envelope.update(request_id=request_id, flow_id=flow_id or request_id)
        with self._lock, self.db:
            row = self._outgoing_row(request_id)
            recheck = row is not None
            if row is None:
                initial = {"status": "pending", "request_id": request_id}
                self.db.execute(
                    """INSERT INTO outgoing_deliveries
                       (request_id, file_id, operation, revision, receipt, envelope, title, state)
                       VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')""",
                    (request_id, file["id"], operation, origin["revision"], canonical(initial), canonical(envelope), title),
                )
                row = self._outgoing_row(request_id)
            if set_id is not None:
                self.db.execute(
                    "INSERT OR IGNORE INTO reference_set_deliveries SELECT id, ? FROM reference_sets WHERE id=?",
                    (request_id, set_id),
                )
        return self._advance_delivery(row, project, recheck)

    @staticmethod
    def _delivery_reply(response, request_id, app):
        unavailable = {"status": "unavailable", "request_id": request_id}
        if response.get("error"):
            unavailable["error"] = str(response["error"])[:300]
        receipt = response.get("result")
        if not response.get("ok") or not isinstance(receipt, dict) or receipt.get("request_id") != request_id:
            return unavailable
        if receipt.get("status") in ("pending", "failed", "missing"):
            return receipt
        result = receipt.get("result")
        if receipt.get("status") != "done" or not isinstance(result, dict):
            return unavailable
        address = fam_open.parse(result.get("uri"))
        if not address or address["app"] != app or not result.get("revision"):
            return unavailable
        return receipt

    def _advance_delivery(self, row, project, recheck):
        if row["state"] == "done":
            return json.loads(row["receipt"])

        operation, request_id = row["operation"], row["request_id"]
        app = HANDOFF_APPS[operation]
        receipt = None
        if recheck:
            response = family.call(app, "family_delivery_get", {"request_id": request_id}, timeout=12)
            receipt = self._delivery_reply(response, request_id, app)
        if (receipt is None or receipt["status"] in ("missing", "unavailable")
                or receipt["status"] == "failed" and receipt.get("retryable")):
            response = family.call(app, operation, json.loads(row["envelope"]), timeout=100)
            receipt = self._delivery_reply(response, request_id, app)

        with self._lock, self.db:
            self.db.execute(
                "UPDATE outgoing_deliveries SET receipt=?, state=? WHERE request_id=? AND state<>'done'",
                (canonical(receipt), receipt["status"], request_id),
            )
            saved = self._outgoing_row(request_id)
            receipt = json.loads(saved["receipt"])
            if receipt["status"] == "done":
                ref = receipt["result"]
                address = fam_open.parse(ref["uri"])
                locator = ref.get("locator") or address["locator"] or ""
                self._save_family_reference(project["id"], address["uri"], locator, row["title"])
            return receipt

    def file_dataset_send_revision(self, args, caller):
        selected = self.file_revision_keep(args, caller)
        if selected["state"] != "available" or not selected["kept"]:
            return {"status": "revision_unavailable"}
        with self._lock:
            file, project = self._file(args.get("file_id"), app_id(caller))
        ref = selected["ref"]
        suffix = Path(selected["filename"]).suffix.lower()
        mime = {".csv": "text/csv", ".tsv": "text/tab-separated-values"}.get(suffix, "application/octet-stream")
        payload = {
            "table": {"file": ref, "mime": mime, "sha256": ref["revision"].removeprefix("sha256:"),
                      "size_bytes": selected["size_bytes"]},
            "columns": args["columns"], "row_key": args["row_key"],
        }
        return self._send_file_handoff(file, project, "dataset_from_revision", ref, payload,
                                       args.get("flow_id"), args.get("title") or file["title"])


    def study_notebooks(self, args, caller):
        response = family.call("hypatia", "subjects_list", {}, timeout=12)
        result = response.get("result")
        if not response.get("ok") or not isinstance(result, dict):
            return {"status": "unavailable", "notebooks": []}
        notebooks = []
        for subject in result.get("subjects", []):
            subject_id = str(subject["id"])
            notebooks.append({
                "title": subject.get("name") or subject.get("title") or subject_id,
                "ref": subject.get("ref") or {"uri": f"hoard://hypatia/subject/{quote(subject_id, safe='')}",
                                              "revision": "current"},
            })
        return {"status": "available", "notebooks": notebooks}

    def _file_passages(self, file_id, revision=None):
        query = "SELECT id, label, revision, selector FROM anchors WHERE file_id=? AND kind='text'"
        params = (file_id,)
        if revision is not None:
            query += " AND revision=?"
            params += (revision,)
        rows = self.db.execute(query + " ORDER BY created, id", params)
        return [
            {"id": row["id"], "title": row["label"],
             "source": {"uri": f"hoard://atlas/anchor/{row['id']}", "revision": row["revision"]},
             "excerpt": json.loads(row["selector"])["quote"]}
            for row in rows
        ]

    def file_study_passages(self, args, caller):
        with self._lock:
            file, _ = self._file(args.get("file_id"), app_id(caller))
            revision = args.get("revision")
            return {"ok": True, "passages": self._file_passages(file["id"], revision),
                    "notebooks": self._sent_file_rows(file["id"], "study_import_passages", revision)}

    def _study_passages_in_set(self, saved, project, caller):
        ordered = {}
        for reference in saved["files"]:
            file_id = reference["uri"].rsplit("/", 1)[-1]
            file, _ = self._file(file_id, caller, project["id"])
            for passage in self._file_passages(file_id, reference["revision"]):
                ordered.setdefault(passage["id"], (file, passage))
        return list(ordered.values())

    def reference_set_study_passages(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            saved, project = self._reference_set_record(args, caller)
            passages = self._study_passages_in_set(saved, project, caller)
            rows = self.db.execute(
                """SELECT outgoing.* FROM reference_set_deliveries AS linked
                   JOIN outgoing_deliveries AS outgoing ON outgoing.request_id=linked.request_id
                   WHERE linked.set_id=? ORDER BY outgoing.rowid DESC""", (saved["id"],),
            )
            return {"ok": True, "passage_count": len(passages),
                    "deliveries": [self._outgoing_view(row, saved["name"]) for row in rows]}

    def reference_set_study_send(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            saved, project = self._reference_set_record(args, caller)
            entries = self._study_passages_in_set(saved, project, caller)
        if not entries:
            return {"status": "passages_unavailable"}
        file, first = entries[0]
        passages = [{"source": passage["source"], "excerpt": passage["excerpt"]} for _, passage in entries]
        payload = {"passages": passages, "notebook": args["notebook"]}
        return self._send_file_handoff(file, project, "study_import_passages", first["source"], payload,
                                       f"reference-set-{saved['id']}", args.get("title") or saved["name"],
                                       set_id=saved["id"])

    def study_passages_send(self, args, caller):
        with self._lock:
            file, project = self._file(args.get("file_id"), app_id(caller))
            choices = {passage["id"]: passage for passage in self._file_passages(file["id"])}
            selected = args["anchor_ids"]
            if not selected or any(value not in choices for value in selected):
                return {"status": "passages_unavailable"}
            passages = [{"source": choices[value]["source"], "excerpt": choices[value]["excerpt"]} for value in selected]
        notebook = args["notebook"]
        payload = {"passages": passages, "notebook": notebook}
        return self._send_file_handoff(file, project, "study_import_passages", passages[0]["source"], payload,
                                       args.get("flow_id"), args.get("title") or file["title"])
