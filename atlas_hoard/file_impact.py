"""What was made from a registered file, in Atlas and in the apps it was handed to, and what a change left behind.

States: ``current`` (made from the file as it is), ``unaffected`` (the file changed, this result would come out the
same), ``outdated`` (it would come out different, or it was made from earlier bytes), ``unchecked`` (the file changed
and the receiving app has not seen the new revision yet) and ``missing``.
"""

import json

from .hoard_link import fam_open, family
from .store import app_id

TO_REVIEW = ("outdated", "unchecked", "missing")


def needs_review(item):
    """A replaced figure is settled unless a document it was sent to still carries it."""
    return item["state"] in TO_REVIEW and (not item.get("replaced_by") or bool(item.get("sent_before")))


class FileImpact:
    def _delivered_files(self, project_id):
        """Files of this project that another app produced, by the family address they came from."""
        found = {}
        for row in self.db.execute(
                """SELECT d.receipt, f.id, f.title FROM file_deliveries AS d JOIN files AS f ON f.id=d.file_id
                   WHERE d.project_id=? ORDER BY d.rowid DESC""", (project_id,)):
            receipt = json.loads(row["receipt"])
            address = fam_open.parse(((receipt.get("details") or {}).get("origin") or {}).get("uri"))
            if address:
                entry = {"id": row["id"], "title": row["title"], "uri": f"hoard://atlas/file/{row['id']}",
                         "view_url": self._revision_view_url(row["id"], receipt["result"]["revision"])}
                files = found.setdefault(address["uri"], [])
                if all(entry["id"] != other["id"] for other in files):
                    files.append(entry)
        return found

    def _own_impact(self, file, current, caller):
        """Reusable results and working copies that Atlas registered itself."""
        def state(revision):
            return "missing" if current is None else "current" if revision == current else "outdated"

        items = []
        for entry in self.file_lineage({"file_id": file["id"]}, caller)["outputs"]:
            output = entry["output"]
            items.append({"kind": "result", "app": "atlas", "title": output["title"], "uri": output["uri"],
                          "detail": entry["operation"], "source_revision": entry["source_revision"],
                          "view_url": entry["output_view_url"],
                          "state": state(entry["source_revision"]) if output["exists"] else "missing"})
        for row in self.db.execute(
                """SELECT f.id, f.title, c.source_revision FROM revision_working_copies AS c
                   JOIN files AS f ON f.id=c.file_id WHERE c.source_id=? ORDER BY c.rowid DESC""", (file["id"],)):
            items.append({"kind": "copy", "app": "atlas", "title": row["title"], "uri": f"hoard://atlas/file/{row['id']}",
                          "source_revision": row["source_revision"], "view_url": f"/?file={row['id']}",
                          "state": state(row["source_revision"])})
        return items

    def _handed_over(self, file, current):
        """The datasets and notebooks this file was sent to, each at the latest revision that was delivered."""
        items = {}
        rows = self.db.execute(
            "SELECT operation, revision, title, receipt FROM outgoing_deliveries WHERE file_id=? AND state='done' ORDER BY rowid DESC",
            (file["id"],))
        for row in rows:
            result = json.loads(row["receipt"])["result"]
            address = fam_open.parse(result["uri"])
            table = row["operation"] == "dataset_from_revision"
            known = items.setdefault(address["uri"], {
                "kind": "dataset" if table else "notebook", "app": address["app"], "title": row["title"] or file["title"],
                "uri": address["uri"], "source_revision": row["revision"], "state": "outdated",
            })
            if row["revision"] == current:
                known.update(source_revision=current, state="current")
        for row in self.db.execute("SELECT uri, title, revision FROM file_datasets WHERE file_id=?", (file["id"],)):
            items.setdefault(row["uri"], {
                "kind": "dataset", "app": "nightingale", "title": row["title"], "uri": row["uri"],
                "source_revision": row["revision"], "state": "current" if row["revision"] == current else "unchecked"})
        if current is None:
            for item in items.values():
                item["state"] = "missing"
        return items

    @staticmethod
    def _ask_tables(sources):
        if not sources:
            return "unused", []
        response = family.call("nightingale", "data_derivatives", {"sources": sources}, timeout=20)
        result = response.get("result")
        if not response.get("ok") or not isinstance(result, dict) or not isinstance(result.get("datasets"), list):
            return "unavailable", []
        return "ready", result["datasets"]

    def _made_from_tables(self, datasets, project_id, delivered, known):
        """Figures, stories and models made from this file's tables. A copy sent to another project stays out."""
        items = []
        for dataset in datasets:
            source = known.get(fam_open.parse(dataset["ref"]["uri"])["uri"])
            if source is not None:
                source.update(title=dataset["name"], detail=f"v{dataset['version']}")
            settled = source is None or source["state"] == "current"
            for entry in dataset["items"]:
                table = entry.get("table") or {}
                state = entry["state"]
                if not settled and state in ("current", "unaffected"):
                    state = "unchecked"
                item = {"kind": entry["kind"], "app": "nightingale", "title": entry["title"], "uri": entry["ref"]["uri"],
                        "source_revision": table.get("revision"), "state": state, "dataset": dataset["ref"]["uri"],
                        "added": entry.get("added"), "removed": entry.get("removed"), "replaced_by": entry.get("replaced_by"),
                        "files": delivered.get(entry["ref"]["uri"], []), "sent": []}
                for sent in entry.get("sent", []):
                    target = fam_open.parse(sent.get("project"))
                    if target is None or target["id"] == project_id:
                        item["sent"].append({"app": sent.get("app"), "uri": sent["ref"]["uri"]})
                items.append(item)
        by_uri = {item["uri"]: item for item in items}
        for item in items:
            newer = by_uri.get(item["replaced_by"]) if item["replaced_by"] else None
            if newer is not None and not newer["sent"]:
                item["sent_before"] = bool(item["sent"])
        return items

    def file_impact(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            row, project = self._file(args.get("file_id"), caller)
            file = self._file_view(self._refresh(row, project), project)
            current = file["revision"] if file["exists"] else None
            items = self._own_impact(file, current, caller)
            handed = self._handed_over(file, current)
            delivered = self._delivered_files(project["id"])
            history = {entry["revision"]: entry["seq"] for entry in self.db.execute(
                "SELECT seq, revision FROM file_revisions WHERE file_id=? ORDER BY seq", (file["id"],))}
        tables = [item["uri"] for item in handed.values() if item["kind"] == "dataset"]
        answer, datasets = self._ask_tables(tables)
        made = self._made_from_tables(datasets, project["id"], delivered, handed)
        items = [*items, *handed.values(), *made]
        for item in items:
            item["source_seq"] = history.get(item["source_revision"])
            item["review"] = needs_review(item)
        items.sort(key=lambda item: not item["review"])
        return {"ok": True, "file": self._attention_file(file), "project_id": project["id"],
                "current": {"revision": current, "seq": history.get(current)}, "items": items,
                "to_review": sum(item["review"] for item in items), "tables": answer}

    def _derivatives_to_review(self, project, files):
        """The same question for a whole project, from the revisions already registered (no hashing)."""
        handed, owners = {}, {}
        for file in files:
            for uri, item in self._handed_over(file, file["revision"] if file["exists"] else None).items():
                handed[uri], owners[uri] = item, file
        return handed, owners, self._delivered_files(project["id"])

    def project_attention(self, args, caller):
        report = super().project_attention(args, caller)
        with self._lock:
            project = self._project(args.get("project_id"), app_id(caller))
            rows = self.db.execute("SELECT * FROM files WHERE project_id=? ORDER BY title COLLATE NOCASE, id", (project["id"],))
            handed, owners, delivered = self._derivatives_to_review(project, [self._file_view(row, project) for row in rows])
        answer, datasets = self._ask_tables([item["uri"] for item in handed.values() if item["kind"] == "dataset"])
        made = self._made_from_tables(datasets, project["id"], delivered, handed)
        review = []
        for item in [*handed.values(), *made]:
            if needs_review(item):
                review.append({**item, "file": self._attention_file(owners[fam_open.parse(item.get("dataset") or item["uri"])["uri"]])})
        return {**report, "derivatives_to_review": review, "tables": answer}

    def file_dataset_send_revision(self, args, caller):
        """Without columns or a row key, repeat the schema of the last revision this file sent."""
        if not args.get("columns") or not args.get("row_key"):
            with self._lock:
                file, _ = self._file(args.get("file_id"), app_id(caller))
                last = self.db.execute(
                    """SELECT envelope, title FROM outgoing_deliveries
                       WHERE file_id=? AND operation='dataset_from_revision' AND envelope IS NOT NULL
                       ORDER BY state='done' DESC, rowid DESC LIMIT 1""", (file["id"],)).fetchone()
            if last is None:
                return {"status": "schema_required"}
            payload = json.loads(last["envelope"])["payload"]
            args = {"title": last["title"], **args, "columns": args.get("columns") or payload["columns"],
                    "row_key": args.get("row_key") or payload["row_key"]}
        return super().file_dataset_send_revision(args, caller)
