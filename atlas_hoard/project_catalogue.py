"""Catalogue operations over existing project folders and registered files."""

from pathlib import Path
import os

from .store import StoreError, Workspace, search_text, text


class CatalogueWorkspace(Workspace):
    def dispatch(self, tool, args=None, caller="hub"):
        handlers = {
            "atlas_files_discover": self.discover_files,
            "atlas_files_register_batch": self.register_files,
            "atlas_catalogue_search": self.search_catalogue,
        }
        if tool not in handlers:
            return super().dispatch(tool, args, caller)
        if args is not None and not isinstance(args, dict):
            raise StoreError("arguments must be an object")
        return handlers[tool](args or {}, caller)

    def discover_files(self, args, caller):
        location = super().dispatch("atlas_location", args, caller)
        project_id = location["project_id"]
        folder = Path(location["path"])
        prefix = location["relative_path"]
        with self._lock:
            rows = self.db.execute(
                "SELECT relative_path FROM files WHERE project_id=? AND external_path IS NULL",
                (project_id,),
            )
            registered = {os.path.normcase(row[0]) for row in rows}
        candidates = []
        for directory, subfolders, files in os.walk(folder):
            directory = Path(directory)
            subfolders[:] = [
                name for name in subfolders
                if (directory / name).resolve() == directory / name
            ]
            for name in files:
                path = directory / name
                if path.is_symlink() or not path.is_file():
                    continue
                relative = prefix + "/" + path.relative_to(folder).as_posix()
                if os.path.normcase(relative) not in registered:
                    candidates.append(relative)
        candidates.sort(key=str.casefold)
        return {"ok": True, "project_id": project_id, "relative_paths": candidates}

    def register_files(self, args, caller):
        args = args or {}
        paths = args.get("relative_paths")
        if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
            raise StoreError("relative_paths must be an array of file paths")
        common = {"project_id": args.get("project_id")}
        if args.get("app"):
            common["app"] = args["app"]
        files, errors = [], []
        for path in dict.fromkeys(paths):
            try:
                result = super().dispatch("atlas_file_register", {**common, "relative_path": path}, caller)
                files.append(result["file"])
            except (StoreError, OSError) as exc:
                errors.append({"relative_path": path, "error": str(exc)})
        return {"ok": True, "files": files, "errors": errors}

    def search_catalogue(self, args, caller):
        query = text(args.get("query", ""), "query")
        terms = search_text(query).split()
        availability = args.get("availability", "all")
        if availability not in ("all", "present", "missing"):
            raise StoreError("availability must be all, present or missing")
        offset = args.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise StoreError("offset must be a nonnegative integer")
        limit = 20
        results, total = [], 0
        with self._lock:
            projects = super().dispatch("atlas_projects", {"sphere": args.get("sphere")}, caller)
            for project in projects["projects"]:
                rows = self.db.execute(
                    "SELECT * FROM files WHERE project_id=? ORDER BY title COLLATE NOCASE, id",
                    (project["id"],),
                )
                for row in rows:
                    haystack = search_text(" ".join((row["title"], row["external_path"] or row["relative_path"])))
                    if not all(term in haystack for term in terms):
                        continue
                    in_page = offset <= total < offset + limit
                    if availability != "all" or in_page:
                        file = self._file_view(row, project)
                        if availability != "all" and file["exists"] != (availability == "present"):
                            continue
                        if in_page:
                            results.append({
                                "id": file["id"], "uri": file["uri"], "title": file["title"],
                                "exists": file["exists"], "project_id": project["id"],
                                "project": project["name"], "sphere": project["sphere"],
                            })
                    total += 1
        return {"ok": True, "files": results, "total": total, "has_more": offset + limit < total}
