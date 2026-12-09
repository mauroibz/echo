"""The window's part of mirrors: passes in the background, what the list and Details show, and the
read-only window over a mirror."""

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
        self._mirror_told: dict[tuple[str, str], str] = {}  # (mirror, recording or "") -> the failure last told
        self._mirror_timer = QTimer(self, singleShot=True, interval=CHANGED_DELAY_MS, timeout=self._mirror_run)
        self._mirror_every = QTimer(self, interval=FULL_PASS_MS, timeout=lambda: self.mirror_now())
        self.details.mirror_of = self.model.mirror_states
        self.details.open_folder = lambda folder: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self._mirror_configure()
        if self.library.read_only:
            self._lock_read_only()
            return
        self.model.recordings_changed.connect(self._mirror_changed)
        self._mirror_every.start()
        QTimer.singleShot(4000, lambda: self.mirror_now())

    def _mirror_configure(self):
        cfg, _ = settings.load()
        self.model.mirrors = [] if self.library.read_only else mirror.configured(cfg)
        self.list.viewport().update()
        self.details.refresh()

    def mirror_now(self, announce: bool = False):
        """A pass over the whole library (at start, every few minutes, after Settings). Mirrors are read
        from settings each time, so one added with `echo-app mirror --add` is taken without a restart."""
        if not self.library.read_only:
            self._mirror_configure()
        self._mirror_full = True
        self._mirror_announce = self._mirror_announce or announce
        self._mirror_timer.start(0)

    def _mirror_changed(self, ids: list):
        if self.model.mirrors:
            self._mirror_ids.update(ids)
            self._mirror_timer.start()

    def _mirror_run(self):
        mirrors = list(self.model.mirrors)
        if not mirrors:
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

        def done(results: list[mirror.Result]):
            self._mirror_busy = False
            self.list.viewport().update()
            self.details.refresh()
            told = []
            for res in results:
                # Say each problem once, not on every pass that meets it again.
                problems = {("", res.error)} if res.error else set(res.failed.items())
                for rid in res.written:
                    self._mirror_told.pop((res.folder, rid), None)
                for rid, why in problems:
                    if self._mirror_told.get((res.folder, rid)) != why:
                        self._mirror_told[(res.folder, rid)] = why
                        rec = self.library.get(rid) if rid else None
                        told.append(res.summary() if not rid else
                                    f"Could not copy “{rec.meta.title if rec else rid}” to "
                                    f"{mirror.Mirror(res.folder, ()).label()}: {why}")
                if not res.error:
                    self._mirror_told.pop((res.folder, ""), None)
            if told:
                self.show_message(told[0] if len(told) == 1 else f"{told[0]} (and {len(told) - 1} more)")
            elif announce:
                self.show_message(" · ".join(r.summary() for r in results))

        def failed(msg: str):
            self._mirror_busy = False
            self.show_message(f"Mirror: {msg}")

        run_task(mirror.sync, self.library, mirrors, ids, on_done=done, on_error=failed)

    # ---- a mirror opened as the recordings folder ----
    def _lock_read_only(self):
        """Over a mirror nothing is made or changed: the recordings belong to the Echos that write it,
        whose next copy would undo an edit made here. fsutil refuses whatever this misses."""
        if not self.library.read_only:
            return
        for a in (self.a_record, self.a_pause, self.a_mark, self.a_mark_here, self.a_transcribe, self.a_cancel,
                  self.a_rename, self.a_delete, self.a_link, self.a_part_up, self.a_part_down):
            a.setEnabled(False)
        self.recorder_panel.setEnabled(False)
        self.player.title.setReadOnly(True)
        self.player.context.setReadOnly(True)
        self.player.notes.setReadOnly(True)
        self.player.tags.setEnabled(False)
        self.transcript.editor.setReadOnly(True)
        self.setAcceptDrops(False)
