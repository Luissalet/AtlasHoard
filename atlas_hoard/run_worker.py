"""Job steps that do themselves: the Hub turns a material into another and Atlas puts the result in the step's folder.

A step of a recipe may say what it makes (``make: {"to": "deck/pptx", "route"?, "args"?}``). Running a job goes through
the steps that can be done: it asks the Hub for the conversion, brings the result, checks it like any other output and
goes on. It stops at a step for a person or at a problem, and starts again from there. A followed job looks at its
inputs and does again only the steps that used the one that changed."""

import json
import os
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import quote

from .hoard_link import fam_materials as fm, family
from .hoard_link._hubclient import fetch_detailed, hub_url
from .received import clean_name
from .store import StoreError, app_id, canonical, digest, text

POLL_S = 2.0
FOLLOW_S = 30.0
GIVE_UP_S = 6 * 3600


def clean_make(value):
    """``{"to", "route"?, "args"?}`` of a step, or None."""
    if not value:
        return None
    if isinstance(value, str):
        value = {"to": value}
    if not isinstance(value, dict) or not fm.is_type(value.get("to")):
        raise StoreError("make needs a material in to, such as deck/pptx or audio/wav")
    out = {"to": str(value["to"])}
    if value.get("route"):
        out["route"] = text(value["route"], "route", 1000)
    if value.get("does"):
        out["does"] = value["does"] if isinstance(value["does"], dict) else {"es": str(value["does"])[:300], "en": str(value["does"])[:300]}
    if value.get("app"):
        out["app"] = app_id(value["app"])
    if value.get("args"):
        if not isinstance(value["args"], dict):
            raise StoreError("args must be an object")
        out["args"] = value["args"]
    return out


class RunWorker:
    """Runs on threads of its own, one per job; the database is only held while a step is read or recorded."""

    def _init_run_worker(self):
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(playbook_runs)")}
        if "auto" not in columns:
            self.db.execute("ALTER TABLE playbook_runs ADD COLUMN auto TEXT NOT NULL DEFAULT '{}'")
        self._workers, self._closing = {}, threading.Event()

    def hub(self, path, body=None, timeout=60):
        """``(ok, answer)`` of the Hub with Atlas's own token."""
        token = self.data_dir / "mcp-token"
        headers = {"Authorization": "Bearer " + token.read_text(encoding="utf-8").strip()} if token.is_file() else {}
        status, answer, why = fetch_detailed(hub_url() + path, body, timeout=timeout, headers=headers)
        if status == 200 and isinstance(answer, dict) and answer.get("ok", True):
            return True, answer
        said = (answer.get("error") or answer.get("reason")) if isinstance(answer, dict) else ""
        return False, said or ("El Hub no contesta" if why else f"El Hub contestó {status}")

    # ---- what a step may do
    def step_options(self, args, caller):
        """What the family can make from a file or a kind of material: the choices for a step of a recipe."""
        if args.get("file_id"):
            with self._lock:
                row, project = self._file(args["file_id"], app_id(caller))
                query = "uri=" + quote(self._file_view(row, project)["uri"], safe="")
        elif args.get("from"):
            query = "from=" + quote(text(args["from"], "from", 60), safe="")
        else:
            raise StoreError("give file_id or from")
        if args.get("to"):
            query += "&to=" + quote(text(args["to"], "to", 60), safe="")
        ok, answer = self.hub("/api/materials/routes?" + query)
        if not ok:
            return {"ok": False, "error": answer, "options": []}
        options = []
        for route in answer.get("routes") or []:
            to = (route["steps"][-1].get("gives") if route.get("steps") else "") or route["to"]
            options.append({"to": to if fm.is_type(to) else route["to"], "route": route["id"], "label": route.get("to_label"), "does": route.get("does"), "app": route.get("app"),
                            "apps": list(dict.fromkeys(s.get("app") for s in route.get("steps") or [])), "time": route.get("time"), "needs": route.get("needs") or [],
                            "asks": route.get("asks") or [], "ready": route.get("ready", True)})
        return {"ok": True, "options": options}

    # ---- running
    def _auto(self, run_id, **changes):
        with self._lock, self.db:
            row = self.db.execute("SELECT auto FROM playbook_runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                return {}
            now = json.loads(row["auto"] or "{}")
            if changes:
                now.update(changes)
                now = {k: v for k, v in now.items() if v is not None}
                self.db.execute("UPDATE playbook_runs SET auto=? WHERE id=?", (canonical(now), run_id))
            return now

    def run_work(self, args, caller):
        """Do every step that can do itself, one after another; ``follow`` keeps doing it when an input changes, and
        ``stop`` leaves the job where it is."""
        with self._lock:
            row = self._run(args.get("id"), app_id(caller))
        run_id = row["id"]
        if args.get("follow") is not None:
            self._auto(run_id, follow=True if args["follow"] else None)
        if args.get("stop"):
            self._auto(run_id, state=None, follow=None, step=None)
            return self.run_get({"id": run_id}, "ui")
        self._launch(run_id)
        wait = min(110.0, float(args.get("wait_s") or 0))
        worker = self._workers.get(run_id)
        if worker is not None and wait > 0:
            worker.join(wait)
        return self.run_get({"id": run_id}, "ui")

    def _launch(self, run_id):
        with self._lock:
            worker = self._workers.get(run_id)
            if worker is not None and worker.is_alive():
                return
            self._auto(run_id, state="running", error=None)
            worker = self._workers[run_id] = threading.Thread(target=self._work, args=(run_id,), name="atlas-run-" + run_id, daemon=True)
            worker.start()

    def resume_runs(self):
        """After a restart, go on with the jobs that were running and watch the followed ones."""
        with self._lock:
            rows = [(r["id"], json.loads(r["auto"] or "{}")) for r in self.db.execute("SELECT id, auto FROM playbook_runs")]
        for run_id, auto in rows:
            if auto.get("state") == "running":
                self._launch(run_id)
        threading.Thread(target=self._watch, name="atlas-follow", daemon=True).start()

    def stop_workers(self):
        self._closing.set()

    def working(self):
        return any(worker.is_alive() for worker in self._workers.values())

    def _watch(self):
        seen = {}
        while not self._closing.wait(FOLLOW_S if seen else 3.0):
            with self._lock:
                rows = [(r["id"], json.loads(r["inputs"])) for r in self.db.execute("SELECT id, inputs, auto FROM playbook_runs") if json.loads(r["auto"] or "{}").get("follow")]
                paths = {run_id: [self._file_view(*self._file(entry["file_id"], "ui"))["path"] for entry in inputs.values()] for run_id, inputs in rows}
            for run_id, files in paths.items():
                mark = [(os.stat(p).st_mtime_ns, os.stat(p).st_size) if os.path.isfile(p) else None for p in files]
                if seen.get(run_id) != mark and None not in mark:
                    # A file still being written is left for the next look.
                    if run_id in seen and seen.get((run_id, "last")) != mark:
                        seen[(run_id, "last")] = mark
                        continue
                    seen[run_id] = mark
                    self._launch(run_id)
            seen.setdefault("on", True)

    def _work(self, run_id):
        try:
            while not self._closing.is_set() and self._auto(run_id).get("state") == "running":
                run = self.run_get({"id": run_id}, "ui")["run"]
                step = next((s for s in run["steps"] if s["key"] == run["next"]), None)
                if step is None:
                    finished = run["done"] == run["total"]
                    self._auto(run_id, state="done" if finished else "waiting", step=None, conversion=None)
                    if finished:
                        family.emit("run.finished", {"uri": run["uri"], "title": run["name"], "project": run["project_id"]})
                    return
                if not step.get("make"):
                    self._auto(run_id, state="person", step=step["key"], conversion=None)
                    return
                problem = self._make(run, step)
                if self._closing.is_set() or self._auto(run_id).get("state") != "running":
                    return
                if problem:
                    self._auto(run_id, state="failed", step=step["key"], error=problem, conversion=None)
                    family.emit("run.failed", {"uri": run["uri"], "title": run["name"], "step": step["title"], "error": problem})
                    return
        except StoreError as error:
            self._auto(run_id, state="failed", error=str(error), conversion=None)
        except Exception as error:  # noqa: BLE001 - the job says what happened instead of staying «running»
            import logging
            logging.getLogger("atlas").exception("the job %s stopped", run_id)
            self._auto(run_id, state="failed", error=f"{type(error).__name__}: {error}"[:300], conversion=None)

    def _make(self, run, step):
        """Do one step through the Hub. Returns what went wrong, or an empty text."""
        make, used = step["make"], step["uses"][0]
        by_key = {u["key"]: u for u in step["uses"]}
        going = self._auto(run["id"])
        basis = "|".join(f"{u['key']}={u.get('revision')}" for u in step["uses"])
        conversion = going.get("conversion") if going.get("step") == step["key"] and going.get("basis") == basis else None
        if not conversion:
            extra = {k: by_key[v[1:]]["path"] if isinstance(v, str) and v.startswith("@") and v[1:] in by_key else v for k, v in (make.get("args") or {}).items()}
            body = {"uri": used["uri"], "to": make["to"], "title": f"{used['title'].rsplit('.', 1)[0]}", **({"route": make["route"]} if make.get("route") else {}), **({"args": extra} if extra else {})}
            ok, answer = self.hub("/api/materials/convert", body)
            if not ok and make.get("route"):                      # the route is gone or renamed: any other way to the same thing
                body.pop("route")
                ok, answer = self.hub("/api/materials/convert", body)
            if not ok:
                return answer
            conversion = answer["id"]
            self._auto(run["id"], step=step["key"], conversion=conversion, basis=basis, since=time.time())
        started = time.monotonic()
        while True:
            ok, answer = self.hub("/api/materials/convert?id=" + quote(conversion, safe=""))
            if ok and answer.get("state") not in ("running", "waiting"):
                break
            if self._auto(run["id"]).get("state") != "running":
                return ""
            if time.monotonic() - started > GIVE_UP_S:
                return "La conversión no termina"
            if self._closing.wait(POLL_S):
                return ""
        if answer["state"] != "done":
            asked = ", ".join((a.get("label") or {}).get("es") or a.get("arg", "") for a in answer.get("asks") or [])
            return answer.get("error") or (f"Falta un dato: {asked}" if asked else "La conversión necesita que la mires en el Hub")
        return self._bring(run, step, answer["result"] or {})

    def _bring(self, run, step, result):
        """Put the result in the step's folder and hand it in."""
        made = result.get("uri") if str(result.get("uri") or "").startswith("hoard://") else ""
        if not result.get("path") and result.get("text") is None and not result.get("url") and made:
            wanted = step["make"]["to"] if "/" in step["make"]["to"] else ""
            ok, answer = self.hub("/api/things/material?uri=" + quote(made, safe="") + (f"&type={quote(wanted, safe='')}" if wanted else ""), timeout=300)
            if not ok and wanted:
                ok, answer = self.hub("/api/things/material?uri=" + quote(made, safe=""), timeout=300)
            if not ok:
                return answer
            result = {**answer, "uri": made, "title": result.get("title") or answer.get("title")}
        folder = Path(step["folder"])
        folder.mkdir(parents=True, exist_ok=True)
        kind = result.get("type") or step["make"]["to"]
        suffix = Path(result["path"]).suffix if result.get("path") else "." + fm.suffix_of(kind) if "/" in kind else ".txt"
        name = clean_name(step["output"] or (Path(str(result.get("name") or result.get("title") or step["title"])).stem + suffix))
        if not Path(name).suffix:
            name += suffix
        target = folder / name
        with self._lock:
            old = (step.get("result") or {}).get("file_id")
            if old and target.is_file():                          # the output it replaces stays among its revisions
                self.file_revision_keep({"file_id": old, "revision": digest(target)[0]}, "ui")
        stage = folder / (".atlas-" + name)
        if result.get("path"):
            shutil.copyfile(result["path"], stage)
        else:
            stage.write_text(result["text"] if result.get("text") is not None else str(result.get("url") or json.dumps(result.get("json"), ensure_ascii=False, indent=1)), encoding="utf-8")
        os.replace(stage, target)
        with self._lock, self.db:
            project = self._project(run["project_id"], "ui")
            relative = target.resolve().relative_to(self._folder(project)).as_posix()
            if made:
                self._save_family_reference(project["id"], made, "", str(result.get("title") or step["title"])[:200])
        report = self.run_step_done({"id": run["id"], "step": step["key"], "relative_path": relative}, "ui")
        done = next(s for s in report["run"]["steps"] if s["key"] == step["key"])
        if done["problems"]:
            return "El resultado no pasa la comprobación: " + ", ".join(p["check"] for p in done["problems"])
        return ""
