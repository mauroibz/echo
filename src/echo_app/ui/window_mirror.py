"""The window's part of the mirror: passes in the background, and what the list and Details show."""

from __future__ import annotations

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices

from .. import mirror, settings
from .common import run_task

CHANGED_DELAY_MS = 3000  # a recording settles (a summary follows its transcript) before it is copied
FULL_PASS_MS = 10 * 60 * 1000  # retries failures and catches a folder that came back (a remounted drive)


class MirrorMixin:
    def _build_mirror(self):
        self._mirror_ids: set[str] = set()
        self._mirror_full = False
        self._mirror_busy = False
        self._mirror_announce = False
        self._mirror_errors: dict[str, str] = {}  # recording id -> the failure last told
        self._mirror_error = ""  # the whole pass's last failure (the folder is gone)
        self._mirror_timer = QTimer(self, singleShot=True, interval=CHANGED_DELAY_MS, timeout=self._mirror_run)
        self._mirror_every = QTimer(self, interval=FULL_PASS_MS, timeout=lambda: self.mirror_now())
        self._mirror_every.start()
        self.model.recordings_changed.connect(self._mirror_changed)
        self.details.mirror_of = self.model.mirror_state
        self.details.open_folder = lambda folder: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self._mirror_configure()
        QTimer.singleShot(4000, lambda: self.mirror_now())

    def _mirror_configure(self):
        cfg, _ = settings.load()
        self.model.mirror_cfg = (cfg.mirror_dir, list(cfg.mirror_tags))
        self.list.viewport().update()
        self.details.refresh()

    def mirror_now(self, announce: bool = False):
        """A pass over the whole library (at start, every few minutes, after Settings)."""
        self._mirror_full = True
        self._mirror_announce = self._mirror_announce or announce
        self._mirror_timer.start(0)

    def _mirror_changed(self, ids: list):
        dest, rules = self.model.mirror_cfg
        if dest and rules:
            self._mirror_ids.update(ids)
            self._mirror_timer.start()

    def _mirror_run(self):
        dest, rules = self.model.mirror_cfg
        if not (dest and rules):
            self._mirror_ids.clear()
            self._mirror_full = self._mirror_announce = False
            return
        if self._mirror_busy:  # one pass at a time; this one follows
            self._mirror_timer.start(1000)
            return
        ids = None if self._mirror_full else sorted(self._mirror_ids)
        announce = self._mirror_announce
        self._mirror_ids.clear()
        self._mirror_full = self._mirror_announce = False
        self._mirror_busy = True

        def done(res: mirror.Result):
            self._mirror_busy = False
            self.list.viewport().update()
            self.details.refresh()
            # Say each problem once, not on every pass that meets it again.
            new = {rid: why for rid, why in res.failed.items() if self._mirror_errors.get(rid) != why}
            for rid in res.written + res.removed:
                self._mirror_errors.pop(rid, None)
            self._mirror_errors.update(res.failed)
            folder_problem = res.error and (announce or self._mirror_error != res.error)
            self._mirror_error = res.error
            if folder_problem or (announce and not new):
                self.show_message(res.summary())
            elif new:
                rid, why = next(iter(new.items()))
                rec = self.library.get(rid)
                self.show_message(f"Could not copy “{rec.meta.title if rec else rid}” to the mirror: {why}")

        def failed(msg: str):
            self._mirror_busy = False
            self.show_message(f"Mirror: {msg}")

        run_task(mirror.sync, self.library, dest, rules, ids, on_done=done, on_error=failed)
