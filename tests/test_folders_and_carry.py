"""Folders inside folders, sending a folder or a meeting to a work mirror with one switch, and carrying a
recording to another computer's Echo by hand (a folder or a .zip) without losing anything."""

import json
import shutil
import zipfile

import pytest
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox

from echo_app import carry, cli, collections, importer, mirror, settings
from echo_app.library import Library
from test_ui import lib, pump, qapp, wait_until, wav, window  # noqa: F401 - fixtures
from test_vault import _rec


def _tree(lib):
    return [(c.name, len(c.recordings), c.own) for c in collections.all_of(lib)]


# ---- folders inside folders ----------------------------------------------------------------------

def test_names_are_paths():
    assert collections.clean("  Agency /  Acme   Corp/ / Sales ") == "Agency/Acme Corp/Sales"
    assert collections.parent("Agency/Acme") == "Agency" and collections.parent("Agency") == ""
    assert collections.leaf("Agency/Acme") == "Acme"
    assert collections.within("agency/ACME/sales", "Agency/Acme") and collections.within("Agency", "agency")
    assert not collections.within("Agency/Acme2", "Agency/Acme") and not collections.within("", "Agency")


def test_a_tree_of_folders(tmp_path):
    library = Library(tmp_path / "data")
    a, b, c, d = (_rec(library, t) for t in ("Uno", "Dos", "Tres", "Cuatro"))
    collections.file([a], "Acme/Sales")
    collections.file([b], "Agency/Acme/Sales")
    collections.file([c], "Agency/Internal")
    collections.file([d], "agency")  # spelled as the folder there is
    assert _tree(library) == [("Acme", 1, 0), ("Acme/Sales", 1, 1), ("Agency", 3, 1), ("Agency/Acme", 1, 0),
                              ("Agency/Acme/Sales", 1, 1), ("Agency/Internal", 1, 1)]
    assert collections.spelling(library, "AGENCY/acme/New") == "Agency/Acme/New"
    # Moving a folder takes what is inside it; it cannot go inside itself.
    assert collections.move(library, "Acme", "Agency") == 1
    assert library.get(a.id).meta.collection == "Agency/Acme/Sales"
    assert collections.move(library, "Agency", "Agency/Acme") == 0
    assert collections.rename(library, "Agency/Acme", "Clients/Acme") == 2
    assert _tree(library)[:3] == [("Agency", 2, 1), ("Agency/Internal", 1, 1), ("Clients", 2, 0)]
    # Removing a folder lifts what was in it one level; nothing is deleted.
    assert collections.dissolve(library, "Clients") == 2
    assert library.get(b.id).meta.collection == "Acme/Sales"
    assert collections.dissolve(library, "Agency") == 2
    assert library.get(d.id).meta.collection == "" and library.get(c.id).meta.collection == "Internal"
    assert len(library.all()) == 4


def test_an_empty_folder_and_icons_follow_a_move(tmp_path):
    library = Library(tmp_path / "data")
    rec = _rec(library)
    assert collections.make(library, "Agency/Acme") == "Agency/Acme"
    assert _tree(library) == [("Agency", 0, 0), ("Agency/Acme", 0, 0)]
    collections.set_icon(library, "Agency/Acme", "hospital:coral")
    collections.file([rec], "Agency/Acme")
    collections.rename(library, "Agency", "Studio")
    assert collections.icons(library) == {"studio/acme": "hospital:coral"}
    assert collections.made(library) == ["Studio/Acme"]
    collections.dissolve(library, "Studio/Acme")
    assert collections.made(library) == [] and library.get(rec.id).meta.collection == "Studio"


def test_a_mirror_takes_the_folders_inside_a_chosen_one(tmp_path):
    rec = _rec(Library(tmp_path / "data"))
    work = mirror.Mirror("/w", (), "Trabajo", check="trabajo", collections=("Agency",))
    rec.update(collection="agency/Acme")
    assert mirror.matching_tag(rec, work) == "collection:agency/Acme"
    assert mirror.sends_folder(work, "Agency/Acme/Sales") == "Agency" and mirror.sends_folder(work, "Acme") == ""
    cfg = settings.Settings(mirrors=[{"name": "Trabajo", "folder": "/w", "everything": False, "check": "trabajo",
                                      "collections": ["Agency"], "tags": []}])
    assert mirror.set_folder_sent(cfg, mirror.configured(cfg)[0], "Clients/Acme", True)
    assert mirror.rename_folder(cfg, "Clients", "Agency/Clients")
    assert mirror.configured(cfg)[0].collections == ("Agency", "Agency/Clients/Acme")


def test_the_sidebar_nests_folders_and_moves_them(window, lib, monkeypatch):
    a, b = _rec(lib, "Uno"), _rec(lib, "Dos")
    collections.file([a], "Agency/Acme")
    collections.file([b], "Agency/Internal")
    window._refresh()
    rows = window.collection_bar.rows
    assert [(r.name, r.title(), r.depth()) for r in rows] == [
        (None, "Recordings", 0), ("Agency", "Agency", 0), ("Agency/Acme", "Acme", 1),
        ("Agency/Internal", "Internal", 1)]
    assert rows[1].badge() == "2"
    window.open_collection("Agency")  # a folder shows what is in the folders inside it, saying where
    assert {window.model.recording(r).meta.title for r in range(window.model.rowCount())
            if window.model.recording(r)} == {"Uno", "Dos"}
    assert window.model.subfolder_of(lib.get(a.id)) == "Acme"
    # A folder dragged onto Recordings goes to the top; onto another folder, inside it.
    window._folder_dropped(None, "Agency/Acme")
    assert lib.get(a.id).meta.collection == "Acme"
    window._folder_dropped("Agency/Internal", "Acme")
    assert lib.get(a.id).meta.collection == "Agency/Internal/Acme"
    assert not window.collection_bar.rows[1]._takes_folder("Agency")  # not inside itself
    # Rename or move from the menu; the open folder follows.
    window.open_collection("Agency/Internal")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Studio/Internal", True))
    window.rename_collection("Agency/Internal")
    assert window.model.collection() == "Studio/Internal"
    assert lib.get(a.id).meta.collection == "Studio/Internal/Acme"
    # New folders: an empty one from the menu, one inside the open folder for the selection.
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Clients/Acme", True))
    window.new_folder("")
    assert any(r.name == "Clients/Acme" for r in window.collection_bar.rows)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.dissolve_collection("Studio")
    assert lib.get(a.id).meta.collection == "Internal/Acme" and lib.get(b.id).meta.collection == "Internal"


def test_one_switch_sends_a_meeting_or_a_folder(window, lib, tmp_path, monkeypatch):
    dest = tmp_path / "work"
    dest.mkdir()
    cfg = settings.load()[0]
    cfg.mirrors = [{"name": "Trabajo", "folder": str(dest), "everything": False, "check": "trabajo"}]
    settings.save(cfg)
    window._mirror_configure()
    rec = _rec(lib)
    window._refresh()
    window._select(rec.id)
    pump(100)
    (b,) = [b for b in window._send_buttons if b.isVisibleTo(window)]
    assert b.text() == "Trabajo" and not b.isChecked() and "Click to send" in b.toolTip()
    b.click()
    assert "trabajo" in lib.get(rec.id).meta.tags and b.isChecked()
    b.click()
    assert "trabajo" not in lib.get(rec.id).meta.tags
    # A whole folder, from its menu: everything in it and in the folders inside it.
    collections.file([rec], "Agency/Acme")
    window._refresh()
    window.set_folder_sent("Agency", window.model.mirrors[0], True)
    assert mirror.configured(settings.load()[0])[0].collections == ("Agency",)
    assert window.collection_bar.row("Agency/Acme").sent == "Trabajo"
    window._select(rec.id)
    pump(50)
    assert b.isChecked() and "folder" in b.toolTip()
    assert wait_until(lambda: (dest / "recordings" / rec.id / "metadata.json").is_file(), 10)
    # Renaming the folder keeps it going.
    window._move_folder("Agency", "Studio")
    assert mirror.configured(settings.load()[0])[0].collections == ("Studio",)
    # Each folder's menu has the switch; a folder inside a sent one shows it on, from its parent.
    shown = {}

    class Menu(QMenu):
        def exec(self, *_a):
            shown.update({x.text(): (x.isChecked(), x.isEnabled()) for x in self.actions() if x.text()})

    monkeypatch.setattr("echo_app.ui.window_collections.QMenu", Menu)
    window._collection_context("Studio/Acme", None)
    assert shown["Send to Trabajo (with “Studio”)"] == (True, False)
    shown.clear()
    window._collection_context("Studio", None)
    assert shown["Send to Trabajo"] == (True, True) and "New folder inside…" in shown


# ---- carrying a recording by hand ----------------------------------------------------------------

def _transcribed(library, title="Charla"):
    rec = _rec(library, title)
    rec.set_tags(["cliente"])
    rec.update(collection="Agency/Acme", notes="Notas a mano.", speakers={"0": "Ana"})
    rec.save_edited("Hola, soy Ana. Texto corregido.")
    rec.set_markers([{"at": 3.0, "note": "precio"}])
    return library.get(rec.id)


def test_copy_out_and_take_in_keeps_everything(tmp_path):
    laptop, desktop = Library(tmp_path / "laptop"), Library(tmp_path / "desktop")
    rec = _transcribed(laptop)
    (rec.folder / "transcript.voices.json").write_text("{}")  # voiceprints stay home, as in a mirror
    out = tmp_path / "usb"
    out.mkdir()
    folder = carry.copy_out(rec, out)
    assert folder == out / rec.id and (folder / "metadata.json").is_file() and (folder / "transcript.md").is_file()
    assert not (folder / "transcript.voices.json").exists()
    assert json.loads((folder / "metadata.json").read_text())["mirrored_for"] == carry.TAG
    res = importer.import_paths(desktop, [folder], auto_transcribe=False)
    assert [r.status for r in res] == [importer.IMPORTED]
    got = desktop.get(rec.id)
    assert got.meta.title == rec.meta.title and got.meta.created == rec.meta.created
    assert got.meta.collection == "Agency/Acme" and got.meta.tags == ["cliente"]
    assert got.meta.notes == "Notas a mano." and got.meta.speakers == {"0": "Ana"}
    assert got.text() == rec.text() and got.meta.markers == rec.meta.markers
    assert (got.folder / "audio.opus").read_bytes() == b"opus"
    # Documents for other readers are not taken in; nothing half-copied is left around.
    assert sorted(p.name for p in got.folder.iterdir()) == sorted(
        p.name for p in rec.folder.iterdir() if p.name != "transcript.voices.json")
    assert [p.name for p in desktop.recordings_dir.iterdir()] == [rec.id]
    # Twice: already here, left alone.
    assert [r.status for r in importer.import_paths(desktop, [folder], auto_transcribe=False)] == [importer.DUPLICATE]


def test_a_zip_from_a_drive_download_and_a_mirror_folder(tmp_path):
    laptop, desktop = Library(tmp_path / "laptop"), Library(tmp_path / "desktop")
    a, b = _transcribed(laptop, "Uno"), _transcribed(laptop, "Dos")
    out = tmp_path / "out"
    out.mkdir()
    for r in (a, b):
        carry.copy_out(r, out)
    # A download of a shared folder comes as a zip with the folder inside.
    z = tmp_path / "drive-download.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for p in (out / a.id).iterdir():
            zf.write(p, f"Echo/{a.id}/{p.name}")
    assert carry.looks_carried([z])
    res = importer.import_paths(desktop, [z], auto_transcribe=False)
    assert [r.status for r in res] == [importer.IMPORTED] and desktop.get(a.id) is not None
    assert not (desktop.data_dir / carry.UNPACK).exists()
    # A folder of copied recordings (or a mirror's recordings/) brings each one, plus any loose audio.
    wav(out / "suelto.wav", 1)
    res = importer.import_paths(desktop, [out], auto_transcribe=False)
    assert sorted(r.status for r in res) == [importer.DUPLICATE, importer.IMPORTED, importer.IMPORTED]
    assert desktop.get(b.id) is not None and len(desktop.all()) == 3


def test_an_incomplete_copy_is_refused_whole(tmp_path):
    laptop, desktop = Library(tmp_path / "laptop"), Library(tmp_path / "desktop")
    rec = _transcribed(laptop)
    out = tmp_path / "out"
    out.mkdir()
    folder = carry.copy_out(rec, out)
    (folder / "audio.opus").write_bytes(b"op")  # a download cut short
    (r,) = importer.import_paths(desktop, [folder], auto_transcribe=False)
    assert r.status == importer.REJECTED and "audio.opus" in r.message
    assert list(desktop.recordings_dir.iterdir()) == []
    (folder / "audio.opus").unlink()
    (r,) = importer.import_paths(desktop, [folder], auto_transcribe=False)
    assert r.status == importer.REJECTED and "missing" in r.message
    # A recording folder copied straight out of Echo's data folder works too.
    shutil.rmtree(folder)
    (r,) = importer.import_paths(desktop, [rec.folder], auto_transcribe=False)
    assert r.status == importer.IMPORTED


def test_a_recording_being_made_is_not_carried(tmp_path):
    laptop = Library(tmp_path / "laptop")
    rec = _transcribed(laptop)
    rec.update(state="recording")
    with pytest.raises(ValueError):
        carry.copy_out(rec, tmp_path)
    (r,) = importer.import_paths(Library(tmp_path / "desktop"), [rec.folder], auto_transcribe=False)
    assert r.status == importer.REJECTED


def test_copy_out_from_the_command_line(tmp_path, capsys):
    library = Library(tmp_path / "data")
    cfg = settings.load()[0]
    cfg.data_dir = str(library.data_dir)
    settings.save(cfg)
    rec = _transcribed(library)
    out = tmp_path / "out"
    out.mkdir()
    assert cli.main(["copy-out", rec.id, "--to", str(out)]) == 0
    assert capsys.readouterr().out.strip() == str(out / rec.id)
    assert cli.main(["copy-out", "nope", "--to", str(out)]) == 1


def test_the_window_copies_out_and_brings_in(window, lib, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    rec = _transcribed(lib)
    window._refresh()
    window._select(rec.id)
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    opened = []
    monkeypatch.setattr("echo_app.ui.window_library.QDesktopServices.openUrl", lambda url: opened.append(url))
    window.copy_out_selected()
    assert wait_until(lambda: (out / rec.id / "metadata.json").is_file() and opened, 10)
    assert "drop it on Echo" in window.toast.text()
    # Brought back in through the window, as a drop: no question about folders, its own folder kept.
    shutil.rmtree(rec.folder)
    window._refresh()
    asked = []
    monkeypatch.setattr("echo_app.ui.window_collections.CollectionDialog.exec", lambda self: asked.append(1))
    window.import_asking([out])
    assert wait_until(lambda: lib.get(rec.id) is not None, 10)
    assert not asked and lib.get(rec.id).meta.collection == "Agency/Acme"
    assert wait_until(lambda: window.model.collection() == "Agency/Acme", 5)  # shown where it is filed
