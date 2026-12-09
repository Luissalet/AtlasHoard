"""«Enlaces de la familia» for the standard-library server: every ``hoard://<app>/<type>/<id>`` written in a project's
goal, a file's card or an anchor's comments becomes a link «app · título» that opens the exact place in the app that
owns it.

``fam_open.install_fastapi`` needs FastAPI, so ``server.Handler`` calls :func:`answer_get` and :func:`answer_post`
behind its session guard (and same-origin check) and serves :func:`script` at ``/api/family/uri-links.js`` with its
other public files. The answers are those of the shared package's routes: ``GET /api/family/open?uri=&locator=``
resolves (``fam_open.open_target(full=True)``, opens nothing), ``GET /api/family/open/describe?uri=`` names it
(``fam_open.describe``), ``POST /api/family/open {uri, locator?, start?, mode?}`` asks the hub to open it
(``fam_open.open_in_app``, with the hub's status code; only a JSON ``true`` in ``start`` starts an app). A malformed URI
is ``400 {ok: false, reason: "bad_uri"}`` before anyone is asked. Each call is bounded by the shared package's
timeouts, so a handler thread is held at most that long (``start`` waits for the app to come up, as in every app).
"""
from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

from .hoard_link import fam_open
from .hoard_link.uri_links_element import URI_LINKS_JS

OPEN_PATH = fam_open.OPEN_PATH
DESCRIBE_PATH = fam_open.OPEN_PATH + fam_open.DESCRIBE_SUFFIX
SCRIPT_PATH = fam_open.SCRIPT_PATH
PUBLIC_PATHS = tuple(fam_open.OPEN_PUBLIC_PATHS)
GET_ROUTES = (OPEN_PATH, DESCRIBE_PATH)
TIMEOUT_S = fam_open.DEFAULT_TIMEOUT_S
BAD_URI = {"ok": False, "reason": "bad_uri"}


def _first(params: dict, name: str) -> str:
    values = params.get(name) or [""]
    return values[0]


def answer_get(path: str, query_string: str) -> tuple[int, dict]:
    """``(status, body)`` for ``GET`` on one of :data:`GET_ROUTES`."""
    params = parse_qs(query_string or "", keep_blank_values=False)
    uri = _first(params, "uri")
    if fam_open.parse(uri) is None:
        return 400, dict(BAD_URI)
    if path == DESCRIBE_PATH:
        return 200, fam_open.describe(uri)
    body = fam_open.open_target(uri, _first(params, "locator") or None, timeout_s=TIMEOUT_S, full=True)
    return (400 if body.get("reason") == "bad_uri" else 200), body


def answer_post(payload: Any) -> tuple[int, dict]:
    """``(status, body)`` for ``POST /api/family/open``: the hub's own status code (409 ``not_running`` without
    ``start``)."""
    if not isinstance(payload, dict):
        return 400, {"ok": False, "reason": "bad_request"}
    start = payload.get("start") is True
    body = fam_open.open_in_app(payload.get("uri"), payload.get("locator"), start=start,
                                mode="browser" if payload.get("mode") == "browser" else "window",
                                timeout_s=fam_open.START_TIMEOUT_S if start else max(TIMEOUT_S, 3.0))
    try:
        status = int(body.get("status") or 200)
    except (TypeError, ValueError):
        status = 200
    return status, body


def script() -> bytes:
    return URI_LINKS_JS.encode("utf-8")