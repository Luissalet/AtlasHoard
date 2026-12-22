"""Changes an app wants to make to a file or a project, kept apart until the person keeps or discards each one.

A text file is read as its text and a table as its rows, so a change is a sentence or a cell. Keeping one writes the file
through :meth:`FileText.file_write`, which keeps the revision there was."""

from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

from .file_text import TABLES, table_document, write_table
from .hoard_link import fam_proposals
from .hoard_link.agentkit import AppError
from .hoard_link.fam_proposals import MISSING
from .store import StoreError

WHOLE = {"atlas_file_write", "atlas_table_edit", "atlas_project_update"}      # they write nothing but what the things below show
PROJECT_FIELDS = {"name": "Nombre", "goal": "Objetivo", "state": "Estado", "members": "Apps que participan"}


def refused(error):
    return AppError("not_found" if error.status == 404 else "conflict", str(error))


def file_document(store, file_id):
    found = store.file_text({"file_id": file_id}, "ui")
    return {"rows": found["table"]["rows"], "columns": found["table"]["columns"]} if found.get("table") else {"text": found["text"]}


def load_file(store, file_id):
    try:
        return file_document(store, file_id)
    except StoreError as error:
        if error.status == 404:
            return None
        raise refused(error) from error


def apply_file(store, ref, value):
    try:
        found = store.file_text({"file_id": ref.id}, "ui")
        if ref.parts == ("text",):
            store.file_write({"file_id": ref.id, "text": value}, "ui")
            return
        if ref.parts[0] != "rows" or "table" not in found:
            raise StoreError("that part of the file cannot be changed")
        suffix = Path(store.file_summary(ref.id)["file"]["name"]).suffix.lower()
        row_id, field = ref.parts[1], ref.parts[2:]

        def change(table):
            rows = table["rows"]
            at = next((i for i, row in enumerate(rows) if row["id"] == row_id), None)
            if not field and value is MISSING:
                del rows[at]
            elif not field:
                before = next((i for i, row in enumerate(rows) if row["id"] == ref.after), -1)
                rows.insert(before + 1, {"id": row_id, "cells": value["cells"]})
            elif field[0] == "cells" and len(field) == 2:
                rows[at]["cells"][field[1]] = "" if value is MISSING or value is None else str(value)
            elif field == ("@after",):
                row = rows.pop(at)
                before = next((i for i, other in enumerate(rows) if other["id"] == value), -1)
                rows.insert(before + 1, row)
            else:
                raise StoreError("that part of the row cannot be changed")
        store.file_write({"file_id": ref.id, "text": write_table(found["text"], suffix, change)}, "ui")
    except StoreError as error:
        raise refused(error) from error


def load_project(store, project_id):
    try:
        project = store.dispatch("atlas_project", {"project_id": project_id}, "ui")["project"]
    except StoreError:
        return None
    return {key: project[key] for key in PROJECT_FIELDS}


def apply_project(store, ref, value):
    try:
        store.dispatch("atlas_project_update", {"project_id": ref.id, ref.parts[0]: value}, "ui")
    except StoreError as error:
        raise refused(error) from error


def file_label(doc, path):
    parts = fam_proposals.split_path(path)
    if parts[0] == "rows" and len(parts) > 1:
        return f"{parts[1]}, {parts[3]}" if len(parts) > 3 else str(parts[1])
    return "Texto"


def steps_between(before, after):
    return [{"op": s["op"], "path": fam_proposals.join_path(s["parts"]), **({} if s["after"] is MISSING else {"after": s["after"]}),
             **({"position": s["position"]} if s.get("position") else {})} for s in fam_proposals.diff(before, after)]


def propose(store, name, arguments):
    """The changes a normal call means, for the calls that change a text, a table or a project's data."""
    try:
        if name == "atlas_file_write":
            found = store.file_text({"file_id": arguments.get("file_id")}, "ui")
            text = str(arguments.get("text", "")).replace("\r\n", "\n")
            if found.get("table"):
                suffix = Path(store.file_summary(arguments["file_id"])["file"]["name"]).suffix.lower()
                table = table_document(text, suffix) if suffix in TABLES else None
                if table and table["columns"] == found["table"]["columns"]:
                    return {"uri": found["uri"], "changes": steps_between({"rows": found["table"]["rows"]}, {"rows": table["rows"]})}
                return None
            return {"uri": found["uri"], "changes": [{"path": "text", "after": text}] if text != found["text"] else []}
        if name == "atlas_project_update":
            now = load_project(store, arguments.get("project_id"))
            changes = [{"path": key, "after": sorted({*arguments[key]}) if key == "members" else arguments[key]}
                       for key in PROJECT_FIELDS if key in arguments and now is not None and arguments[key] != now[key]]
            return {"uri": f"hoard://atlas/project/{arguments.get('project_id')}", "changes": changes}
    except StoreError as error:
        raise refused(error) from error
    return None


def touched(name, arguments, result):
    found = []
    for source in (arguments, result if isinstance(result, dict) else {}):
        for kind in ("file", "project"):
            if source.get(kind + "_id"):
                found.append(f"hoard://atlas/{kind}/{source[kind + '_id']}")
    return found


def build(store, catalogue):
    proposals = fam_proposals.Proposals(store.data_dir, app="atlas", ctx=lambda: store)
    proposals.kind("file", load=load_file, apply=apply_file, label=file_label, title=lambda s, i: s.file_summary(i)["file"]["title"], url=lambda i, _p: f"/?file={i}")
    proposals.kind("project", load=load_project, apply=apply_project, label=lambda _d, path: PROJECT_FIELDS.get(path, path),
                   title=lambda s, i: s.project_summary(i)["name"], url=lambda i, _p: f"/?project={i}")
    proposals.tools({t["name"]: SimpleNamespace(name=t["name"], description=t["description"], undo=None) for t in catalogue},
                    call=lambda s, name, args: s.dispatch(name, args, "ui"), things=touched, propose=propose,
                    rehearse=WHOLE)                                # nothing is rehearsed without a database: it says their record is complete
    return proposals


def common_tools():
    return build(SimpleNamespace(data_dir="."), []).catalog()


# ---- the routes of the contract over the standard library server -------------------------------------------------------
def get(proposals, path, query):
    params = {k: v[0] for k, v in parse_qs(query).items()}
    rest = path.removeprefix(fam_proposals.PATH).strip("/")
    if not rest:
        limit = params.get("limit") or "50"
        return proposals.list(uri=params.get("uri", ""), status=params.get("status", ""), limit=int(limit) if limit.isdigit() else 50,
                              check=bool(params.get("uri")))
    return proposals.get(rest)


def post(proposals, path, body):
    rest = path.removeprefix(fam_proposals.PATH).strip("/")
    if not rest:
        return proposals.open(str(body.get("uri") or ""), str(body.get("request") or ""), title=str(body.get("title") or ""),
                              agent=str(body.get("agent") or ""), session=str(body.get("session") or ""), changes=body.get("changes"))
    pid, _, verb = rest.partition("/")
    if verb == "changes":
        return proposals.add(pid, body.get("changes") or [])
    if verb == "ready":
        return proposals.ready(pid, body.get("summary") or "")
    if verb == "decide":
        return proposals.decide(pid, keep=body.get("keep"), discard=body.get("discard"))
    if verb == "undo":
        return proposals.undo(pid, body.get("changes"))
    if verb == "withdraw":
        return proposals.withdraw(pid)
    raise AppError("not_found", "There is no such route.")
