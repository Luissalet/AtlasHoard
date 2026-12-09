"""Send family handoffs and keep the confirmed destination on the source card."""

import hashlib
import json
from pathlib import Path
from urllib.parse import quote

from .hoard_link import fam_open, family
from .store import app_id, canonical


class OutgoingDeliveries:
    def _init_outgoing_deliveries(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS outgoing_deliveries (
            request_id TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES files(id), operation TEXT NOT NULL,
            revision TEXT NOT NULL, receipt TEXT NOT NULL)""")

    def _sent_file_rows(self, file_id, operation, revision=None):
        query = "SELECT receipt FROM outgoing_deliveries WHERE file_id=? AND operation=?"
        params = (file_id, operation)
        if revision is not None:
            query += " AND revision=?"
            params += (revision,)
        rows = self.db.execute(query + " ORDER BY rowid DESC", params)
        return [json.loads(row["receipt"]) for row in rows]

    def _send_file_handoff(self, file, project, app, operation, origin, payload, flow_id, title):
        envelope = {
            "v": 1, "origin": origin, "scope": {"sphere": project["sphere"], "project": project["id"]},
            "project": {"uri": f"hoard://atlas/project/{project['id']}", "revision": str(project["created"])},
            "payload": payload,
        }
        request_id = "atlas-" + hashlib.sha256(canonical([app, operation, envelope, flow_id]).encode()).hexdigest()
        envelope.update(request_id=request_id, flow_id=flow_id or request_id)
        with self._lock:
            saved = self.db.execute("SELECT receipt FROM outgoing_deliveries WHERE request_id=?", (request_id,)).fetchone()
            if saved is not None:
                return json.loads(saved["receipt"])

        response = family.call(app, operation, envelope, timeout=100)
        unavailable = {"status": "unavailable", "request_id": request_id}
        receipt = response.get("result")
        if not response.get("ok") or not isinstance(receipt, dict) or receipt.get("request_id") != request_id:
            return unavailable
        if receipt.get("status") in ("pending", "failed"):
            return receipt
        result = receipt.get("result")
        if receipt.get("status") != "done" or not isinstance(result, dict):
            return unavailable
        address = fam_open.parse(result.get("uri"))
        if not address or address["app"] != app or not result.get("revision"):
            return unavailable

        with self._lock, self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO outgoing_deliveries VALUES (?, ?, ?, ?, ?)",
                (request_id, file["id"], operation, origin["revision"], canonical(receipt)),
            )
            saved = self.db.execute("SELECT receipt FROM outgoing_deliveries WHERE request_id=?", (request_id,)).fetchone()
            receipt = json.loads(saved["receipt"])
            ref = receipt["result"]
            address = fam_open.parse(ref["uri"])
            self._save_family_reference(project["id"], address["uri"], ref.get("locator") or address["locator"] or "", title)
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
        return self._send_file_handoff(file, project, "nightingale", "dataset_from_revision", ref, payload,
                                       args.get("flow_id"), args.get("title") or file["title"])


    def study_notebooks(self, args, caller):
        response = family.call("hypatia", "subjects_list", {}, timeout=12)
        result = response.get("result")
        if not response.get("ok") or not isinstance(result, dict):
            return {"status": "unavailable", "notebooks": []}
        notebooks = []
        for subject in result.get("subjects", []):
            subject_id = subject["id"]
            notebooks.append({
                "title": subject.get("name") or subject_id,
                "ref": subject.get("ref") or {"uri": f"hoard://hypatia/subject/{quote(subject_id, safe='')}",
                                              "revision": "current"},
            })
        return {"status": "available", "notebooks": notebooks}

    def _file_passages(self, file_id):
        rows = self.db.execute(
            "SELECT id, label, revision, selector FROM anchors WHERE file_id=? AND kind='text' ORDER BY created, id",
            (file_id,),
        )
        return [
            {"id": row["id"], "title": row["label"],
             "source": {"uri": f"hoard://atlas/anchor/{row['id']}", "revision": row["revision"]},
             "excerpt": json.loads(row["selector"])["quote"]}
            for row in rows
        ]

    def file_study_passages(self, args, caller):
        with self._lock:
            file, _ = self._file(args.get("file_id"), app_id(caller))
            return {"ok": True, "passages": self._file_passages(file["id"]),
                    "notebooks": self._sent_file_rows(file["id"], "study_import_passages")}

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
        return self._send_file_handoff(file, project, "hypatia", "study_import_passages", passages[0]["source"], payload,
                                       args.get("flow_id"), args.get("title") or file["title"])
