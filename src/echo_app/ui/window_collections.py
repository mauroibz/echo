"""Folders (collections) in the window: opening one, filing recordings, nesting folders, sending a
folder to a work mirror, and asking where a dropped batch goes."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox

from .. import bundle, carry, collections, extensions, importer, mirror, settings
from .collections import CollectionDialog, IconPicker
from .common import icon

ASK_FROM = 2  # files coming in at once before Echo asks about a collection: one file is the day to day


class CollectionsMixin:
    """MainWindow's collections: the bar above the list, the list's scope, Move to collection, a
    collection's own menu (bundle, rename, dissolve), and the question on a batch import."""

    def open_collection(self, name: str | None):
        """Show a collection's recordings in the list, or with None the day-to-day ones."""
        if self.search.text():
            self.search.clear()  # a search looks everywhere: opening a place ends it
            self.model.set_filter(None)
        self.model.set_collection(name)
        self.collection_bar.set_open(self.model.collection())
        self.list.setAccessibleName(self.model.collection() or "Recordings")
        self._update_empty()
        if not self.list.currentIndex().isValid() and self.model.first_row() >= 0:
            self.list.setCurrentIndex(self.model.index(self.model.first_row()))

    def _update_collections(self):
        """Called with every refresh: the bar's rows and counts, and back to the day to day when
        the open collection lost its last recording."""
        items = self.model.collections()
        self.collection_bar.set_items(self.model.daily(), items, self._folder_sent_to)
        if self.model._collection and self.model.collection() is None:
            self.open_collection(None)

    def _scope_to(self, key: str):
        """Before selecting a recording from elsewhere (a search result opened, an extension's
        page): open the place it is filed in."""
        if self.search.text():
            return  # a search shows every place at once
        # Also when its row is there: the recording being made shows everywhere, and once it stops
        # it is only where it was filed.
        where = self.model.collection_of(key)
        if where != self.model.collection():
            self.model.set_collection(where)
            self.collection_bar.set_open(self.model.collection())

    def _extension_actions(self, menu: QMenu, recs, what: str):
        """What extensions do with several recordings at once (Studio's Ask), in their menu."""
        if not recs:
            return
        for text, ic, fn in extensions.gather("selection_actions", recs, what):
            menu.addAction(icon(ic), text, fn)

    # ---- filing ----
    def _selected_recordings(self):
        try:
            return bundle.expand(self.library, self._selected_keys())
        except KeyError:
            return []

    def _collection_menu(self, menu: QMenu):
        """"Move to folder" for the selection: each folder, indented under the one it is in, a new
        one, and out of them."""
        recs = self._selected_recordings()
        if not recs:
            return
        here = {collections.clean(r.meta.collection) for r in recs}
        m = menu.addMenu(icon("folder"), "Move to folder")
        for c in self.model.collections():
            a = m.addAction("      " * c.depth + c.leaf, lambda n=c.name: self.file_selected(n))
            a.setIcon(icon(*(collections.icon_parts(c.icon)[0] or "folder",
                             collections.icon_parts(c.icon)[1] or "ink")))
            a.setEnabled(here != {c.name})
        if self.model.collections():
            m.addSeparator()
        m.addAction(icon("folder-plus"), "New folder…", self.file_selected_new)
        if here != {""}:
            m.addSeparator()
            m.addAction("Back to Recordings", lambda: self.file_selected(""))

    def _ask_folder_name(self, title: str, inside: str = "", text: str = "") -> str:
        """A folder's name from the user ("" when cancelled); a "/" in it makes folders inside folders."""
        where = f"Inside “{inside}”. " if inside else ""
        name, ok = QInputDialog.getText(self, title, f"{where}Name (Agency/Acme makes a folder inside another):",
                                        text=text)
        return collections.join(inside, name) if ok and collections.clean(name) else ""

    def file_selected_new(self):
        here = self.model.collection() or ""
        name = self._ask_folder_name("New folder", here)
        if name:
            self.file_selected(name)

    def new_folder(self, inside: str = ""):
        """A folder with nothing in it yet, to drag recordings to."""
        name = self._ask_folder_name("New folder", inside)
        if not name:
            return
        name = collections.make(self.library, name)
        self.model.forget_collections()
        self._update_collections()
        self.show_message(f"Made “{name}”. Drag recordings onto it, or use Move to folder.")

    def file_selected(self, name: str):
        self.file_recordings(self._selected_recordings(), name)

    def file_recordings(self, recs, name: str):
        """Move recordings into a collection ("": back to the day-to-day list) and say so."""
        name = collections.spelling(self.library, name)
        n = collections.file(recs, name)
        if not n:
            return
        row = self.list.currentIndex().row()
        self.model.refresh()
        self._update_collections()
        nearest = self.model.nearest_row(min(max(row, 0), self.model.rowCount() - 1))
        if nearest >= 0 and not self.list.currentIndex().isValid():
            self.list.setCurrentIndex(self.model.index(nearest))
        what = f"“{recs[0].meta.title}”" if n == 1 and len(recs) == 1 else f"{n} recordings"
        self.show_message(f"Moved {what} to “{name}”." if name else f"Moved {what} back to Recordings.")
        self._mirror_changed([r.id for r in recs])  # a folder may send them to a mirror

    def _dropped_on_collection(self, name, ids: list):
        try:
            recs = bundle.expand(self.library, ids)
        except KeyError:
            return
        self.file_recordings(recs, name or "")

    def _folder_dropped(self, where, dragged: str):
        """A folder dragged onto another goes inside it; onto Recordings, to the top."""
        self._move_folder(dragged, collections.join(where or "", collections.leaf(dragged)))

    def _move_folder(self, old: str, new: str) -> bool:
        """Rename or move a folder with everything in it; where new recordings go, which folder is
        open and the mirrors that chose it follow."""
        new = collections.clean(new)
        if not new or new == old:
            return False
        if collections.within(new, old) and not collections.same(new, old):
            self.show_message("A folder cannot go inside itself.")
            return False
        was_open = self.model.collection()
        dest = self.recorder_panel.destination()
        target = new if collections.same(old, new) else collections.spelling(self.library, new)
        collections.rename(self.library, old, new)
        cfg, _ = settings.load()
        if mirror.rename_folder(cfg, old, target):
            settings.save(cfg)
            self._mirror_configure()

        def moved(name):
            rest = collections.parts(name)[len(collections.parts(old)):]
            return collections.join(target, collections.SEP.join(rest))

        if dest and collections.within(dest, old):
            self.recorder_panel.set_destination(moved(dest))  # new recordings follow the folder
        self.model.forget_collections()
        self.model.refresh()
        if was_open is not None and collections.within(was_open, old):
            self.model.set_collection(moved(was_open))
        self._update_collections()
        self.collection_bar.set_open(self.model.collection())
        self.mirror_now()
        return True

    # ---- sending a folder to a work mirror ----
    def _folder_sent_to(self, name: str) -> str:
        """The mirrors (with a cloud on each row) a folder goes to, by its own choice or a parent's."""
        return ", ".join(m.label() for m in self.model.tick_mirrors() if mirror.sends_folder(m, name))

    def set_folder_sent(self, name: str, m: mirror.Mirror, on: bool):
        cfg, _ = settings.load()
        if not mirror.set_folder_sent(cfg, m, name, on):
            return
        settings.save(cfg)
        self._mirror_configure()
        self._update_collections()
        c = collections.get(self.library, name)
        n = len(c.recordings) if c is not None else 0
        if on:
            self.show_message(f"“{name}” and the folders inside it go to {m.label()}: {n} recording"
                              f"{'s' if n != 1 else ''} now, and whatever you file there later.")
            self.mirror_now()
        else:
            self.show_message(f"“{name}” no longer goes to {m.label()}. What was copied stays there; "
                              "recordings switched on one by one still go.")

    # ---- a folder's own menu ----
    def _collection_context(self, name, pos):
        if name is None:  # the Recordings row
            m = QMenu(self)
            m.addAction(icon("folder-plus"), "New folder…", lambda: self.new_folder(""))
            m.exec(pos)
            return
        c = collections.get(self.library, name)
        if c is None:
            return
        m = QMenu(self)
        here = collections.same(self.recorder_panel.destination(), name)
        a = m.addAction(icon("mic"), "File new recordings here", lambda: self.recorder_panel.set_destination(
            "" if here else name))
        a.setCheckable(True)
        a.setChecked(here)
        if not self.library.read_only:
            for mm in self.model.tick_mirrors():
                by = mirror.sends_folder(mm, c.name)
                inherited = bool(by) and not collections.same(by, c.name)
                a = m.addAction(icon("cloud-upload"), f"Send to {mm.label()}" + (f" (with “{by}”)" if inherited else ""))
                a.setCheckable(True)
                a.setChecked(bool(by))
                a.setEnabled(not inherited)
                a.triggered.connect(lambda on, mm=mm: self.set_folder_sent(c.name, mm, on))
        m.addSeparator()
        m.addAction(icon("share"), "Bundle…", lambda: self.bundle_collection(name))
        self._extension_actions(m, sorted(c.recordings, key=lambda r: r.meta.created), f"“{c.name}”")
        m.addAction(icon("folder-plus"), "New folder inside…", lambda: self.new_folder(c.name))
        m.addAction(icon("rename"), "Rename or move…", lambda: self.rename_collection(name))
        m.addAction("Icon…", lambda: self.pick_collection_icon(name))
        m.addSeparator()
        up = collections.parent(c.name)
        m.addAction(icon("unlink"), f"Remove folder (contents to “{up}”)…" if up else "Remove folder…",
                    lambda: self.dissolve_collection(name))
        m.exec(pos)

    # ---- icons ----
    def pick_icon(self):
        """A symbol before the title of each selected recording, to find it in the list."""
        recs = self._selected_recordings()
        if not recs:
            return
        what = f"“{recs[0].meta.title}”" if len(recs) == 1 else f"{len(recs)} recordings"
        chosen = IconPicker.ask(what, recs[0].meta.icon if len(recs) == 1 else "", self)
        if chosen is None:
            return
        for rec in recs:
            if rec.meta.icon != chosen:
                rec.update(icon=chosen)
                self.model.reload(rec.id)

    def pick_collection_icon(self, name: str):
        c = collections.get(self.library, name)
        if c is None:
            return
        chosen = IconPicker.ask(f"“{c.name}”", c.icon, self)
        if chosen is None or chosen == c.icon:
            return
        collections.set_icon(self.library, c.name, chosen)
        self.model.forget_collections()
        self._update_collections()
        self.recorder_panel.update_destination()

    def bundle_collection(self, name: str):
        c = collections.get(self.library, name)
        if c is not None:
            self.transcript.save()
            self.bundle_recordings(sorted(c.recordings, key=lambda r: r.meta.created), f"“{c.name}”", c.name)

    def rename_collection(self, name: str):
        new, ok = QInputDialog.getText(self, "Rename or move folder",
                                       "Name, with the folders it is in (Agency/Acme moves Acme into Agency):",
                                       text=name)
        if ok:
            self._move_folder(name, new)

    def dissolve_collection(self, name: str):
        c = collections.get(self.library, name)
        if c is None:
            return
        n = len(c.recordings)
        up = collections.parent(c.name)
        where = f"“{up}”" if up else "your day-to-day list"
        r = QMessageBox.question(self, "Remove folder",
                                 f"Remove “{c.name}”? Its {n} recording{'s' if n != 1 else ''} and the folders "
                                 f"inside it move to {where}.\nNothing is deleted.")
        if r != QMessageBox.StandardButton.Yes:
            return
        dest = self.recorder_panel.destination()
        collections.dissolve(self.library, c.name)
        cfg, _ = settings.load()
        changed = False
        for mm in mirror.configured(cfg):  # a mirror that chose it does not take its parent instead
            if any(collections.same(x, c.name) for x in mm.collections):
                changed = mirror.set_folder_sent(cfg, mm, c.name, False) or changed
        if mirror.rename_folder(cfg, c.name, up) or changed:
            settings.save(cfg)
            self._mirror_configure()
        if dest and collections.within(dest, c.name):
            rest = collections.parts(dest)[len(collections.parts(c.name)):]
            self.recorder_panel.set_destination(collections.join(up, collections.SEP.join(rest)))
        self.model.forget_collections()
        self.model.refresh()
        if self.model._collection and self.model.collection() is None:
            self.open_collection(up or None)
        self._update_collections()
        self.collection_bar.set_open(self.model.collection())

    # ---- importing a batch ----
    def import_asking(self, paths: list[Path]):
        """Import files dropped or chosen: into the open collection; else, for several, into the
        collection the user names (or the day-to-day list); one file goes to the list unasked."""
        if not paths:
            return
        here = self.model.collection()
        if here is not None or carry.looks_carried(paths):
            self.import_paths(paths, here or "")
            return
        files = importer.expand(paths)
        if len(files) < ASK_FROM:
            self.import_paths(paths)
            return
        folders = [p for p in paths if p.is_dir()]
        dlg = CollectionDialog(len(files), [c.name for c in self.model.collections()],
                               folders[0].name if len(folders) == 1 and len(paths) == 1 else "", self)
        if dlg.exec():
            self.import_paths(paths, collections.spelling(self.library, dlg.name) if dlg.name else "")
