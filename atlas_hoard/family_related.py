"""Resolve project and file names for the family panel without sharing their contents."""
from __future__ import annotations

from urllib.parse import parse_qs, quote, unquote

from .family_links import local_target
from .hoard_link import fam_related
from .hoard_link.related_element import RELATED_JS
from .store import StoreError

PROJECT_PREFIX = "hoard://atlas/project/"
FILE_PREFIX = "hoard://atlas/file/"
RELATED_PATH = fam_related.RELATED_PATH
OPEN_PATH = fam_related.RELATED_PATH + fam_related.OPEN_SUFFIX
SCRIPT_PATH = fam_related.SCRIPT_PATH
PUBLIC_PATHS = tuple(fam_related.RELATED_PUBLIC_PATHS)
ROUTES = (RELATED_PATH, OPEN_PATH)
TIMEOUT_S = 3.5
OPEN_TIMEOUT_S = 1.5


def project_uri(project_id) -> str:
    return PROJECT_PREFIX + quote(str(project_id), safe="")


def project_id_of(uri) -> str | None:
    if not isinstance(uri, str) or not uri.startswith(PROJECT_PREFIX):
        return None
    tail = uri[len(PROJECT_PREFIX):]
    return unquote(tail) if tail and "/" not in tail else None


def file_uri(file_id) -> str:
    return FILE_PREFIX + quote(str(file_id), safe="")


def file_id_of(uri) -> str | None:
    if not isinstance(uri, str) or not uri.startswith(FILE_PREFIX):
        return None
    tail = uri[len(FILE_PREFIX):]
    return unquote(tail) if tail and "/" not in tail else None


def file_query(file: dict, project: dict) -> dict:
    title = str(file.get("title") or "").strip() or str(file.get("name") or "").strip()
    return _question(file_uri(file["id"]), title, project)


def related_query(project: dict) -> dict:
    return _question(project_uri(project["id"]), str(project.get("name") or "").strip(), project)


def _question(uri: str, title: str, project: dict) -> dict:
    sphere = str(project.get("sphere") or "").strip() or "personal"
    return {"uri": uri, "title": title, "scope": {"sphere": sphere}}


def _first(params: dict, name: str) -> str:
    values = params.get(name) or [""]
    return values[0]


def answer(store, path: str, query_string: str, caller: str = "ui") -> tuple[int, dict]:
    """``(status, body)`` for one of :data:`ROUTES`."""
    params = parse_qs(query_string or "", keep_blank_values=False)
    if path == OPEN_PATH:
        target = fam_related.open_target(_first(params, "uri") or None, _first(params, "locator") or None,
                                         timeout_s=OPEN_TIMEOUT_S)
        return 200, local_target(target)
    uri = _first(params, "uri")
    file_id = file_id_of(uri)
    project_id = project_id_of(uri) if uri else (_first(params, "project") or None)
    if file_id:
        try:
            summary = store.file_summary(file_id, caller)
        except StoreError:
            return 200, fam_related.declined("unknown_file")
        project = summary["project"]
        asked = file_query(summary["file"], project)
    elif project_id:
        try:
            project = store.project_summary(project_id, caller)
        except StoreError:
            return 200, fam_related.declined("unknown_project")
        asked = related_query(project)
    else:
        return 200, fam_related.declined("unknown_project")
    if project["state"] == "archived":
        return 200, fam_related.declined("private")
    try:
        limit = int(_first(params, "limit") or fam_related.DEFAULT_LIMIT)
    except ValueError:
        limit = fam_related.DEFAULT_LIMIT
    body = fam_related.related(**asked, limit=limit, timeout_s=TIMEOUT_S, exclude_app="atlas")
    # The page's policy is img-src 'self': an icon on the hub's origin would be refused, so the element uses its
    # monogram instead.
    for row in body.get("apps") or []:
        row["icon"] = ""
        if row.get("url") and not local_target(row).get("url"):
            row["url"] = ""
    return 200, body


def script() -> bytes:
    return RELATED_JS.encode("utf-8")
