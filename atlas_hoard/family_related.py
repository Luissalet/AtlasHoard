"""«Related across the family» for the project on screen (the case Atlas shows) and for a file's card.

The standard-library server cannot use ``fam_related.install_fastapi``, so ``server.Handler`` calls :func:`answer`
for ``GET /api/family/related`` and ``/api/family/related/open`` behind its session guard, and serves
``RELATED_JS`` at ``/api/family/related.js`` with its other static files.

The question is built here from the stored project, never from what the page sends: the project's name is the title
and its goal the excerpt (the shared package sends the title plus a few distinctive words of it). The scope is
imposed: the project's own sphere (personal, work, freelance...), whatever ``scope`` the request carries. The family
memory files Atlas items under ``{sphere, project: <atlas project id>}``, and other apps never use an Atlas project id,
so the sphere alone is the scope that can find anything outside Atlas. A file's card asks with the file's URI: the
question is the file's title, with its file name and the project's name as the excerpt (never its content), in the
project's sphere. A project or file this caller cannot see (unknown, foreign or another app's URI) is declined on
purpose (HTTP 200, ``reason: "declined"``): the memory is not asked and the element stays silent. The answer never waits longer than the shared
package's timeout (``related`` bounds the memory call itself), so a handler thread is held at most that long.
"""
from __future__ import annotations

from urllib.parse import parse_qs, quote, unquote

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
TIMEOUT_S = 1.5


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
    """The question about a registered file: its title, then its file name and the project's name (never its content),
    in the project's own sphere."""
    sphere = str(project.get("sphere") or "").strip() or "personal"
    name = str(file.get("name") or "").strip()
    title = str(file.get("title") or "").strip() or name
    excerpt = " ".join(part for part in (name if name != title else "", str(project.get("name") or "").strip()) if part)
    return {"uri": file_uri(file["id"]), "title": title, "text": excerpt or None, "scope": {"sphere": sphere}}


def related_query(project: dict) -> dict:
    """The whole question about a project: its URI, the name as title, the goal as excerpt, its sphere as scope."""
    # the project's own sphere, as stored; never widened or replaced by another one (scopes are never mixed)
    sphere = str(project.get("sphere") or "").strip() or "personal"
    goal = str(project.get("goal") or "").strip()
    return {"uri": project_uri(project["id"]), "title": str(project.get("name") or "").strip(),
            "text": goal or None, "scope": {"sphere": sphere}}


def _first(params: dict, name: str) -> str:
    values = params.get(name) or [""]
    return values[0]


def answer(store, path: str, query_string: str, caller: str = "ui") -> tuple[int, dict]:
    """``(status, body)`` for one of :data:`ROUTES`."""
    params = parse_qs(query_string or "", keep_blank_values=False)
    if path == OPEN_PATH:
        return 200, fam_related.open_target(_first(params, "uri") or None, _first(params, "locator") or None,
                                            timeout_s=TIMEOUT_S)
    uri = _first(params, "uri")
    file_id = file_id_of(uri)
    project_id = project_id_of(uri) if uri else (_first(params, "project") or None)
    if file_id:
        try:
            summary = store.file_summary(file_id, caller)
        except StoreError:
            return 200, fam_related.declined("unknown_file")
        asked = file_query(summary["file"], summary["project"])
    elif project_id:
        try:
            asked = related_query(store.project_summary(project_id, caller))
        except StoreError:
            return 200, fam_related.declined("unknown_project")
    else:
        return 200, fam_related.declined("unknown_project")
    try:
        limit = int(_first(params, "limit") or fam_related.DEFAULT_LIMIT)
    except ValueError:
        limit = fam_related.DEFAULT_LIMIT
    body = fam_related.related(**asked, limit=limit, timeout_s=TIMEOUT_S)
    # The page's policy is img-src 'self': an icon on the hub's origin would be refused, so the element uses its
    # monogram instead.
    for row in body.get("apps") or []:
        row["icon"] = ""
    return 200, body


def script() -> bytes:
    return RELATED_JS.encode("utf-8")
