"""Stream registered originals through the existing Atlas HTTP server."""

from contextlib import ExitStack
import hashlib
import os
from tempfile import TemporaryFile
from urllib.parse import parse_qs, quote, urlsplit

from .project_catalogue import image_preview_type
from .server import make_server as make_base_server
from .store import StoreError


def make_server(store, token, port=0):
    server = make_base_server(store, token, port)
    base_handler = server.RequestHandlerClass

    class FileDeliveryHandler(base_handler):
        def do_GET(self):
            address = urlsplit(self.path)
            path = address.path
            prefix = "/api/files/"
            file_id, separator, action = path.removeprefix(prefix).partition("/")
            if not (path.startswith(prefix) and file_id and separator and action in ("download", "image")):
                return super().do_GET()
            if not self.same_origin():
                return self.reply({"ok": False, "error": "origin refused"}, 403)
            identity = self.authorized()
            if not identity:
                return self.reply({"ok": False, "error": "authentication required"}, 401)

            revision = parse_qs(address.query).get("revision", [None])[0] if action == "download" else None
            try:
                original = store.registered_original(file_id, "hub" if identity == "agent" else identity)
            except StoreError as exc:
                if revision and exc.status == 404:
                    return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                return self.reply({"ok": False, "error": str(exc)}, exc.status)

            content_type = "application/octet-stream" if action == "download" else image_preview_type(original)
            if not content_type:
                return self.reply({"ok": False, "error": "file has no image preview"}, 415)

            try:
                source = original.open("rb")
            except FileNotFoundError:
                if revision:
                    return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                return self.reply({"ok": False, "error": "file is missing from disk"}, 404)
            except OSError:
                return self.reply({"ok": False, "error": "file could not be read"}, 409)

            with source, ExitStack() as resources:
                remaining = os.fstat(source.fileno()).st_size
                stream = source
                if revision:
                    stream = resources.enter_context(TemporaryFile())
                    hasher = hashlib.sha256()
                    left = remaining
                    while left:
                        chunk = source.read(min(left, 64 * 1024))
                        if not chunk:
                            break
                        hasher.update(chunk)
                        stream.write(chunk)
                        left -= len(chunk)
                    if left or revision != "sha256:" + hasher.hexdigest():
                        return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                    stream.seek(0)
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(remaining))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if action == "download":
                    filename = quote(original.name, safe="")
                    self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{filename}")
                self.end_headers()
                try:
                    while remaining:
                        chunk = stream.read(min(remaining, 64 * 1024))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except OSError:
                    self.close_connection = True

    server.RequestHandlerClass = FileDeliveryHandler
    return server
