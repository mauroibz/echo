"""Ask in the window: a view beside the transcript that answers from the recordings in its scope.

The scope is the shown recording (or linked set) until the user widens it, with Add… or with Ask…
in the list's menu for several recordings or a collection's; a widened scope stays while the user
follows citations into its recordings. Each citation plays its recording from there.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QToolButton, QVBoxLayout, QWidget)

from echo_app import collections
from echo_app.library import fold_tag
from echo_app.ui import theme
from echo_app.ui.common import icon, run_task

from . import ask, config
from .reading import ReadingBrowser

VIEW_TITLE = "Ask"


def _when(created: str) -> str:
    try:
        return datetime.fromisoformat(created).strftime("%Y-%m-%d")
    except ValueError:
        return created[:10]


class AskView(QWidget):
    """Questions and answers about the recordings in scope, newest last, with a box to ask."""

    def __init__(self, library, show_recording, message=None):
        super().__init__()
        self.library = library
        self.show_recording = show_recording
        self.message = message or (lambda _t: None)
        self.subject: list = []  # the shown recording, or the shown set's parts
        self.subject_what = ""
        self.pinned: list | None = None  # a scope the user chose; kept while citations are followed
        self.pinned_what = ""
        self.turns: list[tuple[str, str, str]] = []  # question, answer as said, answer as shown
        self.busy = False
        self._generation = 0  # an answer that arrives after the scope changed is dropped
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 10)
        lay.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.scope_label = QLabel()
        self.scope_label.setFont(theme.display_font(0.85, QFont.Weight.Bold))
        self.scope_label.setWordWrap(True)
        theme.set_role(self.scope_label, dim=True)
        bar.addWidget(self.scope_label, 1)
        self.add_btn = self._button("Add…", "layers", "Ask about other recordings or collections too")
        self.add_btn.clicked.connect(self.choose_scope)
        bar.addWidget(self.add_btn)
        self.only_btn = self._button("Only this recording", "undo-2", "Ask about the shown recording alone")
        self.only_btn.clicked.connect(self.unpin)
        bar.addWidget(self.only_btn)
        self.clear_btn = self._button("Start over", "clear", "Forget this conversation")
        self.clear_btn.clicked.connect(self.clear)
        bar.addWidget(self.clear_btn)
        lay.addLayout(bar)
        self.text = ReadingBrowser()
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(self._open)
        self.text.setAccessibleName("Answers")
        lay.addWidget(self.text, 1)
        self.box = QLineEdit()
        self.box.setAccessibleName("Question")
        self.box.returnPressed.connect(self.ask)
        lay.addWidget(self.box)
        self.status = QLabel()
        self.status.setWordWrap(True)
        theme.set_role(self.status, dim=True)
        lay.addWidget(self.status)
        self._update()

    @staticmethod
    def _button(text: str, ic: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setIcon(icon(ic))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setToolTip(tip)
        return b

    # ---- scope ----
    def scope(self) -> list:
        return self.pinned if self.pinned is not None else self.subject

    def show_subject(self, rec, linked):
        if linked is not None:
            subject, what = list(linked[1]), f"this set ({len(linked[1])} recordings)"
        else:
            subject, what = ([rec] if rec is not None else []), "this recording"
        changed = [r.id for r in subject] != [r.id for r in self.subject]
        self.subject, self.subject_what = subject, what
        if changed and self.pinned is None:
            self._reset()  # a conversation belongs to what it asked about
        self._update()

    def set_scope(self, recs, what: str):
        """Ask about these recordings, until "Only this recording" or another scope."""
        self.pinned, self.pinned_what = list(recs), what
        self._reset()
        self._update()
        self.box.setFocus()

    def unpin(self):
        self.pinned = None
        self._reset()
        self._update()

    def choose_scope(self):
        picked = ScopeDialog.ask(self.library, {r.id for r in self.scope()}, self)
        if picked is not None:
            recs, what = picked
            if recs:
                self.set_scope(recs, what)

    # ---- conversation ----
    def clear(self):
        self._reset()
        self._update()

    def _reset(self):
        self.turns = []
        self._generation += 1
        if self.busy:
            self.busy = False
            self.box.setEnabled(True)
        self.status.setText("")

    def ask(self):
        q = self.box.text().strip()
        recs = ask.transcribed(self.scope())
        if not q or self.busy or not recs:
            return
        self.busy = True
        self.box.setEnabled(False)
        self.status.setText(f"Reading {self._count(recs)}…")
        history = [(t[0], t[1]) for t in self.turns]
        gen = self._generation

        def done(answer: ask.Answer):
            if gen != self._generation:
                return
            self.turns.append((q, answer.text, ask.linked(answer.text, answer.sources)))
            self._finish(ask.sent_note(answer) or f"From {config.host(config.load().llm_url) or 'the server'}.")
            self.box.clear()

        def failed(msg):
            if gen != self._generation:
                return
            self._finish(f"No answer: {msg}")

        run_task(lambda: ask.ask(recs, q, history), on_done=done, on_error=failed)

    def _finish(self, note: str):
        self.busy = False
        self.box.setEnabled(True)
        self.box.setFocus()
        self._update()
        self.status.setText(note)

    @staticmethod
    def _count(recs) -> str:
        return f"“{recs[0].meta.title}”" if len(recs) == 1 else f"{len(recs)} recordings"

    def _update(self):
        scope = self.scope()
        ready = ask.transcribed(scope)
        pinned = self.pinned is not None
        what = self.pinned_what if pinned else self.subject_what
        if not scope:
            self.scope_label.setText("")
        else:
            missing = len({r.id for r in scope}) - len(ready)
            label = f"Asking {what}"
            if missing and len(scope) > 1:
                label += f" · {missing} not transcribed, left out"
            self.scope_label.setText(label)
            self.scope_label.setToolTip("\n".join(f"{_when(r.meta.created)}  {r.meta.title}" for r in ready))
        self.only_btn.setVisible(pinned and bool(self.subject))
        self.add_btn.setVisible(bool(scope) or pinned)
        self.clear_btn.setVisible(bool(self.turns))
        self.box.setVisible(bool(ready))
        self.box.setPlaceholderText("Ask about this recording…" if len(ready) == 1
                                    else f"Ask about these {len(ready)} recordings…")
        if self.turns:
            # Each question as a small heading over its answer, newest at the bottom.
            self.text.show_markdown("\n\n".join(f"### {q}\n\n{shown}" for q, _said, shown in self.turns))
            bar = self.text.verticalScrollBar()
            bar.setValue(bar.maximum())
        elif not scope:
            self.text.show_placeholder("")
        elif not ready:
            self.text.show_placeholder("Transcribe this recording to ask about it.")
        else:
            self.text.show_placeholder("Answers come only from what was said, with the time of each place. "
                                       "When it was not said, Echo says so and shows what comes closest.")

    def _open(self, url: QUrl):
        target = ask.parse_link(url.toString())
        if target is not None and self.library.get(target[0]) is not None:
            if self.pinned is None and len(self.subject) > 1:
                # Inside a set the shown subject changes to the part: keep the set in scope.
                self.pinned, self.pinned_what = self.subject, self.subject_what
            self.show_recording(*target)


class ScopeDialog(QDialog):
    """Recordings and collections to ask about, with a filter; the ones in scope come checked."""

    def __init__(self, library, chosen: set[str], parent=None):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle("Ask about")
        self.resize(520, 560)
        lay = QVBoxLayout(self)
        hint = QLabel("Check the recordings, or whole collections, to ask about together.")
        hint.setWordWrap(True)
        theme.set_role(hint, dim=True)
        lay.addWidget(hint)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by title, date or collection")
        self.filter.setAccessibleName("Filter")
        self.filter.textChanged.connect(self._filter)
        lay.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setAccessibleName("Recordings and collections")
        lay.addWidget(self.list, 1)
        recs = [r for r in self.library.all() if ask.has_transcript(r)]
        for c in collections.group(recs):
            n = len(c.recordings)
            it = QListWidgetItem(icon("folder"), f"{c.name} · collection, {n} recording{'s' if n != 1 else ''}")
            it.setData(Qt.ItemDataRole.UserRole, ("collection", c.name))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(it)
        for r in sorted(recs, key=lambda r: r.meta.created, reverse=True):
            where = f" · {r.meta.collection}" if r.meta.collection else ""
            it = QListWidgetItem(f"{r.meta.title}  ({_when(r.meta.created)}{where})")
            it.setData(Qt.ItemDataRole.UserRole, ("rec", r.id))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if r.id in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.itemChanged.connect(self._count)
        self.count = QLabel()
        theme.set_role(self.count, dim=True)
        lay.addWidget(self.count)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Ask about these")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.filter.setFocus()
        self._count()

    def _filter(self, text: str):
        words = fold_tag(text).split()
        for i in range(self.list.count()):
            it = self.list.item(i)
            self.list.setRowHidden(i, not all(w in fold_tag(it.text()) for w in words))

    def checked(self) -> tuple[list, str]:
        """(the recordings, oldest first, and how to name them)."""
        ids: dict[str, None] = {}
        names = []
        loose = 0
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() != Qt.CheckState.Checked:
                continue
            kind, key = it.data(Qt.ItemDataRole.UserRole)
            if kind == "collection":
                c = collections.get(self.library, key)
                if c is not None:
                    names.append(c.name)
                    ids.update(dict.fromkeys(r.id for r in c.recordings if ask.has_transcript(r)))
            else:
                ids[key] = None
                loose += 1
        recs = sorted((r for r in (self.library.get(i) for i in ids) if r is not None),
                      key=lambda r: r.meta.created)
        if len(names) == 1 and not loose:
            what = f"“{names[0]}”"
        elif len(recs) == 1:
            what = f"“{recs[0].meta.title}”"
        else:
            what = f"{len(recs)} recordings"
        return recs, what

    def _count(self, *_):
        recs, _what = self.checked()
        self.count.setText(f"{len(recs)} recording{'s' if len(recs) != 1 else ''} checked")
        self.ok.setEnabled(bool(recs))

    @classmethod
    def ask(cls, library, chosen: set[str], parent=None) -> tuple[list, str] | None:
        d = cls(library, chosen, parent)
        return d.checked() if d.exec() == QDialog.DialogCode.Accepted else None
