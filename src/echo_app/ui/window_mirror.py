"""The window's part of mirrors: passes in the background, what the list and Details show, and the
read-only window over a mirror."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QToolButton

from .. import mirror, settings
from ..library import RECORDING
from . import theme
from .common import icon, run_task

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
        self.details.mirror_ticks = self.model.mirror_ticks
        self.details.set_ticked = lambda rec, m, on: self.set_mirror_ticked([rec], m, on)
        self.details.open_folder = lambda folder: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self._send_buttons: list[QToolButton] = []
        self.details.after_refresh = self._show_send_buttons
        self._mirror_configure()
        if self.library.read_only:
            self._lock_read_only()
            return
        self.model.recordings_changed.connect(self._mirror_changed)
        self._mirror_every.start()
        QTimer.singleShot(4000, lambda: self.mirror_now())

    # ---- the checkbox: which recordings go to a work mirror ----
    def _mirror_click(self, idx, pos) -> bool:
        """A click on a row's mirror checkbox ticks or unticks it; True when it was one."""
        from .library_view import ROLE_REC, ROW_REC

        if self.library.read_only or self.model.kind(idx.row()) != ROW_REC:
            return False
        rec = idx.data(ROLE_REC)
        if rec is None or rec.meta.state == RECORDING:
            return False
        ticks = self.model.mirror_ticks(rec)
        for (m, state, on), box in zip(ticks, self.delegate.mirror_boxes(self.list.visualRect(idx), len(ticks))):
            if box.adjusted(-3, -3, 3, 3).contains(pos):
                if state.kind != mirror.OFF and not on:
                    # A collection or a tag sends it; a tick would change nothing.
                    self.show_message(state.text)
                else:
                    self.set_mirror_ticked([rec], m, not on)
                return True
        return False

    # ---- the same switch over the transcript, next to the tags ----
    def _show_send_buttons(self):
        """One switch per work mirror in the recording's header: a cloud and the mirror's name, lit
        when the meeting goes there. The row's cloud does the same; this one says it in words."""
        from .library_view import _tick_icon

        rec = self.player.rec if self.player.linked is None else None
        if rec is not None:  # the list's copy: the player keeps the one it opened, and a move to
            rec = self.model._all.get(rec.id, rec)  # another folder changes what goes where
        ticks = self.model.mirror_ticks(rec) if rec is not None and rec.meta.state != RECORDING \
            and not self.library.read_only else []
        while len(self._send_buttons) < len(ticks):
            b = QToolButton()
            b.setObjectName("sendtoggle")
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda on, k=len(self._send_buttons): self._send_clicked(k, on))
            # After the date, before the tags: the first thing read about where the meeting goes.
            self.player.header_line.insertWidget(1 + len(self._send_buttons), b)
            self._send_buttons.append(b)
            self._style_send_button(b)
        for k, b in enumerate(self._send_buttons):
            b.setVisible(k < len(ticks))
            if k >= len(ticks):
                continue
            m, state, on = ticks[k]
            name, color, _alpha = _tick_icon(state, on)
            by_rule = state.kind != mirror.OFF and not on
            b.setChecked(state.kind != mirror.OFF)
            # The header sits on the light surface: the sidebar's foam reads there as the accent.
            b.setIcon(icon(name, {"foam": "accent", "on_deep_muted": "muted"}.get(color, color)))
            b.setText(m.label())
            b.setProperty("mirror", m.folder)
            if state.kind == mirror.OFF:
                tip = f"Not sent to {m.label()}. Click to send this meeting there."
            elif by_rule:
                tip = state.text + "\nIt goes because of its folder or a tag."
            else:
                tip = state.text + "\nClick to stop sending it (a copy already there stays)."
            b.setToolTip(tip)
            b.setAccessibleName(f"Send to {m.label()}")

    def _style_send_button(self, b: QToolButton):
        t = theme.current()
        b.setStyleSheet(f"""
            QToolButton#sendtoggle {{ border: 1px solid {t.line}; border-radius: 12px;
                padding: 2px 10px 2px 8px; background: transparent; color: {t.muted}; }}
            QToolButton#sendtoggle:hover {{ border-color: {t.accent}; }}
            QToolButton#sendtoggle:checked {{ background: {t.accent_soft}; border-color: {t.accent};
                color: {t.ink}; font-weight: 600; }}""")

    def _send_clicked(self, k: int, on: bool):
        rec = self.model._all.get(self.player.rec.id, self.player.rec) if self.player.rec is not None else None
        ticks = self.model.mirror_ticks(rec) if rec is not None else []
        if k >= len(ticks):
            return
        m, state, ticked = ticks[k]
        if state.kind != mirror.OFF and not ticked:
            self.show_message(state.text + " It goes because of its folder or a tag.")
            self._show_send_buttons()
            return
        self.set_mirror_ticked([rec], m, on)
        self._show_send_buttons()

    def set_mirror_ticked(self, recs, m: mirror.Mirror, on: bool):
        """Tick or untick recordings for a mirror; the copy follows within seconds."""
        changed = [r for r in recs if mirror.checked(r, m) != on]
        for r in changed:
            mirror.set_checked(r, m, on)
            self.model.reload(r.id)
        if not changed:
            return
        self._update_tags()
        if self.player.rec is not None and any(r.id == self.player.rec.id for r in changed):
            self.player.tags.set_tags(self.player.rec.meta.tags)
        self.details.refresh()
        self.list.viewport().update()
        if on:
            self._mirror_changed([r.id for r in changed])
        else:
            copied = [r for r in changed if (m.path / "recordings" / r.id).is_dir()]
            if copied:
                self.show_message(f"Unticked: the copy already in {m.label()} stays there (a mirror keeps "
                                  "everything it was given).")

    def _mirror_menu(self, menu, recs):
        """"Send to <mirror>" in a row's menu, for each mirror with a checkbox."""
        recs = [r for r in recs if r.meta.state != RECORDING]
        if not recs or self.library.read_only:
            return
        for m in self.model.tick_mirrors():
            on = all(mirror.checked(r, m) for r in recs)
            a = menu.addAction(icon("cloud-upload"), f"Send to {m.label()}")
            a.setCheckable(True)
            a.setChecked(on)
            a.triggered.connect(lambda checked, m=m, recs=recs: self.set_mirror_ticked(recs, m, checked))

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
