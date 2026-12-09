"""«Related across the family» for the project on screen (the case Atlas shows).

The standard-library server cannot use ``fam_related.install_fastapi``, so ``server.Handler`` calls :func:`answer`
for ``GET /api/family/related`` and ``/api/family/related/open`` behind its session guard, and serves
``RELATED_JS`` at ``/api/family/related.js`` with its other static files.

The question is built here from the stored project, never from what the page sends: the project's name is the title
and its goal the excerpt (the shared package sends the title plus a few distinctive words of it). The scope is
imposed: the project's own sphere (personal, work, freelance...), whatever ``scope`` the request carries. The family
memory files Atlas items under ``{sphere, project: <atlas project id>}``, and other apps never use an Atlas project id,
so the sphere alone is the scope that can find anything outside Atlas. The answer never waits longer than the shared
package's timeout (``related`` bounds the memory call itself), so a handler thread is held at most that long.
"""
from __future__ import annotations

from urllib.parse import parse_qs, quote, unquote

from .hoard_link import fam_related
from .hoard_link.related_element import RELATED_JS
from .store import StoreError

PROJECT_PREFIX = "hoard://atlas/project/"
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
    project_id = project_id_of(_first(params, "uri")) if _first(params, "uri") else (_first(params, "project") or None)
    empty = {"ok": False, "items": [], "apps": [], "terms": [], "took_ms": 0, "reason": "unknown_project"}
    if not project_id:
        return 404, empty
    try:
        project = store.project_summary(project_id, caller)
    except StoreError as exc:
        return (exc.status if exc.status in (403, 404) else 404), empty
    try:
        limit = int(_first(params, "limit") or fam_related.DEFAULT_LIMIT)
    except ValueError:
        limit = fam_related.DEFAULT_LIMIT
    body = fam_related.related(**related_query(project), limit=limit, timeout_s=TIMEOUT_S)
    # The page's policy is img-src 'self': an icon on the hub's origin would be refused, so the element uses its
    # monogram instead.
    for row in body.get("apps") or []:
        row["icon"] = ""
    return 200, body


def script() -> bytes:
    return RELATED_JS.encode("utf-8")
