"""Open by URI: where an item the family memory names lives in Atlas's page.

The memory knows Atlas's items as ``hoard://atlas/file/<id>`` and ``hoard://atlas/anchor/<id>`` (its importer) and
the related panel asks with ``hoard://atlas/project/<id>``. The manifest (``x-family.open``) sends them to
``/?project=<id>``, ``/?file=<id>`` and ``/?anchor=<id>``; the page asks ``GET /api/locate?kind=&id=`` (behind the
session guard) which project holds a file or an anchor, opens that project and shows the file's card or the anchor in
the Anchors view. Read only: nothing is hashed, registered or changed.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from .store import StoreError

LOCATE_PATH = "/api/locate"
KINDS = ("project", "file", "anchor")


def answer(store, query_string: str, caller: str = "ui") -> tuple[int, dict]:
    """``(status, body)`` for ``GET /api/locate?kind=&id=``: ``{ok, project_id, file_id?, anchor_id?}``."""
    params = parse_qs(query_string or "", keep_blank_values=False)
    kind = (params.get("kind") or [""])[0]
    item_id = (params.get("id") or [""])[0].strip()
    if kind not in KINDS or not item_id or len(item_id) > 200:
        return 400, {"ok": False, "error": "kind must be project, file or anchor, with an id"}
    try:
        return 200, {"ok": True, "kind": kind, **store.locate(kind, item_id, caller)}
    except StoreError as exc:
        return (exc.status if exc.status in (403, 404) else 404), {"ok": False, "error": str(exc)}