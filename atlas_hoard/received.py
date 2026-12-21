"""Keep what another app hands over: a copy among the project's shared files, with the address and revision it came from."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import NamedTemporaryFile

from .hoard_link import fam_open
from .store import MAX_FILE_BYTES, StoreError, app_id, canonical, digest, text


def clean_name(value, fallback="material"):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(value or "")).strip(" .")
    return re.sub(r"\s+", " ", name)[:120] or fallback


class Received:
    def material_save(self, args, caller):
        """Save a file, a text or an address in a project. Never overwrites: a taken name gets a number."""
        caller = app_id(caller)
        source, body, address = args.get("path"), args.get("text"), args.get("url")
        if sum(value not in (None, "") for value in (source, body, address)) != 1:
            raise StoreError("give one of path, text or url")
        title = text(args.get("title", ""), "title", 200)
        if source:
            original = Path(source).expanduser()
            if not original.is_absolute() or not original.is_file():
                raise StoreError("path must be an existing absolute file", 404)
            if original.stat().st_size > MAX_FILE_BYTES:
                raise StoreError("the file is too large", 413)
            name = args.get("name") or (title + original.suffix if title and not title.lower().endswith(original.suffix.lower()) else title or original.name)
        elif address:
            name = args.get("name") or (title or "enlace") + ".url"
            body = f"[InternetShortcut]\nURL={address}\n"
        else:
            name = args.get("name") or (title or body.strip().split("\n", 1)[0][:60]) + (".md" if re.search(r"^#{1,4} |\*\*|^- ", body, re.M) else ".txt")
        name = clean_name(name)
        with self._lock, self.db:
            project = self._project(args.get("project_id"), caller)
            folder = self._folder(project) / "shared"
            with NamedTemporaryFile(dir=folder, prefix=".atlas-save-", delete=False) as stage:
                if source:
                    with original.open("rb") as stream:
                        shutil.copyfileobj(stream, stage)
                else:
                    stage.write(body.encode("utf-8"))
            try:
                size, sha = os.path.getsize(stage.name), digest(Path(stage.name))[0]
                same = self._same_material(project, args.get("origin"), sha)
                if same is not None:
                    return {"ok": True, "file": same, "already": True}
                relative = self._reserve_upload_path(project, name)
                os.link(stage.name, self._path(project, relative, must_exist=False))
            finally:
                Path(stage.name).unlink(missing_ok=True)
            file = self._register(project, relative, project["owner"], title or Path(relative).name)
            self._note_origin(project, file, args.get("origin"), title or file["title"], sha, size)
            return {"ok": True, "file": file, "already": False}

    def _same_material(self, project, origin, sha):
        """The file this same content of this same thing was saved as, when it is still so."""
        address = fam_open.parse((origin or {}).get("uri") or "")
        if not address:
            return None
        for row in self.db.execute("SELECT file_id, receipt FROM file_deliveries WHERE project_id=? ORDER BY rowid DESC LIMIT 500", (project["id"],)):
            receipt = json.loads(row["receipt"])
            if receipt["details"]["origin"]["uri"] == address["uri"] and receipt["result"]["revision"] == sha:
                file, _ = self._file(row["file_id"], "hub", project["id"])
                view = self._file_view(self._refresh(file, project), project)
                if view["exists"] and view["revision"] == sha:
                    return view
        return None

    def _note_origin(self, project, file, origin, label, sha, size):
        address = fam_open.parse((origin or {}).get("uri") or "")
        if not address:
            return
        came = {"uri": address["uri"], "revision": str(origin.get("revision") or "")}
        if origin.get("locator") or address["locator"]:
            came["locator"] = origin.get("locator") or address["locator"]
        request_id = "material-" + hashlib.sha256(canonical([file["id"], came, sha]).encode()).hexdigest()[:32]
        receipt = {"status": "done", "request_id": request_id, "result": {"uri": file["uri"], "revision": sha}, "outputs": [],
                   "details": {"label": label, "sha256": sha.removeprefix("sha256:"), "size_bytes": size, "operation": "atlas_material_save", "origin": came,
                               "flow_id": request_id}}
        self.db.execute("INSERT OR IGNORE INTO file_deliveries VALUES (?, ?, ?, ?, ?)", (request_id, sha, project["id"], file["id"], canonical(receipt)))
        self._save_family_reference(project["id"], came["uri"], came.get("locator", ""), label)
