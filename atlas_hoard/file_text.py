"""Text and tables of registered files: read them as a document and write a change back, keeping the bytes there were.

Atlas never rewrites an original on its own. A write comes from a person (the page, or a proposed change they keep) or from an
app that asks for it by name, and the revision it replaces is kept first, so any write can be taken back."""

import codecs
import csv
import io
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .store import StoreError, app_id

MAX_TEXT_BYTES = 4 * 1024 * 1024
MAX_TABLE_ROWS = 20_000
TABLES = {".csv", ".tsv"}


def decode(raw):
    """``(text, encoding, newline)`` of a text file, or None when it is not one."""
    encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else "utf-8"
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        return None
    if "\x00" in text:
        return None
    return text.replace("\r\n", "\n"), encoding, "\r\n" if "\r\n" in text else "\n"


def delimiter_of(text, suffix):
    if suffix == ".tsv":
        return "\t"
    head = text[:4096].split("\n", 1)[0]
    return max(",;\t", key=head.count) if any(mark in head for mark in ",;\t") else ","


def table_rows(text, delimiter):
    """``[(first line, last line, cells)]`` of a delimited text, so a row nobody touches keeps its exact characters."""
    reader, rows, at = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), [], 0
    for cells in reader:
        rows.append((at, reader.line_num, cells))
        at = reader.line_num
    return rows


def table_document(text, suffix):
    """The table as ``{"columns", "rows": [{"id", "cells"}]}``. A row is named by its first cell when those tell the rows
    apart, and by its place otherwise."""
    rows = [(a, b, c) for a, b, c in table_rows(text, delimiter_of(text, suffix)) if any(cell.strip() for cell in c)]
    if len(rows) < 2 or len(rows) > MAX_TABLE_ROWS:
        return None
    columns = [name.strip() or f"columna {i + 1}" for i, name in enumerate(rows[0][2])]
    if len(set(columns)) != len(columns):
        return None
    names = [cells[0].strip() if cells else "" for _a, _b, cells in rows[1:]]
    named = all(names) and len(set(names)) == len(names)
    return {"columns": columns, "rows": [{"id": names[i] if named else f"fila {i + 1}", "cells": dict(zip(columns, [*cells, *[""] * len(columns)]))}
                                         for i, (_a, _b, cells) in enumerate(rows[1:])]}


def write_table(text, suffix, change):
    """``text`` with one step done: ``change(document)`` edits the parsed table in place. Only the rows it touches are written anew;
    the empty lines between them stay."""
    delimiter = delimiter_of(text, suffix)
    before, after = table_document(text, suffix), table_document(text, suffix)
    if before is None:
        raise StoreError("this table cannot be edited by cells", 409)
    change(after)
    lines = list(io.StringIO(text, newline=""))      # cut where the reader cuts: ``splitlines`` also does at a page break or a U+2028 inside a cell
    raw = [(a, b, c) for a, b, c in table_rows(text, delimiter) if any(cell.strip() for cell in c)]
    gaps = ["".join(lines[row[1]:after_it[0] if after_it else len(lines)]) for row, after_it in zip(raw, [*raw[1:], None])]
    kept = {row["id"]: (row["cells"], "".join(lines[raw[i + 1][0]:raw[i + 1][1]])) for i, row in enumerate(before["rows"])}
    stays, last, gap = {row["id"] for row in after["rows"]}, None, {None: gaps[0]}
    for row, own in zip(before["rows"], gaps[1:]):   # the one after a row that goes away stays behind the row before it
        last = row["id"] if row["id"] in stays else last
        gap[last] = gap.get(last, "") + own

    def written(cells):
        out = io.StringIO()
        csv.writer(out, delimiter=delimiter, lineterminator="\n").writerow([cells.get(name, "") for name in after["columns"]])
        return out.getvalue()

    body = ["".join(lines[:raw[0][1]]), gap[None]]
    for row in after["rows"]:
        old = kept.get(row["id"])
        body += [old[1] if old and old[0] == row["cells"] else written(row["cells"]), gap.get(row["id"], "")]
    body = [part if not part or part.endswith("\n") else part + "\n" for part in body]
    out = "".join(body)
    return out if text.endswith("\n") else out[:-1]


class FileText:
    def _text_file(self, file_id, caller):
        row, project = self._file(file_id, caller)
        view = self._file_view(row, project)
        if not view["exists"]:
            raise StoreError("the file is missing", 409)
        path = Path(view["path"])
        if path.stat().st_size > MAX_TEXT_BYTES:
            raise StoreError("the file is too long to edit here", 413)
        found = decode(path.read_bytes())
        if found is None:
            raise StoreError("the file is not text", 415)
        return row, project, view, path, found

    def file_text(self, args, caller):
        """The whole text of a registered text file and, for a table, its rows with their names."""
        with self._lock:
            row, _project, view, path, (text, _encoding, _newline) = self._text_file(args.get("file_id"), app_id(caller))
            table = table_document(text, path.suffix.lower()) if path.suffix.lower() in TABLES else None
            return {"ok": True, "file_id": row["id"], "uri": view["uri"], "title": row["title"], "text": text,
                    "read_only": bool(row["external_path"]), **({"table": table} if table else {})}

    def file_write(self, args, caller):
        """Replace the text of a registered file, keeping the revision it had."""
        caller, text = app_id(caller), args.get("text")
        if not isinstance(text, str):
            raise StoreError("text must be a string")
        with self._lock:
            row, project, view, path, (now, encoding, newline) = self._text_file(args.get("file_id"), caller)
            if row["external_path"]:
                raise StoreError("a linked external source is read-only", 409)
            with self.db:
                row = self._refresh(row, project)
            expected = args.get("revision")
            if expected and expected != row["revision"]:
                raise StoreError("the file changed since you read it", 409)
            before = row["revision"]
            if text.replace("\r\n", "\n") != now:
                if not self.file_revision_keep({"file_id": row["id"], "revision": before}, caller).get("kept"):
                    raise StoreError("the current revision could not be kept", 409)
                raw = text.replace("\r\n", "\n").replace("\n", newline).encode(encoding)
                with NamedTemporaryFile(dir=path.parent, prefix=".atlas-write-", delete=False) as stage:
                    stage.write(raw)
                    stage.flush()
                    os.fsync(stage.fileno())
                try:
                    os.replace(stage.name, path)
                finally:
                    Path(stage.name).unlink(missing_ok=True)
                with self.db:
                    row = self._refresh(row, project)
            return {"ok": True, "changed": row["revision"] != before, "previous_revision": before, "file": self._file_view(row, project)}

    def table_edit(self, args, caller):
        """Cells, new rows and rows taken out of a table, in one write."""
        caller = app_id(caller)
        cells, rows, gone = args.get("set") or [], args.get("add") or [], args.get("remove") or []
        if not (cells or rows or gone):
            raise StoreError("nothing to change: pass set, add or remove")

        def change(document):
            columns = document["columns"]

            def known(name):
                if name not in columns:
                    raise StoreError(f"there is no column «{name}»; the columns are {', '.join(columns)}")
                return name

            def row_of(name):
                found = next((row for row in document["rows"] if row["id"] == name), None)
                if found is None:
                    raise StoreError(f"there is no row «{name}»", 404)
                return found

            for cell in cells:
                row_of(cell["row"])["cells"][known(cell["column"])] = str(cell["value"])
            for name in gone:
                document["rows"].remove(row_of(name))
            for i, row in enumerate(rows):
                document["rows"].append({"id": f"\0{i}", "cells": {name: str(row["cells"].get(name, "")) for name in columns if [known(key) for key in row["cells"]] or True}})

        with self._lock:
            _row, _project, _view, path, (text, _encoding, _newline) = self._text_file(args.get("file_id"), caller)
            if path.suffix.lower() not in TABLES:
                raise StoreError("only CSV and TSV files are edited by cells", 415)
            written = write_table(text, path.suffix.lower(), change)
            return self.file_write({"file_id": args["file_id"], "text": written, **({"revision": args["revision"]} if args.get("revision") else {})}, caller)
