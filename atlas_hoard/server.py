"""Loopback-only stdlib HTTP server. No cloud, network disks, telemetry or CORS."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
import json
import logging
from pathlib import Path
import secrets
from socket import SHUT_WR
from time import monotonic
from urllib.parse import urlsplit

from . import __version__
from .contracts import catalogue
from .store import StoreError
from . import family_links, family_related, materials, open_uri, proposals as proposed
from .hoard_link import family
from .hoard_link.copilot import COPILOT_PUBLIC_PATHS
from .hoard_link.copilot_stdlib import CopilotRelay
from .hoard_link.agentkit import AppError
from .hoard_link import fam_faults, fam_gestures, fam_proposals, fam_undo

UI = Path(__file__).parent / "ui"
MAX_BODY = 256 * 1024
MAX_CALL = 8 * 1024 * 1024       # a whole text file may come in a call


def make_server(store, token, port=0):
    session = secrets.token_urlsafe(32)
    relay = CopilotRelay("atlas", store.data_dir, app_name="Atlas's Hoard")
    provider = materials.Materials(store)
    gestures = fam_gestures.describe(fam_gestures.find_manifest(Path(__file__).parent), "atlas", "Atlas", things=True)
    proposals = proposed.build(store, catalogue(common=False))
    faults = fam_faults.site_of("atlas", Path(__file__).parent)
    writes = {tool["name"] for tool in catalogue(common=False) if not tool["annotations"]["readOnlyHint"]}

    def who_calls(body, headers):
        return {"agent": str(body.get("agent") or headers.get("X-Agent-Id") or "")[:80], "session": str(body.get("session") or headers.get("X-Agent-Session") or "")[:120]}

    def recorded(body, tool, arguments, headers, run):
        """Run an agent's call and write down what it changed, so that the person can take it back from the Hub."""
        who = who_calls(body, headers)
        return proposals.changes.around(tool, arguments, run, agent=who["agent"] or str(body.get("caller") or "")[:80], session=who["session"],
                                        reason=str(body.get("reason") or "")[:300], read_only=tool not in writes)

    def as_proposal(body, tool, arguments, headers):
        """The answer of a call made «as a proposal» (or of a ``proposal_*`` tool); None when it runs as always."""
        who = who_calls(body, headers)
        if proposals.has_tool(tool):
            return proposals.call_tool(tool, arguments, **who)
        apart = proposals.plan(tool, arguments, write=tool in writes, mode=str(body.get("mode") or headers.get("X-Hoard-Mode") or ""),
                               proposal=str(body.get("proposal") or headers.get("X-Hoard-Proposal") or ""), reason=str(body.get("reason") or "")[:200], **who)
        return apart() if apart is not None else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, status=200, content_type="application/json; charset=utf-8", cookie=False):
            raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if cookie:
                self.send_header("Set-Cookie", f"atlas_session={session}; HttpOnly; SameSite=Strict; Path=/")
            self.end_headers()
            self.wfile.write(raw)

        def same_origin(self):
            host = self.headers.get("Host", "")
            if host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
                return False
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return False
            origin = self.headers.get("Origin")
            return not origin or origin in ("http://" + host,)

        def authorized(self):
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer ") and secrets.compare_digest(auth[7:], token):
                return "agent"
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get("Cookie", ""))
            except Exception:
                logging.getLogger("atlas").exception("Local storage operation failed")
                return None
            value = cookies.get("atlas_session")
            if value and secrets.compare_digest(value.value, session):
                return "ui"
            return None

        def refuse_post(self, status):
            self.close_connection = True
            self.reply({"ok": False, "error": "request refused"}, status)
            try:
                remaining = min(int(self.headers.get("Content-Length", "0")), MAX_BODY)
            except ValueError:
                remaining = 0
            try:
                # Deliver the rejection before discarding the upload. Closing with
                # unread request bytes can reset the connection and lose the reply.
                self.connection.shutdown(SHUT_WR)
                deadline = monotonic() + 0.5
                while remaining > 0 and (time_left := deadline - monotonic()) > 0:
                    self.connection.settimeout(time_left)
                    chunk = self.rfile.read1(remaining)
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass  # The client disconnected or stopped sending the rejected body.

        def do_GET(self):
            if not self.same_origin():
                return self.reply({"ok": False, "error": "origin refused"}, 403)
            path = urlsplit(self.path).path
            shared = fam_gestures.serve_file(path)
            if shared:
                return self.reply(shared[0], content_type=shared[1])
            if path == fam_gestures.INFO_PATH:
                return self.reply(gestures)
            if path == "/api/health":
                return self.reply({"ok": True, **family.health_block(), "service": "atlas-hoard", "version": __version__,
                                   **({"busy": True} if getattr(store, "working", bool)() else {})})
            if path == fam_proposals.SCRIPT_PATH:
                from .hoard_link.proposals_element import PROPOSALS_JS
                return self.reply(PROPOSALS_JS.encode(), content_type="text/javascript; charset=utf-8")
            if path.startswith("/api/copilot/"):
                if path not in COPILOT_PUBLIC_PATHS and not self.authorized():
                    return self.reply({"ok": False, "error": "authentication required"}, 401)
                if relay.handle(self):
                    return None
            if path == "/":
                return self.reply(fam_gestures.inject_script(relay.inject_html((UI / "index.html").read_bytes())), content_type="text/html; charset=utf-8", cookie=True)
            static = {"/icon.png": (UI / "icon.png", "image/png"),
                      **{f"/{name}.js": (UI / f"{name}.js", "text/javascript; charset=utf-8") for name in
                         ("app", "look", "documents", "jobs", "derived-results", "external-references", "anchors", "copilot-context")},
                      "/style.css": (UI / "style.css", "text/css; charset=utf-8"),
                      "/hoard-theme.css": (Path(__file__).parent / "hoard_link/ui/hoard-theme.css", "text/css; charset=utf-8")}
            if path in static:
                file, mime = static[path]
                return self.reply(file.read_bytes(), content_type=mime)
            if path in family_related.PUBLIC_PATHS:
                return self.reply(family_related.script(), content_type="text/javascript; charset=utf-8")
            if path == family_links.STYLE_PATH:
                return self.reply(family_links.style(), content_type="text/css; charset=utf-8")
            if path in family_links.PUBLIC_PATHS:
                return self.reply(family_links.script(), content_type="text/javascript; charset=utf-8")
            identity = self.authorized()
            if not identity:
                return self.reply({"ok": False, "error": "authentication required"}, 401)
            if path.startswith(fam_gestures.HUB_PATH + "/"):
                return self.ask_hub("GET")
            if told := fam_faults.serve(faults, "GET", path, urlsplit(self.path).query):
                return self.reply(told[1], told[0])
            if path in materials.PATHS:
                status, body, file = materials.answer(provider, path, urlsplit(self.path).query)
                return materials.send(self, *file) if file else self.reply(body, status)
            undo = fam_undo.serve(proposals.changes, "GET", path, urlsplit(self.path).query)
            if undo is not None:
                return self.reply(*undo)
            if path == fam_proposals.PATH or path.startswith(fam_proposals.PATH + "/"):
                return self.proposal_answer(lambda: proposed.get(proposals, path, urlsplit(self.path).query))
            if path in family_related.ROUTES:
                # «Related across the family»: bounded by the shared package's timeout, so this thread is free soon.
                status, body = family_related.answer(store, path, urlsplit(self.path).query)
                return self.reply(body, status)
            if path in family_links.GET_ROUTES:
                # «Enlaces de la familia»: resolve or name a family URI (bounded by the shared package's timeouts).
                status, body = family_links.answer_get(path, urlsplit(self.path).query)
                return self.reply(body, status)
            if path == open_uri.LOCATE_PATH:
                # Open by URI: which project holds a file or an anchor (read only).
                status, body = open_uri.answer(store, urlsplit(self.path).query)
                return self.reply(body, status)
            if path == "/api/agent/tools":
                return self.reply({"tools": catalogue(), "instructions": "Atlas is shared live filesystem storage. Open/save native files at returned paths. Project membership restricts API access; it is not an OS sandbox."})
            if path == "/api/status":
                return self.reply({"ok": True, "root": str(store.root), "version": __version__, **store.dispatch("atlas_projects", caller="ui")})
            return self.reply({"ok": False, "error": "not found"}, 404)

        def ask_hub(self, method):
            """The few routes of the Hub that the gestures use, asked with this app's own token."""
            asked = self.path[len(fam_gestures.HUB_PATH):]
            path = urlsplit(asked).path
            allowed = fam_gestures.POST_ALLOWED if method == "POST" else fam_gestures.GET_ALLOWED
            if not allowed.fullmatch(path) or ".." in path:
                return self.refuse_post(404) if method == "POST" else self.reply({"ok": False, "error": "not found"}, 404)
            headers = {name: self.headers[name] for name in ("Range", "If-None-Match", "Accept-Language") if self.headers.get(name)}
            body = None
            if method == "POST":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                if not 0 <= length <= fam_gestures.MAX_BODY:
                    return self.refuse_post(413)
                body = self.rfile.read(length)
                headers["Content-Type"] = self.headers.get("Content-Type") or "application/json"
            slow = path.endswith("/open") or path == "/api/search"
            status, got, answer = fam_gestures.ask_hub(method, asked, body=body, headers=headers, timeout=90.0 if slow else 30.0)
            if answer is None:
                return self.reply({"ok": False, "reason": "hub_unavailable"}, 503)
            with answer:
                got = {name.lower(): value for name, value in got.items()}
                self.send_response(status)
                for name in ("content-type", "content-length", "content-range", "accept-ranges", "content-disposition", "etag", "last-modified"):
                    if got.get(name):
                        self.send_header(name, got[name])
                self.send_header("Cache-Control", got.get("cache-control", "no-store"))
                self.send_header("X-Content-Type-Options", "nosniff")
                if not got.get("content-length"):
                    self.close_connection = True
                    self.send_header("Connection", "close")
                self.end_headers()
                try:
                    while piece := answer.read(256 * 1024):
                        self.wfile.write(piece)
                except OSError:
                    self.close_connection = True
            return None

        def proposal_answer(self, work):
            try:
                return self.reply(work())
            except AppError as error:
                return self.reply({"ok": False, **error.to_dict()}, error.status)

        def do_POST(self):
            identity = self.authorized()
            if not self.same_origin() or not identity:
                return self.refuse_post(403 if identity else 401)
            if urlsplit(self.path).path == "/api/copilot/proxy":
                relay.handle(self)
                self.close_connection = True
                return None
            if urlsplit(self.path).path == family_links.OPEN_PATH:
                # «Enlaces de la familia»: ask the hub to open a family URI in its app's window.
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                if not 0 < length <= MAX_BODY:
                    self.close_connection = True
                    return self.reply({"ok": False, "reason": "bad_request"}, 413 if length > MAX_BODY else 400)
                try:
                    payload = json.loads(self.rfile.read(length))
                except ValueError:
                    payload = None
                status, body = family_links.answer_post(payload)
                return self.reply(body, status)
            path = urlsplit(self.path).path
            if path.startswith(fam_gestures.HUB_PATH + "/"):
                return self.ask_hub("POST")
            if path.startswith(fam_faults.ROUTE + "/"):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                if not 0 <= length <= fam_faults.MAX_REPORT:
                    return self.refuse_post(413)
                told = fam_faults.serve(faults, "POST", path, raw=self.rfile.read(length))
                return self.reply(told[1], told[0]) if told else self.reply({"ok": False, "error": "not found"}, 404)
            if path.startswith(fam_undo.ROUTE + "/"):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                if not 0 <= length <= 8 * MAX_BODY:
                    self.close_connection = True
                    return self.reply({"ok": False, "error": "bad request"}, 400)
                undo = fam_undo.serve(proposals.changes, "POST", path, "", self.rfile.read(length))
                return self.reply(*(undo or ({"ok": False, "error": "not found"}, 404)))
            if path == fam_proposals.PATH or path.startswith(fam_proposals.PATH + "/"):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    payload = json.loads(self.rfile.read(length)) if 0 < length <= 8 * MAX_BODY else {}
                except ValueError:
                    payload = {}
                return self.proposal_answer(lambda: proposed.post(proposals, path, payload if isinstance(payload, dict) else {}))
            if path != "/api/agent/call":
                return self.reply({"ok": False, "error": "not found"}, 404)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_CALL:
                    self.close_connection = True
                    return self.reply({"ok": False, "error": "body must be 1 byte to 8 MiB"}, 413)
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise StoreError("request must be an object")
                if identity == "agent" and not body.get("caller"):
                    raise StoreError("caller identity is required; an older Hub must be restarted after its contract update")
                caller = "ui" if identity == "ui" else body["caller"]
                # Direct Atlas token is its operator credential; Hub attests sibling
                # identity after authenticating that sibling's own token.
                tool = body.get("name") or body.get("tool")
                arguments = body.get("arguments", {})
                if tool == "atlas_link_health":
                    if arguments != {}:
                        raise StoreError("atlas_link_health takes no arguments")
                    return self.reply({"ok": True, "tool": tool, "result": {
                        "ok": True, "app": "atlas", "version": __version__,
                    }})
                result = as_proposal(body, tool, arguments, self.headers) if identity == "agent" and isinstance(arguments, dict) else None
                if result is None:
                    run = lambda: store.dispatch(tool, arguments, caller)  # noqa: E731
                    result = recorded(body, tool, arguments, self.headers, run) if identity == "agent" and isinstance(arguments, dict) else run()
                family.record_call(tool, ok=True, caller=caller)
                return self.reply({"ok": True, "tool": tool, "result": result})
            except StoreError as exc:
                return self.reply({"ok": False, "error": str(exc)}, exc.status)
            except AppError as exc:
                return self.reply({"ok": False, **exc.to_dict()}, exc.status)
            except (ValueError, TypeError, KeyError):
                return self.reply({"ok": False, "error": "invalid request"}, 400)
            except Exception:
                logging.getLogger("atlas").exception("Local storage operation failed")
                return self.reply({"ok": False, "error": "storage operation failed; inspect local logs"}, 500)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server
