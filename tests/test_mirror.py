"""Mirrors: which recordings go, Echo's own layout, several computers into one folder, the archive that
never loses a meeting, what stays home, failures, status, and a read-only Echo over a mirror."""

import hashlib
import json

import pytest

from echo_app import cli, mirror, settings
from echo_app.fsutil import ReadOnlyError
from echo_app.library import Library
from test_extensions import fake_ext  # noqa: F401 - fixture
from test_ui import lib, pump, qapp, wait_until, window  # noqa: F401 - fixtures
from test_vault import _rec

EXT = '''
def bundle_parts(rec):
    return [("summary", "Summary", "Resumen", "- Se acordó el precio."),
            ("questions", "Open questions", "Preguntas", "- ¿Quién firma?")]


def mirror_metadata(rec):
    return {"meeting": {"title": "Semanal", "attendees": ["ana@acme.example"]}, "id": "not replaced"}


def mirror_private(rec):
    return {"secret.json": None, "minutes.json": b'{"public": true}'}
'''


def _all(path):
    return [mirror.Mirror(str(path), ("*",))]


@pytest.fixture
def setup(tmp_path):
    library = Library(tmp_path / "data")
    dest = tmp_path / "homelab"
    dest.mkdir()
    return library, dest


def test_rules_and_matching(tmp_path):
    rec = _rec(Library(tmp_path / "data"))
    assert mirror.parse_rules("#Exportar, client:, exportar\nclient:Acme ") == ["Exportar", "client:", "client:Acme"]
    assert mirror.parse_rules("exportar, *") == ["*"]
    assert mirror.matching_tag(rec, ["*"]) == "*"
    rec.set_tags(["nota", "Client:Globex"])
    assert mirror.matching_tag(rec, ["exportar", "client:"]) == "Client:Globex"
    assert mirror.matching_tag(rec, ["client:acme"]) is None
    rec.set_tags(["Exportár"])
    assert mirror.matching_tag(rec, ["exportar"]) == "Exportár"
    assert mirror.matching_tag(rec, ["export"]) is None  # a rule is a whole tag, not a prefix
    cfg = settings.Settings(mirrors=[{"folder": "/x", "tags": ["*"]}, {"folder": "", "tags": ["a"]},
                                     {"folder": "/y", "tags": []}])
    assert mirror.configured(cfg) == [mirror.Mirror("/x", ("*",))]


def test_a_recording_is_copied_in_echos_own_layout(setup):
    library, dest = setup
    rec = _rec(library)
    rec.path("transcript.voices.json").write_text("{}")  # voiceprints stay home
    rec.path("transcribe.error").write_text("old")  # so does what only exists while working
    other = _rec(library, "Nota suelta")
    (res,) = mirror.sync(library, [mirror.Mirror(str(dest), ("exportar",))])
    assert res.written == [] and not dest.joinpath("recordings", other.id).exists()
    rec.set_tags(["exportar"])
    (res,) = mirror.sync(library, [mirror.Mirror(str(dest), ("exportar",))])
    assert res.written == [rec.id] and not res.failed
    folder = dest / "recordings" / rec.id
    assert sorted(p.name for p in folder.iterdir()) == ["audio.opus", "meta.json", "metadata.json",
                                                         "transcript.json", "transcript.md"]
    assert mirror.is_mirror(dest)
    assert json.loads((folder / "meta.json").read_text()) == json.loads(rec.path("meta.json").read_text())
    md = (folder / "transcript.md").read_text()
    assert md.startswith("# Charla con Lucía\n") and "[0:06] Hablemos del precio." in md
    meta = json.loads((folder / "metadata.json").read_text())
    assert meta["id"] == rec.id and meta["mirrored_for"] == "exportar" and meta["schema"] == 2
    assert meta["device"] and meta["audio"] == "audio.opus" and meta["synced"]
    assert meta["files"]["transcript.md"]["sha256"] == hashlib.sha256(md.encode()).hexdigest()
    assert meta["files"]["audio.opus"] == {"sha256": hashlib.sha256(b"opus").hexdigest(), "bytes": 4}
    assert not list(folder.glob(".*"))  # no temporary files left behind


def test_changes_are_copied_and_unchanged_is_left_alone(setup):
    library, dest = setup
    rec = _rec(library)
    mirror.sync(library, _all(dest))
    folder = dest / "recordings" / rec.id
    before = (folder / "metadata.json").stat().st_mtime_ns
    (res,) = mirror.sync(library, _all(dest))
    assert res.written == [] and res.unchanged == 1 and (folder / "metadata.json").stat().st_mtime_ns == before
    assert mirror.sync(library, _all(dest), force=True)[0].written == []  # read again, nothing differs
    library.get(rec.id).save_edited("Hola, soy Lucía. Texto corregido.")
    assert mirror.sync(library, _all(dest))[0].written == [rec.id]
    assert (folder / "transcript.edited.txt").read_text().endswith("corregido.")
    library.get(rec.id).path("transcript.edited.txt").unlink()  # the edit reverted
    import time

    time.sleep(0.01)
    library.get(rec.id).update(title="Otra")
    mirror.sync(library, _all(dest))
    assert not (folder / "transcript.edited.txt").exists()
    assert json.loads((folder / "meta.json").read_text())["title"] == "Otra"


def test_a_mirror_keeps_what_was_deleted_or_untagged(setup):
    library, dest = setup
    a, b = _rec(library, "Uno"), _rec(library, "Dos")
    a.set_tags(["client:Acme"])
    b.set_tags(["client:Globex"])
    m = [mirror.Mirror(str(dest), ("client:",))]
    assert len(mirror.sync(library, m)[0].written) == 2
    library.get(a.id).set_tags([])
    library.delete(library.get(b.id))
    mirror.sync(library, m)
    assert (dest / "recordings" / a.id / "meta.json").exists() and (dest / "recordings" / b.id / "meta.json").exists()


def test_a_copy_moved_out_of_the_mirror_stays_out_until_the_recording_changes(setup):
    """An uploader (rclone copy to Drive) frees the local mirror once the cloud has a recording."""
    import shutil
    import time

    library, dest = setup
    rec = _rec(library)
    mirror.sync(library, _all(dest))
    folder = dest / "recordings" / rec.id
    shutil.rmtree(folder)
    (res,) = mirror.sync(library, _all(dest))
    assert res.written == [] and res.unchanged == 1 and not folder.exists()
    state = mirror.Status(library).of(library.get(rec.id), _all(dest)[0])
    assert state.kind == mirror.SYNCED and "moved out" in state.text and state.folder is None
    folder.mkdir()  # a half-removed copy is repaired
    (res,) = mirror.sync(library, _all(dest))
    assert res.written == [rec.id] and (folder / "metadata.json").is_file()
    shutil.rmtree(folder)
    time.sleep(0.01)
    library.get(rec.id).update(title="Otra")  # changed: written again, whole
    mirror.sync(library, _all(dest))
    assert json.loads((folder / "meta.json").read_text())["title"] == "Otra"
    assert (folder / "audio.opus").read_bytes() == b"opus"
    assert "moved out" not in mirror.Status(library).of(library.get(rec.id), _all(dest)[0]).text
    shutil.rmtree(folder)
    assert mirror.sync(library, _all(dest), force=True)[0].written == [rec.id]
    shutil.rmtree(dest / "recordings")
    (dest / mirror.MARKER).unlink()  # a new disk: filled again whole
    assert mirror.sync(library, _all(dest))[0].written == [rec.id]


def test_two_computers_fill_one_mirror_that_echo_reads(tmp_path):
    desktop, laptop = Library(tmp_path / "desktop"), Library(tmp_path / "laptop")
    hub = tmp_path / "homelab"
    hub.mkdir()
    a, b = _rec(desktop, "En el escritorio"), _rec(laptop, "En la laptop")
    mirror.sync(desktop, _all(hub))
    mirror.sync(laptop, _all(hub))
    viewer = Library(hub)
    assert viewer.read_only and sorted(r.id for r in viewer.all()) == sorted([a.id, b.id])
    assert viewer.get(b.id).text().startswith("Hola, soy Lucía.")
    with pytest.raises(ReadOnlyError):
        viewer.get(a.id).update(title="Cambiado aquí")
    with pytest.raises(ReadOnlyError):
        viewer.create("Nueva", "recorded")
    assert not viewer.index_path.is_relative_to(hub)  # the index is this computer's cache
    from echo_app.index import Index

    idx = Index(viewer)
    try:
        idx.sync()
        assert len(idx.list("escritorio")) == 1
    finally:
        idx.close()
    assert not (hub / "library.sqlite").exists()
    assert mirror.sync(viewer, _all(tmp_path)) == []  # a mirror copies nowhere


def test_folders_that_cannot_take_a_mirror(setup, tmp_path):
    library, _dest = setup
    rec = _rec(library)
    gone = tmp_path / "unmounted" / "drive"
    (res,) = mirror.sync(library, _all(gone))
    assert "is not there" in res.error and not gone.exists()
    assert "own recordings folder" in mirror.sync(library, _all(library.data_dir))[0].error
    other = Library(tmp_path / "another")
    _rec(other)
    assert "not a mirror" in mirror.sync(library, _all(tmp_path / "another"))[0].error
    assert not (tmp_path / "another" / mirror.MARKER).exists()
    st = mirror.Status(library).of(library.get(rec.id), _all(gone)[0])
    assert st.kind == mirror.FAILED and "is not there" in st.text


def test_waits_for_the_transcript(setup):
    library, dest = setup
    rec = library.create("Sin texto", "imported", duration=3.0)
    (res,) = mirror.sync(library, _all(dest))
    assert res.waiting == [rec.id] and not (dest / "recordings" / rec.id).exists()
    assert mirror.Status(library).of(library.get(rec.id), _all(dest)[0]).kind == mirror.WAITING


def test_a_failure_is_kept_and_retried(setup, monkeypatch):
    library, dest = setup
    rec = _rec(library)
    real = mirror._copy_file

    def full(src, target):
        if src.name == "audio.opus":
            raise OSError("disk full")
        return real(src, target)

    monkeypatch.setattr(mirror, "_copy_file", full)
    (res,) = mirror.sync(library, _all(dest))
    assert res.failed == {rec.id: "disk full"}
    status = mirror.Status(library)
    st = status.of(library.get(rec.id), _all(dest)[0])
    assert st.kind == mirror.FAILED and "disk full" in st.text
    folder = dest / "recordings" / rec.id
    assert not (folder / "meta.json").exists() and not (folder / "metadata.json").exists()  # never half
    monkeypatch.setattr(mirror, "_copy_file", real)
    assert mirror.sync(library, _all(dest))[0].written == [rec.id]
    assert status.of(library.get(rec.id), _all(dest)[0]).kind == mirror.SYNCED


def test_status_in_several_mirrors(setup, tmp_path):
    library, dest = setup
    work = tmp_path / "work"
    work.mkdir()
    rec = _rec(library)
    mirrors = [mirror.Mirror(str(dest), ("*",)), mirror.Mirror(str(work), ("exportar",))]
    status = mirror.Status(library)
    assert [s.kind for s in status.all_of(rec, mirrors)] == [mirror.PENDING]
    mirror.sync(library, mirrors)
    states = status.all_of(library.get(rec.id), mirrors)
    assert [s.kind for s in states] == [mirror.SYNCED] and states[0].folder == dest / "recordings" / rec.id
    rec.set_tags(["exportar"])
    states = status.all_of(library.get(rec.id), mirrors)
    assert [s.kind for s in states] == [mirror.PENDING, mirror.PENDING]
    assert mirror.worst(states).kind == mirror.PENDING
    mirror.sync(library, mirrors)
    states = status.all_of(library.get(rec.id), mirrors)
    assert [s.kind for s in states] == [mirror.SYNCED, mirror.SYNCED] and "(#exportar)" in states[1].text
    assert (work / "recordings" / rec.id / "metadata.json").exists()


def test_extensions_add_documents_metadata_and_keep_private_files(setup, fake_ext):
    library, dest = setup
    fake_ext(EXT)
    rec = _rec(library)
    rec.path("secret.json").write_text("{}")
    rec.path("minutes.json").write_text('{"private": true}')
    mirror.sync(library, _all(dest))
    folder = dest / "recordings" / rec.id
    assert (folder / "summary.md").read_text() == "# Charla con Lucía\n\n## Resumen\n\n- Se acordó el precio.\n"
    assert "¿Quién firma?" in (folder / "questions.md").read_text()
    assert not (folder / "secret.json").exists()
    assert json.loads((folder / "minutes.json").read_text()) == {"public": True}
    meta = json.loads((folder / "metadata.json").read_text())
    assert meta["meeting"]["attendees"] == ["ana@acme.example"] and meta["id"] == rec.id
    assert {"summary.md", "questions.md", "minutes.json"} <= set(meta["files"])


def test_linked_sets_go_with_their_recordings(setup):
    from echo_app import sets

    library, dest = setup
    a, b = _rec(library, "Parte 1"), _rec(library, "Parte 2")
    sets.link(library, [a.id, b.id], "Dos notas")
    mirror.sync(library, _all(dest))
    viewer = Library(dest)
    expected = [s.members for s in sets.load_all(library)]
    assert sorted(expected[0]) == sorted([a.id, b.id])
    assert [s.members for s in sets.load_all(viewer)] == expected


def test_cli_mirror(setup, tmp_path, capsys):
    library, dest = setup
    rec = _rec(library)
    rec.set_tags(["exportar"])
    settings.save(settings.Settings(data_dir=str(library.data_dir),
                                    mirrors=[{"folder": str(dest), "tags": ["exportar"]}]))
    assert cli.main(["mirror"]) == 0
    assert "1 copied" in capsys.readouterr().out
    assert cli.main(["mirror", "--status", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)["mirrors"][0]
    assert out["recordings"][0]["id"] == rec.id and out["recordings"][0]["state"] == "synced"
    settings.save(settings.Settings(data_dir=str(library.data_dir)))
    assert cli.main(["mirror"]) == 2
    settings.save(settings.Settings(data_dir=str(dest)))
    assert cli.main(["mirror"]) == 2  # a mirror copies nowhere


def test_cli_sets_up_mirrors(setup, tmp_path, capsys):
    library, dest = setup
    rec = _rec(library)
    rec.set_tags(["Client:Acme"])
    settings.save(settings.Settings(data_dir=str(library.data_dir)))
    assert cli.main(["mirror", "--add", str(dest)]) == 2  # no tags
    assert cli.main(["mirror", "--add", str(tmp_path / "missing"), "--tags", "*"]) == 2
    assert cli.main(["mirror", "--add", str(library.data_dir), "--tags", "*"]) == 2
    assert cli.main(["mirror", "--add", str(dest), "--tags", "exportar"]) == 0
    assert cli.main(["mirror", "--add", str(dest) + "/", "--tags", "exportar, #client:"]) == 0  # retagged, once
    assert settings.load()[0].mirrors == [{"folder": str(dest), "tags": ["exportar", "client:"]}]
    assert cli.main(["mirror"]) == 0 and (dest / "recordings" / rec.id / "metadata.json").is_file()
    assert cli.main(["mirror", "--remove", str(tmp_path / "other")]) == 2
    assert cli.main(["mirror", "--remove", str(dest)]) == 0
    assert settings.load()[0].mirrors == [] and (dest / "recordings" / rec.id).is_dir()
    capsys.readouterr()


def test_settings_page_checks_folders(qapp, lib, tmp_path):
    from echo_app.ui.dialogs import SettingsDialog

    dlg = SettingsDialog(False)
    page = dlg.mirror
    page._add_row(str(tmp_path / "nowhere"), "*")
    dlg.accept()
    assert "is not there" in dlg.note.text() and settings.load()[0].mirrors == []
    page.table.removeRow(0)
    (tmp_path / "homelab").mkdir()
    (tmp_path / "work").mkdir()
    page._add_row(str(tmp_path / "homelab"), "*")
    page._add_row(str(tmp_path / "work"), "exportar, #client:")
    dlg.accept()
    assert settings.load()[0].mirrors == [{"folder": str(tmp_path / "homelab"), "tags": ["*"]},
                                          {"folder": str(tmp_path / "work"), "tags": ["exportar", "client:"]}]


def test_window_copies_and_says_so(window, lib, tmp_path):
    dest = tmp_path / "work"
    dest.mkdir()
    cfg = settings.load()[0]
    cfg.mirrors = [{"folder": str(dest), "tags": ["exportar"]}]
    settings.save(cfg)
    window._mirror_configure()
    window._mirror_timer.setInterval(100)
    rec = _rec(lib)
    window._refresh()
    window._select(rec.id)
    window.show_details(True)
    pump(100)
    assert window.details.mirror.isHidden()  # no mirror takes it: nothing to say
    rec.set_tags(["exportar"])
    window._refresh()
    folder = dest / "recordings" / rec.id
    assert wait_until(lambda: (folder / "metadata.json").exists(), 10)
    assert wait_until(lambda: [s.kind for s in window.model.mirror_states(lib.get(rec.id))] == [mirror.SYNCED], 5)
    window._refresh()
    assert not window.details.mirror.isHidden() and "work: copied at" in window.details.mirror_text.text()
    assert window.details.mirror_open.isVisibleTo(window.details)


def test_window_over_a_mirror_is_read_only(qapp, tmp_path, monkeypatch):
    from echo_app.audio import monitor, pipewire
    from echo_app.ui import common
    from echo_app.ui.main_window import MainWindow

    source = Library(tmp_path / "desktop")
    rec = _rec(source)
    hub = tmp_path / "homelab"
    hub.mkdir()
    mirror.sync(source, _all(hub))
    monkeypatch.setattr(pipewire, "list_sources", lambda: [pipewire.Source("fake", "Mic", pipewire.INPUT, 1, True)])
    monkeypatch.setattr(monitor.LevelMonitor, "start", lambda self: None)
    settings.save(settings.Settings(auto_transcribe=False, data_dir=str(hub)))
    st = common.UiState()
    st.data = {}
    w = MainWindow(Library(hub), st)
    w.show()
    try:
        pump(300)
        w._select(rec.id)
        pump(100)
        assert "read only" in w.windowTitle()
        assert not w.a_record.isEnabled() and not w.a_delete.isEnabled() and not w.a_rename.isEnabled()
        assert w.transcript.editor.isReadOnly() and not w.player.tags.isEnabled()
        assert w.transcript.editor.toPlainText().startswith("Hola, soy Lucía.")
        assert w.start_recording() is False
        w.import_paths([tmp_path / "x.wav"])
        assert sorted(p.name for p in (hub / "recordings").iterdir()) == [rec.id]
    finally:
        w.close()
        w.deleteLater()
        pump(50)
