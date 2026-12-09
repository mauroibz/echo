"""The mirror: which recordings go, what their folder holds, updates, removal, failures and status."""

import json

import pytest

from echo_app import cli, mirror, settings
from echo_app.library import Library
from test_extensions import fake_ext  # noqa: F401 - fixture
from test_ui import lib, pump, qapp, wait_until, wav, window  # noqa: F401 - fixtures
from test_vault import _rec

PARTS_EXT = '''
def bundle_parts(rec):
    return [("summary", "Summary", "Resumen", "- Se acordó el precio."),
            ("questions", "Open questions", "Preguntas", "- ¿Quién firma?")]


def mirror_metadata(rec):
    return {"meeting": {"title": "Semanal", "attendees": ["ana@acme.example"]}, "id": "not replaced"}
'''


@pytest.fixture
def setup(tmp_path):
    library = Library(tmp_path / "data")
    dest = tmp_path / "drive"
    dest.mkdir()
    return library, dest


def test_rules_and_matching(tmp_path):
    library = Library(tmp_path / "data")
    rec = _rec(library)
    assert mirror.parse_rules("#Exportar, client:, exportar\nclient:Acme ") == ["Exportar", "client:", "client:Acme"]
    rec.set_tags(["nota"])
    assert mirror.matching_tag(rec, ["exportar", "client:"]) is None
    rec.set_tags(["nota", "Client:Globex"])
    assert mirror.matching_tag(rec, ["exportar", "client:"]) == "Client:Globex"
    assert mirror.matching_tag(rec, ["client:acme"]) is None
    rec.set_tags(["Exportár"])
    assert mirror.matching_tag(rec, ["exportar"]) == "Exportár"
    assert mirror.matching_tag(rec, ["export"]) is None  # a rule is a whole tag, not a prefix


def test_a_tagged_meeting_is_mirrored_with_its_files(setup):
    library, dest = setup
    rec = _rec(library)
    other = _rec(library, "Nota suelta")
    rec.set_tags(["exportar"])
    res = mirror.sync(library, dest, ["exportar"])
    assert res.written == [rec.id] and not res.failed and other.id not in res.written
    folder = dest / "2026-10-24 Charla con Lucía"
    assert sorted(p.name for p in folder.iterdir()) == ["audio.opus", "metadata.json", "transcript.json",
                                                         "transcript.md"]
    assert [p.name for p in dest.iterdir()] == [folder.name]  # the untagged one stays home
    md = (folder / "transcript.md").read_text()
    assert md.startswith("# Charla con Lucía\n") and "[0:06] Hablemos del precio." in md
    assert json.loads((folder / "transcript.json").read_text())["segments"][2]["start"] == 65.0
    meta = json.loads((folder / "metadata.json").read_text())
    assert meta["id"] == rec.id and meta["mirrored_for"] == "exportar" and meta["schema"] == 1
    assert meta["files"]["audio.opus"]["bytes"] == 4 and meta["synced"]
    import hashlib

    assert meta["files"]["transcript.md"]["sha256"] == hashlib.sha256(md.encode()).hexdigest()
    assert not list(folder.glob(".*"))  # no temporary files left behind


def test_unchanged_is_not_written_again_and_changes_are(setup):
    library, dest = setup
    rec = _rec(library)
    rec.set_tags(["exportar"])
    mirror.sync(library, dest, ["exportar"])
    meta = dest / "2026-10-24 Charla con Lucía" / "metadata.json"
    before = meta.stat().st_mtime_ns
    res = mirror.sync(library, dest, ["exportar"])
    assert res.written == [] and res.unchanged == 1 and meta.stat().st_mtime_ns == before
    # A forced pass reads everything again but writes only what differs.
    assert mirror.sync(library, dest, ["exportar"], force=True).written == []
    library.get(rec.id).update(title="Entrevista Lucía")  # the folder follows the title
    res = mirror.sync(library, dest, ["exportar"])
    assert res.written == [rec.id]
    assert [p.name for p in dest.iterdir()] == ["2026-10-24 Entrevista Lucía"]
    assert json.loads((dest / "2026-10-24 Entrevista Lucía" / "metadata.json").read_text())["title"] == \
        "Entrevista Lucía"


def test_untagging_or_deleting_takes_it_out_but_keeps_others_files(setup):
    library, dest = setup
    a, b = _rec(library, "Uno"), _rec(library, "Dos")
    a.set_tags(["client:Acme"])
    b.set_tags(["client:Globex"])
    assert len(mirror.sync(library, dest, ["client:"]).written) == 2
    (dest / "2026-10-24 Dos" / "agent-notes.txt").write_text("written by the reader")
    library.get(a.id).set_tags([])
    library.delete(library.get(b.id))
    res = mirror.sync(library, dest, ["client:"])
    assert sorted(res.removed) == sorted([a.id, b.id])
    assert not (dest / "2026-10-24 Uno").exists()
    assert [p.name for p in (dest / "2026-10-24 Dos").iterdir()] == ["agent-notes.txt"]
    assert mirror.load_ledger(library)["recordings"] == {}


def test_waits_for_the_transcript(setup):
    library, dest = setup
    rec = library.create("Sin texto", "imported", duration=3.0)
    rec.set_tags(["exportar"])
    res = mirror.sync(library, dest, ["exportar"])
    assert res.waiting == [rec.id] and not list(dest.iterdir())
    st = mirror.Status(library).of(library.get(rec.id), str(dest), ["exportar"])
    assert st.kind == mirror.WAITING


def test_missing_folder_is_reported_not_created(setup, tmp_path):
    library, _dest = setup
    rec = _rec(library)
    rec.set_tags(["exportar"])
    gone = tmp_path / "unmounted" / "drive"
    res = mirror.sync(library, gone, ["exportar"])
    assert "is not there" in res.error and not gone.exists()


def test_a_failure_is_kept_and_retried(setup, monkeypatch):
    library, dest = setup
    rec = _rec(library)
    rec.set_tags(["exportar"])
    real = mirror._copy_audio
    monkeypatch.setattr(mirror, "_copy_audio", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
    res = mirror.sync(library, dest, ["exportar"])
    assert res.failed == {rec.id: "disk full"}
    st = mirror.Status(library).of(library.get(rec.id), str(dest), ["exportar"])
    assert st.kind == mirror.FAILED and "disk full" in st.text
    assert not (dest / "2026-10-24 Charla con Lucía" / "metadata.json").exists()  # never half a meeting
    monkeypatch.setattr(mirror, "_copy_audio", real)
    assert mirror.sync(library, dest, ["exportar"]).written == [rec.id]
    assert mirror.Status(library).of(library.get(rec.id), str(dest), ["exportar"]).kind == mirror.SYNCED


def test_status_follows_changes(setup):
    library, dest = setup
    rec = _rec(library)
    status = mirror.Status(library)
    assert status.of(rec, str(dest), ["exportar"]).kind == mirror.OFF
    rec.set_tags(["exportar"])
    assert status.of(library.get(rec.id), str(dest), ["exportar"]).kind == mirror.PENDING
    mirror.sync(library, dest, ["exportar"])
    st = status.of(library.get(rec.id), str(dest), ["exportar"])
    assert st.kind == mirror.SYNCED and st.folder == dest / "2026-10-24 Charla con Lucía"
    import time

    time.sleep(0.01)
    library.get(rec.id).update(notes="Una nota nueva.")
    assert status.of(library.get(rec.id), str(dest), ["exportar"]).kind == mirror.PENDING
    assert status.of(library.get(rec.id), "", ["exportar"]).kind == mirror.OFF


def test_extension_documents_and_metadata(setup, fake_ext):
    library, dest = setup
    fake_ext(PARTS_EXT)
    rec = _rec(library)
    rec.set_tags(["exportar"])
    mirror.sync(library, dest, ["exportar"])
    folder = dest / "2026-10-24 Charla con Lucía"
    assert (folder / "summary.md").read_text() == "# Charla con Lucía\n\n## Resumen\n\n- Se acordó el precio.\n"
    assert "¿Quién firma?" in (folder / "questions.md").read_text()
    meta = json.loads((folder / "metadata.json").read_text())
    assert meta["meeting"]["attendees"] == ["ana@acme.example"] and meta["id"] == rec.id
    assert set(meta["files"]) >= {"summary.md", "questions.md"}


def test_a_crop_mirrors_the_cropped_span(setup, tmp_path):
    library, dest = setup
    from echo_app import importer

    rec = importer.import_file(library, wav(tmp_path / "a.wav", 4.0)).recording
    rec.update(crop_start=1.0, crop_end=3.0)
    rec.path("transcript.json").write_text(json.dumps({"segments": [{"start": 0.0, "end": 1.0, "text": "Hola."}],
                                                       "text": "Hola."}))
    rec.update(state="ready")
    rec.set_tags(["exportar"])
    assert mirror.sync(library, dest, ["exportar"]).written == [rec.id]
    folder = next(dest.iterdir())
    assert (folder / "audio.flac").exists()
    meta = json.loads((folder / "metadata.json").read_text())
    assert "audio.flac" in meta["files"]


def test_cli_mirror(setup, capsys):
    library, dest = setup
    rec = _rec(library)
    rec.set_tags(["exportar"])
    cfg = settings.Settings(data_dir=str(library.data_dir), mirror_dir=str(dest), mirror_tags=["exportar"])
    settings.save(cfg)
    assert cli.main(["mirror"]) == 0
    assert "1 written" in capsys.readouterr().out
    assert cli.main(["mirror", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["recordings"][0]["id"] == rec.id and out["recordings"][0]["state"] == "synced"
    settings.save(settings.Settings(data_dir=str(library.data_dir)))
    assert cli.main(["mirror"]) == 2


def test_settings_page_checks_the_folder(qapp, lib, tmp_path):
    from echo_app.ui.dialogs import SettingsDialog

    dlg = SettingsDialog(False)
    dlg.mirror.folder.setText(str(tmp_path / "nowhere"))
    dlg.mirror.tags.setText("exportar, #client:")
    dlg.accept()
    assert "is not there" in dlg.note.text() and settings.load()[0].mirror_dir == ""
    (tmp_path / "drive").mkdir()
    dlg.mirror.folder.setText(str(tmp_path / "drive"))
    dlg.accept()
    cfg = settings.load()[0]
    assert cfg.mirror_dir == str(tmp_path / "drive") and cfg.mirror_tags == ["exportar", "client:"]


def test_window_mirrors_a_tagged_meeting_and_says_so(window, lib, tmp_path):
    from echo_app.ui.window_mirror import MirrorMixin  # noqa: F401 - the window has it

    dest = tmp_path / "drive"
    dest.mkdir()
    cfg = settings.load()[0]
    cfg.mirror_dir, cfg.mirror_tags = str(dest), ["exportar"]
    settings.save(cfg)
    window._mirror_configure()
    window._mirror_timer.setInterval(100)
    rec = _rec(lib)
    window._refresh()
    window._select(rec.id)
    window.show_details(True)
    pump(100)
    assert window.details.mirror.isHidden()  # not tagged: nothing to say
    rec.set_tags(["exportar"])
    window._refresh()
    folder = dest / "2026-10-24 Charla con Lucía"
    assert wait_until(lambda: (folder / "metadata.json").exists(), 10)
    assert wait_until(lambda: window.model.mirror_state(lib.get(rec.id)).kind == mirror.SYNCED, 5)
    window._refresh()
    assert not window.details.mirror.isHidden() and "In the mirror since" in window.details.mirror_text.text()
    assert window.details.mirror_open.isVisibleTo(window.details)
    # Taking the tag off takes it out of the mirror.
    lib.get(rec.id).set_tags([])
    window._refresh()
    assert wait_until(lambda: not folder.exists(), 10)
