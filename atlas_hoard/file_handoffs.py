"""Receipts for files handed to Atlas by other apps."""

import hashlib
import json
from urllib.parse import quote

from .hoard_link import fam_open
from .store import StoreError, app_id, canonical


class FileHandoffs:
    def _init_file_handoffs(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS file_deliveries (
            request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id),
            file_id TEXT NOT NULL REFERENCES files(id), receipt TEXT NOT NULL)""")

    def _delivery_record(self, request_id):
        return self.db.execute("SELECT * FROM file_deliveries WHERE request_id=?", (request_id,)).fetchone()

    def family_delivery_get(self, args, caller):
        request_id = args["request_id"]
        with self._lock:
            record = self._delivery_record(request_id)
            if record is None:
                return {"status": "missing", "request_id": request_id}
            self._project(record["project_id"], app_id(caller))
            return json.loads(record["receipt"])

    def file_deliveries(self, args, caller):
        with self._lock:
            file, _ = self._file(args.get("file_id"), app_id(caller))
            rows = self.db.execute("SELECT receipt FROM file_deliveries WHERE file_id=? ORDER BY rowid DESC", (file["id"],))
            return {"ok": True, "deliveries": [json.loads(row["receipt"]) for row in rows]}

    def delivery_origin_save(self, args, caller):
        with self._lock:
            record = self._delivery_record(args.get("request_id"))
            if record is None:
                raise StoreError("delivery not found", 404)
            details = json.loads(record["receipt"])["details"]
            origin = details["origin"]
            uri = origin["uri"]
            if origin.get("locator"):
                uri = uri.partition("#")[0] + "#" + quote(origin["locator"], safe="")
            return self.family_reference_save(
                {"project_id": record["project_id"], "uri": uri, "title": details["label"]},
                caller, preserve_title=True,
            )

    def delivery_origin_publish(self, args, caller):
        caller = app_id(caller)
        receipt = self.family_delivery_get(args, caller)
        if receipt["status"] != "done":
            raise StoreError("delivery not found", 404)
        details = receipt["details"]
        origin = dict(details["origin"])
        address = fam_open.parse(origin["uri"])
        if not address or not address["id"]:
            raise StoreError("use a family element address")
        origin["uri"] = address["uri"]
        if not origin.get("locator") and address["locator"]:
            origin["locator"] = address["locator"]
        result = receipt["result"]
        file_id = result["uri"].rsplit("/", 1)[-1]
        with self._lock:
            _, project = self._file(file_id, caller)
            item = self._reference_item({"project_id": project["id"], "file_id": file_id}, caller)
        published = self._publish_memory_item(item)
        if published["state"] != "available":
            return published
        provenance = {
            "operation": details["operation"],
            "origin": origin,
            "result": {**result, "view_url": self._revision_view_url(file_id, result["revision"])},
        }
        relation = {"from_uri": item["uri"], "to_uri": origin["uri"], "rel": "references",
                    "scope": item["scope"], "from_label": item["title"], "source": provenance}
        return {"ok": True, "state": self._publish_memory_relation(relation),
                "from_uri": item["uri"], "to_uri": origin["uri"]}

    def register_work_file(self, args, caller):
        return self._receive_file("register_work_file", args, caller, self._work_file_asset)

    def register_design_table(self, args, caller):
        return self._receive_file("register_design_table", args, caller, self._design_table_asset)

    def _design_table_asset(self, project_id, payload):
        table = payload["table"]
        ref = table["file"]
        address = fam_open.parse(ref["uri"])
        if not address or (address["app"], address["kind"]) != ("atlas", "file"):
            return {"code": "revision_unavailable"}
        return {
            "file_id": address["id"], "table_ref": ref, "design": payload["design"], "columns": payload["columns"],
            **{key: table[key] for key in ("mime", "sha256", "size_bytes")},
        }

    def _work_file_asset(self, project_id, payload):
        row = self.db.execute(
            "SELECT file_id FROM file_uploads WHERE id=? AND project_id=?", (payload["upload_id"], project_id),
        ).fetchone()
        if row is None or row["file_id"] is None:
            return {"code": "upload_incomplete"}
        return {"file_id": row["file_id"], **{key: payload[key] for key in ("label", "mime", "sha256", "size_bytes")}}

    def _receive_file(self, operation, args, caller, resolve):
        caller = app_id(caller)
        request_id = args["request_id"]
        address = fam_open.parse(args["project"]["uri"])
        if not address or (address["app"], address["kind"]) != ("atlas", "project"):
            raise StoreError("use an Atlas project reference")
        fingerprint = hashlib.sha256(canonical([operation, args]).encode()).hexdigest()
        with self._lock, self.db:
            project = self._project(address["id"], caller)
            existing = self._delivery_record(request_id)
            if existing is not None:
                if existing["fingerprint"] != fingerprint:
                    return {"status": "failed", "request_id": request_id, "code": "request_mismatch", "retryable": False}
                return json.loads(existing["receipt"])

            asset = resolve(project["id"], args["payload"])
            if "code" in asset:
                return {"status": "failed", "request_id": request_id, "code": asset["code"], "retryable": True}
            unavailable = {"status": "failed", "request_id": request_id, "code": "revision_unavailable", "retryable": True}
            try:
                file, _ = self._file(asset.pop("file_id"), caller, project["id"])
            except StoreError as exc:
                if exc.status != 404:
                    raise
                return unavailable
            row = self._refresh(file, project)
            expected_revision = "sha256:" + asset["sha256"].lower()
            table_ref = asset.get("table_ref", {})
            if (row["state"] != "available" or row["revision"] != expected_revision
                    or row["size"] != asset["size_bytes"] or table_ref.get("revision", expected_revision) != expected_revision):
                return unavailable

            ref = {"uri": f"hoard://atlas/file/{file['id']}", "revision": row["revision"]}
            if table_ref.get("locator"):
                ref["locator"] = table_ref["locator"]
            asset.setdefault("label", row["title"])
            receipt = {"status": "done", "request_id": request_id, "result": ref, "outputs": [],
                       "details": {**asset, "operation": operation, "origin": args["origin"], "flow_id": args["flow_id"]}}
            self.db.execute(
                "INSERT INTO file_deliveries VALUES (?, ?, ?, ?, ?)",
                (request_id, fingerprint, project["id"], file["id"], canonical(receipt)),
            )
            return receipt
