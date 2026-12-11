"""Background replan while the API runs (see app/services/replan.py).

Runs once at startup, then every `REPLAN_INTERVAL_MINUTES` (default 60; 0 turns it off). Hourly
is enough because each location's day rolls over at its own local midnight, at different UTC
times, and nothing else in a plan changes with time alone.
"""
from __future__ import annotations

import logging
import threading

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.services.replan import replan_all

log = logging.getLogger("control_tower.replan")


class Replanner:
    def __init__(self, factory: sessionmaker[Session], settings: Settings):
        self.factory, self.settings = factory, settings
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.settings.replan_interval_minutes <= 0:
            log.info("background replan is off (REPLAN_INTERVAL_MINUTES=0)")
            return
        self._thread = threading.Thread(target=self._loop, name="replan", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=30)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                r = replan_all(self.factory, settings=self.settings)
                log.info("replan: %d SKUs, %d changed, %d promise changes, %d exception changes%s",
                         r.skus, r.skus_changed, r.promise_changes, r.exception_changes,
                         f", failed SKUs {r.failed}" if r.failed else "")
            except Exception:  # e.g. database down; try again next time
                log.exception("replan run failed")
            self._stop.wait(self.settings.replan_interval_minutes * 60)
