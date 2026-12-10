"""Compare the central index with a page of local file search results."""

from __future__ import annotations

import logging
from threading import Lock, Thread
from time import monotonic

from .hoard_link import fam_know

log = logging.getLogger(__name__)


class FileSearchShadow:
    def __init__(self):
        self._slot = Lock()
        self._last = None
        self._until = 0.0

    def submit(self, project_id: str, sphere: str, uris: list[str]) -> None:
        if not uris or not self._slot.acquire(blocking=False):
            return
        scope = {"sphere": sphere, "project": project_id}
        key = (sphere, project_id, tuple(uris))
        if self._last == key and monotonic() < self._until:
            self._slot.release()
            return
        try:
            Thread(target=self._compare, args=(key, scope, uris), daemon=True,
                   name="atlas-file-search-shadow").start()
        except RuntimeError:
            self._slot.release()
            log.debug("Central memory comparison could not start")

    def _compare(self, key: tuple, scope: dict, uris: list[str]) -> None:
        try:
            answer = fam_know.get(uris, scope=scope, timeout_s=2.5)
            if not answer.get("ok"):
                log.debug("Central memory comparison unavailable")
                return
            result = answer.get("result") or {}
            matched = {item.get("uri") for item in result.get("items", [])}
            log.debug("Central memory coverage: %d of %d files", sum(uri in matched for uri in uris), len(uris))
            self._last = key
            self._until = monotonic() + 30.0
        except (AttributeError, TypeError, ValueError):
            log.debug("Central memory comparison returned invalid data")
        finally:
            self._slot.release()
