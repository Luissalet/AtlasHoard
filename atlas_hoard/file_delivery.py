"""Stream registered originals through the existing Atlas HTTP server."""

from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from urllib.parse import parse_qs, quote, urlsplit

from .project_bundles import PROJECT_BUNDLE_PATH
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
            if path != PROJECT_BUNDLE_PATH and not (
                path.startswith(prefix) and file_id and separator and action in ("download", "image", "pdf", "pdf-page")
            ):
                return super().do_GET()
            if not self.same_origin():
                return self.reply({"ok": False, "error": "origin refused"}, 403)
            params = parse_qs(address.query)
            revision = params.get("revision", [None])[0]
            identity = self.authorized()
            if not identity and action == "download":
                identity = store.ticket_reader(file_id, revision, params.get("ticket", [""])[0])
            if not identity:
                return self.reply({"ok": False, "error": "authentication required"}, 401)

            caller = "hub" if identity == "agent" else identity
            if path == PROJECT_BUNDLE_PATH:
                return self.project_bundle(address.query, caller)

            try:
                original, filename, kept = store.download_source(file_id, caller, revision)
            except StoreError as exc:
                if revision and exc.status == 404:
                    return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                return self.reply({"ok": False, "error": str(exc)}, exc.status)

            if action == "download":
                content_type = "application/octet-stream"
            elif action == "image":
                content_type = image_preview_type(filename)
            else:
                content_type = "application/pdf" if Path(filename).suffix.lower() == ".pdf" else None
            if not content_type:
                return self.reply({"ok": False, "error": "file has no preview in this format"}, 415)
            if action == "pdf-page" and (not revision or kept):
                return self.pdf_page(original)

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
                    if action == "pdf-page":
                        preview = Path(resources.enter_context(TemporaryDirectory())) / "preview.pdf"
                        with preview.open("wb") as target:
                            if not copy_verified(source, target, revision, remaining):
                                return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                        return self.pdf_page(preview)
                    stream = resources.enter_context(TemporaryFile())
                    if not copy_verified(source, stream, revision, remaining):
                        return self.reply({"ok": False, "code": "revision_unavailable"}, 409)
                    stream.seek(0)
                disposition = {"download": "attachment", "pdf": "inline"}.get(action)
                self.send_stream(stream, remaining, content_type, filename, disposition)

        def project_bundle(self, query, caller):
            params = parse_qs(query)
            args = {"project_id": params.get("project_id", [""])[0], "file_ids": params.get("file_id", [])}
            with TemporaryFile() as output:
                try:
                    result_id = params.get("result_id", [None])[0]
                    set_id = params.get("set_id", [None])[0]
                    if result_id:
                        filename = store.write_result_bundle(result_id, caller, output)
                    elif set_id:
                        filename = store.write_reference_set_bundle(
                            {"project_id": args["project_id"], "id": set_id}, caller, output,
                        )
                    else:
                        filename = store.write_project_bundle(args, caller, output)
                except StoreError as exc:
                    return self.reply({"ok": False, "error": str(exc)}, exc.status)
                except OSError:
                    return self.reply({"ok": False, "error": "project archive could not be built"}, 409)
                length = output.tell()
                output.seek(0)
                self.send_stream(output, length, "application/zip", filename, "attachment")

        def send_stream(self, stream, remaining, content_type, filename, disposition):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(remaining))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if disposition:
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
                with pymupdf.open(source, filetype="pdf") as document:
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
