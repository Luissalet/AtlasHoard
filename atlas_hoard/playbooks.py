"""Job folders that work as recipes: named inputs, ordered steps, outputs that can be checked, and runs that resume.

A playbook is the recipe. A run applies it to other files in a project, inside a folder of its own with one numbered
subfolder per step and an ENCARGO.md anyone can follow without Atlas. A finished step is an ordinary derived result, so
file lineage and "what depends on this file" already know about it; when an input changes, only the steps that used it
(and what came after them) ask to be done again.
"""

import csv
import io
import json
from pathlib import Path
import re
import secrets
import time
import unicodedata

from .run_worker import clean_make
from .store import StoreError, app_id, canonical, text

CHECKS = ("extension", "min_bytes", "columns", "min_rows", "contains")
GUIDE = "ENCARGO.md"


def slug(value, fallback):
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:50] or fallback


def _items(value, name, maximum):
    if not isinstance(value, list) or not 1 <= len(value) <= maximum or not all(isinstance(item, dict) for item in value):
        raise StoreError(f"{name} must be a list of 1..{maximum} objects")
    return value


def clean_spec(args):
    """Validate a recipe. A step may use the inputs and the outputs of earlier steps, by key."""
    inputs, steps, known = [], [], set()

    def key(entry, label):
        value = slug(text(entry.get("key") or label, "key", 80, required=True), "item")
        if value in known:
            raise StoreError(f"the key {value} is used twice")
        known.add(value)
        return value

    def checks(entry):
        found = entry.get("checks") or {}
        if not isinstance(found, dict) or set(found) - set(CHECKS):
            raise StoreError("checks may use: " + ", ".join(CHECKS))
        return found

    for entry in _items(args.get("inputs"), "inputs", 20):
        label = text(entry.get("label", ""), "label") or text(entry.get("key"), "key", 80, required=True)
        inputs.append({"key": key(entry, label), "label": label, "checks": checks(entry)})
    for entry in _items(args.get("steps"), "steps", 40):
        title = text(entry.get("title"), "title", required=True)
        uses = entry.get("uses") or [steps[-1]["key"] if steps else inputs[0]["key"]]
        missing = [value for value in uses if value not in known]
        if missing:
            raise StoreError(f"step {title} uses something that comes later or does not exist: {', '.join(map(str, missing))}")
        make = clean_make(entry.get("make"))
        steps.append({"key": key(entry, title), "title": title, **({"make": make} if make else {}),
                      "instructions": text(entry.get("instructions", ""), "instructions", 8000),
                      "uses": list(dict.fromkeys(uses)), "output": text(entry.get("output") or "", "output") or None,
                      "app": app_id(entry["app"]) if entry.get("app") else None, "checks": checks(entry)})
    return {"goal": text(args.get("goal", ""), "goal", 2000), "inputs": inputs, "steps": steps}


def _table(path):
    if path.suffix.lower() not in (".csv", ".tsv"):
        return None
    raw = path.read_bytes()
    encoding = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        content = raw.decode(encoding)
    except UnicodeDecodeError:
        return None
    sample = content[:4096].split("\n", 1)[0]
    separator = "\t" if path.suffix.lower() == ".tsv" else max(",;\t", key=sample.count)
    rows = csv.reader(io.StringIO(content, newline=""), delimiter=separator)
    return [name.strip() for name in next(rows, [])], sum(any(cell.strip() for cell in row) for row in rows)


def failed_checks(path, checks):
    """What an output lacks, as {check, expected, found}. Nothing to say means it is acceptable."""
    problems = []

    def missing(check, expected, found):
        problems.append({"check": check, "expected": expected, "found": found})

    size = path.stat().st_size
    if size < max(1, int(checks.get("min_bytes") or 1)):
        missing("min_bytes", checks.get("min_bytes") or 1, size)
    if checks.get("extension") and path.suffix.lower() != "." + str(checks["extension"]).lower().lstrip("."):
        missing("extension", checks["extension"], path.suffix)
    if checks.get("columns") or checks.get("min_rows"):
        table = _table(path)
        if table is None:
            missing("columns", checks.get("columns"), None)
        else:
            absent = [name for name in checks.get("columns") or [] if name not in table[0]]
            if absent:
                missing("columns", absent, table[0])
            if checks.get("min_rows") and table[1] < int(checks["min_rows"]):
                missing("min_rows", checks["min_rows"], table[1])
    wanted = checks.get("contains") or []
    if wanted:
        content = path.read_bytes().decode("utf-8", "replace")
        for phrase in [wanted] if isinstance(wanted, str) else wanted:
            if phrase not in content:
                missing("contains", phrase, None)
    return problems


def learned_checks(path):
    """Checks a finished output suggests for the next time: its format and, for a table, its columns."""
    checks = {"extension": path.suffix.lower()} if path.suffix else {}
    table = _table(path) if path.is_file() else None
    if table and any(table[0]):
        checks.update(columns=[name for name in table[0] if name], min_rows=1)
    return checks


class Playbooks:
    def _init_playbooks(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS playbooks (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL,
            spec TEXT NOT NULL, updated REAL NOT NULL)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS playbook_runs (
            id TEXT PRIMARY KEY, playbook_id TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id),
            name TEXT NOT NULL, folder TEXT NOT NULL, spec TEXT NOT NULL, inputs TEXT NOT NULL,
            steps TEXT NOT NULL, created REAL NOT NULL)""")

    def _playbook(self, playbook_id, caller):
        row = self.db.execute("SELECT * FROM playbooks WHERE id=?", (str(playbook_id),)).fetchone()
        if row is None:
            raise StoreError("playbook not found", 404)
        self._project(row["project_id"], caller)
        return row

    @staticmethod
    def _playbook_view(row, runs=0):
        return {"id": row["id"], "name": row["name"],
                "project_id": row["project_id"], "updated": row["updated"], "runs": runs, **json.loads(row["spec"])}

    def playbooks(self, args, caller):
        caller = app_id(caller)
        with self._lock:
            visible = {project["id"] for project in self.project_list({}, caller)["projects"]}
            runs = dict(self.db.execute("SELECT playbook_id, COUNT(*) FROM playbook_runs GROUP BY playbook_id").fetchall())
            rows = self.db.execute("SELECT * FROM playbooks ORDER BY updated DESC").fetchall()
            return {"ok": True, "playbooks": [self._playbook_view(row, runs.get(row["id"], 0))
                                              for row in rows if row["project_id"] in visible]}

    def playbook_save(self, args, caller):
        caller = app_id(caller)
        spec, name = clean_spec(args), text(args.get("name"), "name", required=True)
        with self._lock, self.db:
            if args.get("id"):
                row = self._playbook(args["id"], caller)
                self.db.execute("UPDATE playbooks SET name=?, spec=?, updated=? WHERE id=?",
                                (name, canonical(spec), time.time(), row["id"]))
                return {"ok": True, "playbook": self._playbook_view(self._playbook(row["id"], caller))}
            project = self._project(args.get("project_id"), caller)
            uid = secrets.token_hex(8)
            self.db.execute("INSERT INTO playbooks VALUES (?,?,?,?,?)", (uid, project["id"], name, canonical(spec), time.time()))
            return {"ok": True, "playbook": self._playbook_view(self._playbook(uid, caller))}

    def playbook_remove(self, args, caller):
        with self._lock, self.db:
            row = self._playbook(args.get("id"), app_id(caller))
            self.db.execute("DELETE FROM playbooks WHERE id=?", (row["id"],))
            return {"ok": True, "removed": True}

    def playbook_from_project(self, args, caller):
        """Turn the results already recorded in a project into a recipe: their order, sources, operations and formats."""
        caller = app_id(caller)
        with self._lock:
            project = self._project(args.get("project_id"), caller)
            wanted = args.get("result_ids")
            rows = [row for row in self.db.execute(
                        "SELECT * FROM results WHERE project_id=? ORDER BY created, id", (project["id"],))
                    if not wanted or row["id"] in wanted]
            if not rows:
                raise StoreError("this project has no recorded results to learn from", 409)
            keys, inputs, steps = {}, [], []

            def name_key(value, fallback):
                base, number = slug(value, fallback), 2
                while (candidate := base if number == 2 else f"{base}-{number - 1}") in keys.values():
                    number += 1
                return candidate

            made = {row["output_id"] for row in rows}

            def describe(file_id):
                view = self._file_view(self._file(file_id, caller, project["id"])[0], project)
                return view, learned_checks(Path(view["path"])) if view["exists"] else {}

            pending = list(rows)
            while pending:
                row = next((row for row in pending if all(
                    source["id"] in keys or source["id"] not in made for source in json.loads(row["sources"]))), pending[0])
                pending.remove(row)
                recipe, uses = json.loads(row["recipe"]), []
                for source in json.loads(row["sources"]):
                    if source["id"] not in keys:
                        view, checks = describe(source["id"])
                        keys[source["id"]] = name_key(Path(view["path"]).stem, "entrada")
                        checks.pop("min_rows", None)
                        inputs.append({"key": keys[source["id"]], "label": view["title"], "checks": checks})
                    uses.append(keys[source["id"]])
                view, checks = describe(row["output_id"])
                step = name_key(recipe["operation"], "paso")
                options = {name: value for name, value in recipe.items() if name not in ("operation", "playbook", "step", "version")}
                steps.append({"key": step, "title": recipe["operation"], "uses": uses, "output": Path(view["path"]).name,
                              "checks": checks, "instructions": "\n".join(
                                  f"{name}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
                                  for name, value in options.items())[:8000]})
                keys[row["output_id"]] = step
            spec = {"name": args.get("name") or project["name"], "project_id": project["id"], "goal": project["goal"],
                    "inputs": inputs, "steps": steps}
        if args.get("preview"):
            return {"ok": True, "draft": spec}
        return self.playbook_save(spec, caller)

    def playbook_start(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            playbook = self._playbook(args.get("id"), caller)
            project = self._project(args.get("project_id") or playbook["project_id"], caller)
            spec, given, chosen = json.loads(playbook["spec"]), args.get("inputs") or {}, {}
            lacking = [entry["label"] for entry in spec["inputs"] if not given.get(entry["key"])]
            if lacking:
                raise StoreError("choose a file for: " + ", ".join(lacking))
            for entry in spec["inputs"]:
                row, _ = self._file(given[entry["key"]], caller, project["id"])
                row = self._refresh(row, project)
                if row["state"] != "available":
                    raise StoreError(f"the file for {entry['label']} is missing", 409)
                problems = failed_checks(Path(self._file_view(row, project)["path"]), entry["checks"])
                if problems and not args.get("force"):
                    return {"ok": True, "state": "input_rejected", "input": entry["key"], "label": entry["label"], "problems": problems}
                chosen[entry["key"]] = {"file_id": row["id"], "revision": row["revision"]}
            name = text(args.get("name") or playbook["name"], "name", required=True)
            uid = secrets.token_hex(8)
            folder = f"shared/{slug(name, 'encargo')}-{uid[:6]}"
            for number, step in enumerate(spec["steps"], 1):
                (self._folder(project) / folder / f"{number:02d}-{step['key']}").mkdir(parents=True)
            self.db.execute("INSERT INTO playbook_runs (id, playbook_id, project_id, name, folder, spec, inputs, steps, created) VALUES (?,?,?,?,?,?,?,?,?)",
                            (uid, playbook["id"], project["id"], name, folder, canonical(spec), canonical(chosen), "{}", time.time()))
            report = self._run_report(self._run(uid, caller), caller)
        if args.get("work", True) and spec["steps"][0].get("make"):
            return self.run_work({"id": uid, "follow": args.get("follow")}, caller)
        return report

    def _run(self, run_id, caller):
        row = self.db.execute("SELECT * FROM playbook_runs WHERE id=?", (str(run_id),)).fetchone()
        if row is None:
            raise StoreError("run not found", 404)
        self._project(row["project_id"], caller)
        return row

    def locate(self, kind, item_id, caller="ui", **options):
        if kind != "run":
            return super().locate(kind, item_id, caller, **options)
        with self._lock:
            row = self._run(item_id, app_id(caller))
            return {"project_id": row["project_id"], "run_id": row["id"]}

    def _run_file(self, file_id, project, caller):
        row, _ = self._file(file_id, caller, project["id"])
        view = self._file_view(self._refresh(row, project), project)
        return {"file_id": view["id"], "title": view["title"], "uri": view["uri"], "path": view["path"],
                "revision": view["revision"] if view["exists"] else None}

    def _run_report(self, row, caller):
        """Where a run stands. A step is ready when what it uses is done, and stale when that changed afterwards."""
        project = self._project(row["project_id"], caller)
        spec, saved, inputs = json.loads(row["spec"]), json.loads(row["steps"]), json.loads(row["inputs"])
        material = {key: self._run_file(entry["file_id"], project, caller) for key, entry in inputs.items()}
        usable = {key: entry["revision"] is not None for key, entry in material.items()}
        steps, root = [], self._folder(project) / row["folder"]
        for number, step in enumerate(spec["steps"], 1):
            record, folder = saved.get(step["key"]), f"{number:02d}-{step['key']}"
            view = {"number": number, **step, "folder": str(root / folder), "problems": (record or {}).get("problems", []),
                    "uses": [{"key": key, **material.get(key, {})} for key in step["uses"]]}
            ready = all(usable.get(key) for key in step["uses"])
            if record and record.get("file_id"):
                output = self._run_file(record["file_id"], project, caller)
                material[step["key"]] = output
                view["result"] = output
                same = {key: (material.get(key) or {}).get("revision") for key in step["uses"]} == record["sources"]
                if record["problems"]:
                    state = "failed"
                elif output["revision"] != record["revision"]:
                    state = "changed" if output["revision"] else "missing"
                else:
                    state = "done" if same and ready else "stale"
            else:
                state = "ready" if ready else "waiting"
            view["state"] = state
            usable[step["key"]] = state in ("done", "changed")
            steps.append(view)
        done = sum(step["state"] in ("done", "changed") for step in steps)
        following = next((step for step in steps if step["state"] not in ("done", "changed", "waiting")), None)
        auto = json.loads(row["auto"] or "{}")
        report = {"ok": True, "state": "finished" if done == len(steps) else "open", "run": {
            "work": {key: auto[key] for key in ("state", "step", "error", "since", "follow", "conversion") if key in auto},
            "id": row["id"], "uri": f"hoard://atlas/run/{row['id']}", "name": row["name"], "playbook_id": row["playbook_id"],
            "project_id": project["id"], "goal": spec["goal"], "created": row["created"], "folder": str(root),
            "inputs": [{**entry, **material[entry["key"]], "started_with": inputs[entry["key"]]["revision"]} for entry in spec["inputs"]],
            "steps": steps, "done": done, "total": len(steps), "next": following["key"] if following else None}}
        self._write_guide(root, report["run"])
        return report

    @staticmethod
    def _write_guide(root, run):
        marks = {"done": "x", "changed": "x"}
        lines = [f"# {run['name']}", "", run["goal"], "", "## Entradas", ""]
        lines += [f"- {entry['label']}: `{entry['path']}`" for entry in run["inputs"]]
        lines += ["", "## Pasos", ""]
        for step in run["steps"]:
            lines.append(f"- [{marks.get(step['state'], ' ')}] **{step['number']}. {step['title']}** → `{Path(step['folder']).name}/{step['output'] or ''}`")
            lines += ["  " + line for line in step["instructions"].splitlines()]
            if step["checks"]:
                lines.append("  Comprobación: " + json.dumps(step["checks"], ensure_ascii=False))
        content = "\n".join(lines) + "\n"
        target = root / GUIDE
        if root.is_dir() and (not target.is_file() or target.read_text(encoding="utf-8") != content):
            target.write_text(content, encoding="utf-8", newline="\n")

    def run_get(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            return self._run_report(self._run(args.get("id"), caller), caller)

    def runs(self, args, caller):
        caller = app_id(caller)
        with self._lock, self.db:
            project = self._project(args.get("project_id"), caller)
            rows = self.db.execute("SELECT * FROM playbook_runs WHERE project_id=? ORDER BY created DESC", (project["id"],)).fetchall()
            found = []
            for row in rows:
                report = self._run_report(row, caller)
                run = report["run"]
                found.append({"state": report["state"], **{key: run[key] for key in ("id", "uri", "name", "done", "total", "next", "created", "folder", "work")}})
            return {"ok": True, "runs": found}

    def run_remove(self, args, caller):
        """Forget a run. Its folder and registered files stay where they are."""
        with self._lock, self.db:
            row = self._run(args.get("id"), app_id(caller))
            self.db.execute("DELETE FROM playbook_runs WHERE id=?", (row["id"],))
            return {"ok": True, "removed": True}

    def run_step_done(self, args, caller):
        """Register the output of a step, check it and record what it was made from."""
        caller = app_id(caller)
        with self._lock, self.db:
            row = self._run(args.get("id"), caller)
            report = self._run_report(row, caller)["run"]
            step = next((step for step in report["steps"] if step["key"] == (args.get("step") or report["next"])), None)
            if step is None:
                raise StoreError("there is no such step, or the run is finished", 409)
            if any(not used.get("revision") for used in step["uses"]):
                raise StoreError("finish the earlier steps first", 409)
            project = self._project(row["project_id"], caller)
            if args.get("file_id"):
                file, _ = self._file(args["file_id"], caller, project["id"])
                output = self._run_file(file["id"], project, caller)
            else:
                relative = args.get("relative_path") or self._single_output(project, step)
                output = self._register(project, relative, project["owner"], Path(relative).name)
                output = {"file_id": output["id"], "path": output["path"], "revision": output["revision"]}
            if not output["revision"]:
                raise StoreError("the output file is missing", 409)
            record = {"file_id": output["file_id"], "revision": output["revision"],
                      "sources": {used["key"]: used["revision"] for used in step["uses"]},
                      "problems": failed_checks(Path(output["path"]), step["checks"])}
            saved = json.loads(row["steps"])
            saved[step["key"]] = record
            self.db.execute("UPDATE playbook_runs SET steps=? WHERE id=?", (canonical(saved), row["id"]))
            sources = {used["file_id"]: used["revision"] for used in step["uses"]}
            if not record["problems"] and output["file_id"] not in sources:
                self.derived_publish({
                    "project_id": project["id"], "source_ids": list(sources), "source_revisions": sources,
                    "output_id": output["file_id"],
                    "recipe": {"operation": step["title"], "version": "1", "playbook": row["playbook_id"], "step": step["key"]},
                }, caller)
            return self._run_report(self._run(row["id"], caller), caller)

    def _single_output(self, project, step):
        folder = Path(step["folder"])
        expected = folder / step["output"] if step["output"] else None
        files = [expected] if expected is not None and expected.is_file() else [
            path for path in sorted(folder.glob("*")) if path.is_file()] if folder.is_dir() else []
        if len(files) != 1:
            raise StoreError(f"leave one file in {folder} or say which one is the output", 409)
        return files[0].relative_to(self._folder(project)).as_posix()
