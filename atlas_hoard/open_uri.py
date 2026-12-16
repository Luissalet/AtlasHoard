"""Resolve stable Atlas addresses into their project view without rewriting originals."""
from __future__ import annotations

from urllib.parse import parse_qs

from .store import StoreError

LOCATE_PATH = "/api/locate"
KINDS = ("project", "file", "anchor", "result", "run")


def answer(store, query_string: str, caller: str = "ui") -> tuple[int, dict]:
    """``(status, body)`` for ``GET /api/locate?kind=&id=``: ``{ok, project_id, file_id?, anchor_id?, result_id?}``."""
    params = parse_qs(query_string or "", keep_blank_values=False)
    kind = (params.get("kind") or [""])[0]
    item_id = (params.get("id") or [""])[0].strip()
    if kind not in KINDS or not item_id or len(item_id) > 200:
        return 400, {"ok": False, "error": "kind must be project, file, anchor, result or run, with an id"}
    try:
        return 200, {"ok": True, "kind": kind, **store.locate(kind, item_id, caller, include_file=params.get("include_file") == ["1"])}
    except StoreError as exc:
        return exc.status, {"ok": False, "error": str(exc)}