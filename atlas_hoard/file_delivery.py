"""Stream registered originals through the existing Atlas HTTP server."""

from contextlib import ExitStack
import os
from tempfile import TemporaryFile
from urllib.parse import parse_qs, quote, urlsplit

from .project_catalogue import image_preview_type
from .revision_copies import copy_verified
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
            if not (path.startswith(prefix) and file_id and separator and action in ("download", "image", "pdf", "pdf-page")):
                return super().do_GET()
            if not self.same_origin():
                return self.reply({"ok": False, "error": "origin refused"}, 403)
            identity = self.authorized()
            if not identity:
                return self.reply({"ok": False, "error": "authentication required"}, 401)

            revision = parse_qs(address.query).get("revision", [None])[0] if action == "download" else None
            try:
                original, filename, kept = store.download_source(
                    file_id, "hub" if identity == "agent" else identity, revision,
                )
            except StoreError as exc:
                if revision and exc.status == 404:
                    return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                return self.reply({"ok": False, "error": str(exc)}, exc.status)

            if action == "pdf-page" and original.suffix.lower() == ".pdf":
                return self.pdf_page(original)

            if action == "download":
                content_type = "application/octet-stream"
            elif action == "image":
                content_type = image_preview_type(original)
            else:
                content_type = "application/pdf" if original.suffix.lower() == ".pdf" else None
            if not content_type:
                return self.reply({"ok": False, "error": "file has no preview in this format"}, 415)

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
                if revision and not kept:
                    stream = resources.enter_context(TemporaryFile())
                    if not copy_verified(source, stream, revision, remaining):
                        return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                    stream.seek(0)
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(remaining))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if action in ("download", "pdf"):
                    disposition = "attachment" if action == "download" else "inline"
                    self.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quote(filename, safe='')}")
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

        def pdf_page(self, source):
            try:
                import pymupdf
            except ImportError:
                return self.reply({"ok": False, "error": "PDF page renderer is unavailable"}, 501)

            try:
                with pymupdf.open(source) as document:
                    if document.needs_pass or not len(document):
                        return self.reply({"ok": False, "error": "first PDF page is unavailable"}, 415)
                    page = document[0]
                    scale = min(840 / max(page.rect.width, 1), 1080 / max(page.rect.height, 1))
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                    image = pixmap.tobytes("png")
            except (OSError, RuntimeError, ValueError):
                return self.reply({"ok": False, "error": "first PDF page could not be rendered"}, 415)
            return self.reply(image, content_type="image/png")

    server.RequestHandlerClass = FileDeliveryHandler
    return server
