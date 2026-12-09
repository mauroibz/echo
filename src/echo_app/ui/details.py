"""Details: what belongs to the selected recording but need not be on screen all the time."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from .. import export
from ..library import RECORDING
from ..mirror import OFF
from . import theme
from .common import icon


class DetailsPanel(QScrollArea):
    """A card at the right of the transcript: notes, markers, the context line, the file, the
    statistics and how the transcript was made. The widgets are the player's and the
    transcript's own; this panel only places them under headings and hides empty sections."""

    seek_requested = Signal(float)
    WIDTH = 300

    def __init__(self, player, transcript, parent=None):
        super().__init__(parent)
        self.player = player
        self.transcript = transcript
        self.setObjectName("details")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The width is a maximum, so opening and closing can slide it (motion.slide_width).
        self.setMaximumWidth(self.WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        body = QWidget()
        body.setObjectName("detailsbody")
        self.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(22, 20, 20, 20)
        lay.setSpacing(18)
        title = QLabel("Details")
        title.setFont(theme.display_font(1.1, QFont.Weight.ExtraBold))
        lay.addWidget(title)
        self.markers = QWidget()
        self._marker_layout = QVBoxLayout(self.markers)
        self._marker_layout.setContentsMargins(0, 0, 0, 0)
        self._marker_layout.setSpacing(2)
        self._marker_sig = None
        # Where the recording stands in the mirror; the window sets these when it has one.
        self.mirror_of = None  # Recording -> [mirror.State], one per mirror that takes it
        self.mirror_ticks = None  # Recording -> [(Mirror, State, ticked)], one per mirror with a checkbox
        self.set_ticked = None  # (Recording, Mirror, bool) -> None
        self.open_folder = None  # Path -> None
        self.after_refresh = None  # () -> None: the window's own pieces that follow the recording shown
        self.mirror = QWidget()
        ml = QVBoxLayout(self.mirror)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(4)
        self.mirror_boxes = QWidget()
        self._box_layout = QVBoxLayout(self.mirror_boxes)
        self._box_layout.setContentsMargins(0, 0, 0, 0)
        self._box_layout.setSpacing(2)
        self._boxes: list[QCheckBox] = []
        self._ticks: list = []
        ml.addWidget(self.mirror_boxes)
        self.mirror_text = QLabel()
        self.mirror_text.setWordWrap(True)
        self.mirror_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ml.addWidget(self.mirror_text)
        self.mirror_open = QPushButton("Show in the folder")
        self.mirror_open.setObjectName("markerrow")
        self.mirror_open.setFlat(True)
        self.mirror_open.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mirror_open.clicked.connect(self._open_mirror)
        ml.addWidget(self.mirror_open)
        self._mirror_folder = None
        for w in (player.file_info, player.stats, transcript.status):
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        theme.set_role(transcript.status, dim=False)
        transcript.status.setFont(player.stats.font())
        transcript.status.setStyleSheet("font-weight: 400;")  # it was a bold caption over the text
        player.notes.set_rest_lines(5)
        self.sections: list[tuple[QWidget, QWidget, bool]] = []  # section, content, hide when it has no text
        for head, w, textual in (("Notes", player.notes, False), ("Markers", self.markers, False),
                                 ("Context for transcription", player.context, False),
                                 ("Transcript", transcript.status, True), ("Mirrors", self.mirror, False),
                                 ("File", player.file_info, True),
                                 ("Statistics", player.stats, True)):
            sec = QWidget()
            sl = QVBoxLayout(sec)
            sl.setContentsMargins(0, 0, 0, 0)
            sl.setSpacing(6)
            label = QLabel(head.upper())
            label.setFont(theme.display_font(0.76, QFont.Weight.ExtraBold))
            theme.set_role(label, eyebrow=True)
            sl.addWidget(label)
            sl.addWidget(w)
            lay.addWidget(sec)
            self.sections.append((sec, w, textual))
        lay.addStretch(1)

    def sizeHint(self) -> QSize:
        return QSize(self.maximumWidth(), super().sizeHint().height())

    def refresh(self):
        """Follow what the player shows: its markers, and which sections have anything."""
        self._show_markers(self.player.wave.markers if self.player.wave.isEnabled() else [])
        self._show_mirror()
        if self.after_refresh is not None:
            self.after_refresh()
        tp = self.transcript
        for sec, w, textual in self.sections:
            empty = textual and not w.text().strip()
            if w is tp.status and tp.stack.currentWidget() is not tp.page:
                empty = True  # the status of a transcript that is not shown: none yet, or one being made
            sec.setVisible(not w.isHidden() and not empty and (self.player.rec is not None
                                                               or self.player.linked is not None))

    def _show_mirror(self):
        rec = self.player.rec if self.player.linked is None else None
        states = self.mirror_of(rec) if self.mirror_of is not None and rec is not None else []
        ticks = self.mirror_ticks(rec) if self.mirror_ticks is not None and rec is not None \
            and rec.meta.state != RECORDING else []
        self._show_ticks(rec, ticks)
        self.mirror.setHidden(not states and not ticks)
        self.mirror_text.setText("\n".join(s.text for s in states))
        # The button opens the first copy there is (several mirrors: the first one in Settings).
        self._mirror_folder = next((s.folder for s in states if s.folder is not None and s.folder.is_dir()), None)
        self.mirror_open.setVisible(self._mirror_folder is not None and self.open_folder is not None)

    def _show_ticks(self, rec, ticks):
        """A checkbox per mirror that takes the recordings you tick: "Send to Trabajo"."""
        while len(self._boxes) < len(ticks):
            box = QCheckBox()
            box.setIcon(icon("cloud-upload", "foam"))
            box.setCursor(Qt.CursorShape.PointingHandCursor)
            box.clicked.connect(lambda on, k=len(self._boxes): self._tick(k, on))
            self._box_layout.addWidget(box)
            self._boxes.append(box)
        self._ticks = [(rec, m) for m, _state, _on in ticks]
        for k, box in enumerate(self._boxes):
            box.setVisible(k < len(ticks))
            if k < len(ticks):
                m, state, on = ticks[k]
                box.setText(f"Send to {m.label()}")
                # A collection or a tag sends it already: shown ticked, nothing to change by hand.
                box.setChecked(on or state.kind != OFF)
                box.setEnabled(on or state.kind == OFF)
        self.mirror_boxes.setVisible(bool(ticks))

    def _tick(self, k: int, on: bool):
        if self.set_ticked is not None and k < len(self._ticks):
            rec, m = self._ticks[k]
            self.set_ticked(rec, m, on)

    def _open_mirror(self):
        if self._mirror_folder is not None and self.open_folder is not None:
            self.open_folder(self._mirror_folder)

    def _show_markers(self, markers: list[dict]):
        sig = [(m.get("at"), m.get("note")) for m in markers]
        if sig == self._marker_sig:
            return
        self._marker_sig = sig
        while self._marker_layout.count():
            item = self._marker_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not markers:
            hint = QLabel("None. Press M while recording, or Ctrl+M while playing.")
            hint.setWordWrap(True)
            theme.set_role(hint, dim=True)
            self._marker_layout.addWidget(hint)
            return
        for m in markers:
            b = QPushButton()
            b.setObjectName("markerrow")
            b.setFlat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            at = float(m.get("at") or 0)
            note = m.get("note") or "Marker"
            b.setText(f"{export.stamp(at)}   {note}")
            b.setToolTip("Play from here")
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _c=False, t=at: self.seek_requested.emit(t))
            self._marker_layout.addWidget(b)
