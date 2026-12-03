"""Echo Studio's window: the rail, the home (next meeting, minutes), People by email."""

from datetime import datetime, timedelta

import pytest
from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton

from echo_app import people
from echo_studio import calendar, summary
from test_studio import _attach, keyring, server, studio  # noqa: F401 - fixtures
from test_studio_calendar import _now_feed, feed  # noqa: F401 - fixtures
from test_ui import lib, pump, qapp, wait_until  # noqa: F401 - fixtures
from test_vault import _rec


@pytest.fixture
def swindow(qapp, lib, monkeypatch, studio):
    from echo_app.audio import monitor, pipewire
    from echo_app.ui import common
    from echo_studio import meetings
    from echo_studio.window import StudioWindow

    monkeypatch.setattr(pipewire, "list_sources", lambda: [pipewire.Source("fake", "Test mic", pipewire.INPUT, 1, True)])
    monkeypatch.setattr(monitor.LevelMonitor, "start", lambda self: None)
    monkeypatch.setattr(meetings, "_state_path", lambda: lib.data_dir / "meetings-state.json")
    st = common.UiState()
    st.data = {}
    w = StudioWindow(lib, st)
    w.show()
    pump(200)
    yield w
    if w.recorder_panel.session is not None:
        w.recorder_panel.stop()
        wait_until(lambda: not any(r.meta.state == "recording" for r in lib.all()), 20)
    w._quitting = True
    w.shutdown()
    w.close()
    w.deleteLater()
    pump(50)


def _texts(widget) -> list[str]:
    return [lbl.text() for lbl in widget.findChildren(QLabel)]


def test_echos_window_until_studio_is_set_up(swindow):
    import echo_studio

    assert echo_studio.window_class().__name__ == "StudioWindow"
    _attach(swindow)
    assert not swindow.rail.isVisible() and swindow.pages.currentWidget() is swindow.recordings_page


def test_home_lists_the_minutes_and_opens_them(swindow, lib, server):
    from echo_studio.ui import SummaryView

    rec = _rec(lib)
    rec.update(speakers={"1": "Lucía"})
    summary.finish(rec, summary.write(rec))
    swindow.model.refresh()
    _attach(swindow)
    assert swindow.rail.isVisible() and swindow.page() == "home"
    home = swindow.pages.currentWidget()
    texts = _texts(home)
    assert "Minutes" in texts and rec.meta.title in texts and "ACTION ITEMS · 1" in texts
    assert "Enviar la propuesta" in texts  # the items at a glance
    assert any("Lucía habló del precio." in t for t in texts)  # the minutes' excerpt
    assert "Add your calendar" in [b.text() for b in home.findChildren(QPushButton)]  # no calendar yet
    from echo_studio.home import MinutesCard

    card = next(c for c in home.findChildren(MinutesCard) if c.rid == rec.id)
    from echo_studio import marks

    card.star.click()
    assert marks.starred(lib.get(rec.id)) and swindow.page() == "home"  # the star does not open it
    card.clicked.emit(rec.id)
    assert swindow.page() == "recordings" and swindow.current().id == rec.id
    assert isinstance(swindow.views.stack.currentWidget(), SummaryView)  # opened on its minutes
    from echo_studio.ui import ActionsView

    swindow.show_page("home")
    card = next(c for c in home.findChildren(MinutesCard) if c.rid == rec.id)
    card.items_clicked.emit(rec.id)  # its action items open their own view
    assert swindow.page() == "recordings" and isinstance(swindow.views.stack.currentWidget(), ActionsView)
    swindow.show_page("home")
    swindow.show_recording(rec.id)  # anything that shows a recording goes to Recordings
    assert swindow.page() == "recordings"


def test_home_shows_the_next_meeting(swindow, lib, feed, monkeypatch):
    import echo_studio

    now = datetime.now().astimezone().replace(microsecond=0)
    feed.text = _now_feed(now + timedelta(minutes=25))
    calendar.save_urls(feed.url)
    _attach(swindow)
    assert swindow.rail.isVisible()  # a calendar alone is enough
    home = swindow.pages.currentWidget()
    assert wait_until(lambda: "Roadmap review" in _texts(home), 5)
    texts = _texts(home)
    assert any(t.endswith("UP NEXT IN 25 MIN") or t.endswith("UP NEXT IN 24 MIN") for t in texts)
    start = (now + timedelta(minutes=25)).strftime("%H:%M")
    assert start in texts and f"●  Records by itself at {start}" in texts
    buttons = {b.text(): b for b in home.findChildren(QPushButton)}
    assert "Join the call  →" in buttons
    buttons["Don't record"].click()
    assert wait_until(lambda: "Not recording this one" in _texts(home))
    assert echo_studio._meetings.is_skipped(echo_studio._meetings.next_event())
    assert "Record it now" in [b.text() for b in home.findChildren(QPushButton)]  # it may begin early
    {b.text(): b for b in home.findChildren(QPushButton)}["Record when it starts"].click()
    assert wait_until(lambda: any(t.startswith("●  Records by itself") for t in _texts(home)))
    # Coming up: the same meeting with its switch, and one without a link, off until turned on.
    from echo_studio.widgets import Toggle

    assert "Coming up" in _texts(home)
    [sw] = home.coming.findChildren(Toggle)
    assert sw.isChecked() and "Roadmap review" in sw.toolTip()
    sw.click()
    assert wait_until(lambda: echo_studio._meetings.is_skipped(echo_studio._meetings.next_event()))
    assert "Not recording this one" in _texts(home)


def test_record_heads_the_rail(swindow, lib, server):
    _attach(swindow)
    lay = swindow.rail.lay
    assert lay.itemAt(0).widget() is swindow.rail_record  # above Briefing, Recordings and People
    assert swindow.rail.top.itemAt(0).widget().toolTip().startswith("Briefing")
    assert swindow.page() == "home" and not swindow.rail.clock.isVisible()
    swindow.rail_record.click()
    assert wait_until(lambda: swindow.recording_id() is not None)
    assert swindow.page() == "home"  # recorded from where the user is
    assert wait_until(lambda: swindow.rail.clock.isVisible() and swindow.rail.clock.text() == "0:01", 5)
    assert swindow.rail_record.accessibleName() == "Stop recording"
    swindow.show_page("people")
    swindow.rail_record.click()  # stops from any page
    assert wait_until(lambda: swindow.recording_id() is None)
    assert not swindow.rail.clock.isVisible() and swindow.rail_record.accessibleName() == "Record"


def test_briefing_keeps_notes_written_in_the_dock(swindow, lib, server):
    _attach(swindow)
    home = swindow.pages.currentWidget()
    swindow.rail_record.click()
    assert wait_until(lambda: swindow.recording_id() is not None)
    assert wait_until(lambda: hasattr(home, "notes"), 5)
    rid = swindow.recording_id()
    lib.get(rid).update(notes="Escrito en el dock")  # as the dock saves them
    home.refresh()  # the Briefing's field was never typed in: it does not undo that
    assert lib.get(rid).meta.notes == "Escrito en el dock" and home.notes.toPlainText() == "Escrito en el dock"
    swindow.rail_record.click()
    assert wait_until(lambda: swindow.recording_id() is None)


def test_home_while_recording(swindow, lib, feed):
    now = datetime.now().astimezone().replace(microsecond=0)
    feed.text = _now_feed(now + timedelta(hours=3))
    calendar.save_urls(feed.url)
    _attach(swindow)
    home = swindow.pages.currentWidget()
    swindow.rail_record.click()
    assert wait_until(lambda: swindow.recording_id() is not None)
    assert wait_until(lambda: any(t.startswith("RECORDING · SINCE") for t in _texts(home)), 5)
    assert home.hero.live and swindow.rail_record.property("live") in (True, "true")
    home.notes.setPlainText("Precios: confirmar el plan anual")
    pump(1200)
    stop = next(b for b in home.findChildren(QPushButton) if b.text() == "Stop recording")
    rid = swindow.recording_id()
    stop.click()
    assert wait_until(lambda: swindow.recording_id() is None)
    assert lib.get(rid).meta.notes == "Precios: confirmar el plan anual"  # the notes were kept
    assert wait_until(lambda: not home.hero.live, 5)


def test_record_a_meeting_now_and_pause_it(swindow, lib, feed):
    import echo_studio
    from echo_app import recorder

    now = datetime.now().astimezone().replace(microsecond=0)
    feed.text = _now_feed(now + timedelta(minutes=40))  # the calendar says 40 minutes from now...
    calendar.save_urls(feed.url)
    _attach(swindow)
    home = swindow.pages.currentWidget()
    m = echo_studio._meetings
    assert wait_until(lambda: "Roadmap review" in _texts(home), 5)
    {b.text(): b for b in home.findChildren(QPushButton)}["Record it now"].click()  # ...it is now
    assert wait_until(lambda: swindow.recording_id() is not None, 5)
    rid = swindow.recording_id()
    assert wait_until(lambda: m.active is not None)
    rec = lib.get(rid)
    assert rec.meta.title == "Roadmap review" and calendar.event_of(rec).uid == "now1"  # the meeting's metadata
    assert "Carla Méndez" in rec.meta.context_line
    ev = m.next_event()
    assert m.was_started(ev) and not m.will_record(ev)  # not started again at the calendar's time
    m.tick(ev.end + timedelta(minutes=30))
    assert swindow.recording_id() == rid  # the user started it: the calendar's end does not stop it
    assert wait_until(lambda: any(t.startswith("RECORDING · SINCE") for t in _texts(home)), 5)
    # Pause on the Briefing, as in the sidebar.
    pause = next(b for b in home.findChildren(QPushButton) if b.text() == "Pause")
    pause.click()
    sess = swindow.recorder_panel.session
    assert wait_until(lambda: sess.status().get("state") == recorder.S_PAUSED, 5)
    assert wait_until(lambda: home.pause.text() == "Resume" and home.state.text().startswith("PAUSED"), 5)
    home.pause.click()
    assert wait_until(lambda: sess.status().get("state") == recorder.S_RECORDING, 5)
    assert wait_until(lambda: home.pause.text() == "Pause" and home.state.text().startswith("RECORDING"), 5)
    swindow.stop_recording()
    assert wait_until(lambda: swindow.recording_id() is None, 10)
    assert wait_until(lambda: "Recorded" in _texts(home.coming), 5)


def test_record_now_a_meeting_whose_slot_passed(swindow, lib, feed):
    import echo_studio
    from echo_studio import config
    from echo_studio.widgets import Toggle

    cfg = config.load()
    cfg.auto_record = False  # nothing starts by itself whatever the clock says
    config.save(cfg)
    today = datetime.now().astimezone().replace(hour=3, minute=0, second=0, microsecond=0)
    feed.text = _now_feed(today)  # 03:00-03:45 in the calendar; held later
    calendar.save_urls(feed.url)
    _attach(swindow)
    m = echo_studio._meetings
    later = today.replace(hour=5)
    assert wait_until(lambda: [e.title for e in m.recordable(later)] == ["Roadmap review"], 5)
    home = swindow.pages.currentWidget()
    home.coming.fill(later)
    texts = _texts(home.coming)
    assert "TODAY" in texts and any("ended at 03:45 in the calendar" in t for t in texts)
    assert not home.coming.findChildren(Toggle)  # it cannot record by itself any more
    from PySide6.QtWidgets import QToolButton

    [now_btn] = [b for b in home.coming.findChildren(QToolButton) if b.objectName() == "recordNow"]
    assert now_btn.accessibleName() == "Record “Roadmap review” now"
    now_btn.click()
    assert wait_until(lambda: swindow.recording_id() is not None, 5)
    rid = swindow.recording_id()
    assert wait_until(lambda: calendar.event_of(lib.get(rid)) is not None, 5)
    assert lib.get(rid).meta.title == "Roadmap review"
    swindow.stop_recording()
    assert wait_until(lambda: swindow.recording_id() is None, 10)
    assert m.recordable(later) == []  # recorded: not offered again


def test_people_by_email(swindow, lib, server):
    from echo_studio import actions, parts

    rec = _rec(lib)
    rec.update(speakers={"1": "Lucía", "2": "Pedro"})
    summary.finish(rec, summary.write(rec))
    actions.add(rec, "Reservar sala", owner="Lucía")
    people.save(lib, people.Profile("Lucía", email="lucia@acme.example"))
    swindow.model.refresh()
    _attach(swindow)
    swindow.open_people("Lucía")  # from a speaker's name: Studio's page
    assert swindow.page() == "people"
    screen = swindow.pages.currentWidget()
    page = screen.page
    assert page.name == "Lucía"
    texts = _texts(page)
    assert "lucia@acme.example" in texts and "MEETINGS" in texts
    assert "THEIR PART" in texts and parts.part_of(rec, "Lucía") in texts
    assert "•  Propuso subir el precio un 10 %." in texts  # and the points that make it up
    assert "Reservar sala" in texts
    # Their meetings: starred and tagged here, then filtered.
    from echo_app.ui.tags import TagEditor
    from echo_studio import marks
    from echo_studio.home import MinutesCard

    [card] = page.findChildren(MinutesCard)
    card.star.click()
    assert marks.starred(lib.get(rec.id))
    ed = card.findChild(TagEditor)
    ed.entry.setText("precios")
    ed.entry.returnPressed.emit()
    assert "precios" in lib.get(rec.id).meta.tags
    screen.reload()
    page = screen.page
    chips = {b.text(): b for b in page.findChildren(QPushButton) if b.objectName() == "filterChip"}
    assert {"All  1", "★ Starred  1", "#precios"} <= set(chips)
    lib.get(rec.id).update(tags=[])
    page.meetings[0]["tags"] = []
    chips["#precios"].click()
    assert "No meetings with them match." in _texts(page)
    chips["★ Starred  1"].click()
    assert len(page.findChildren(MinutesCard)) == 1
    # Their items are polished here too.
    from PySide6.QtWidgets import QToolButton

    next(b for b in page.findChildren(QToolButton) if b.accessibleName() == "Discard").click()
    assert sum(i["discarded"] for i in actions.load(lib.get(rec.id))["items"]) == 1
    assert page.stats["ACTION ITEMS"].text() == "1"
    page.email.setText("pedro@acme.example")
    people.save(lib, people.Profile("Pedro", email="pedro@acme.example"))
    from PySide6.QtWidgets import QMessageBox

    shown = []
    import echo_studio.people_ui as pui

    pui.QMessageBox.information = staticmethod(lambda *a: shown.append(a[2]) or QMessageBox.StandardButton.Ok)
    page.email.editingFinished.emit()
    assert shown and "Pedro" in shown[0] and people.load(lib, "Lucía").email == "lucia@acme.example"
    page.notes.setPlainText("Lidera producto")
    screen.list.setCurrentRow(1)
    assert people.load(lib, "Lucía").notes == "Lidera producto"
    screen.reload()
    screen.filter.setText("acme")  # by email too
    assert screen.list.count() == 2


def test_action_items_page_across_meetings(swindow, lib, server):
    from echo_studio import actions
    from echo_studio.actions_ui import ActionsScreen

    old, new = _rec(lib, "Planificación"), _rec(lib, "Revisión semanal")
    new.update(created="2026-10-30T10:00:00-03:00")
    actions.add(new, "Reservar sala", owner="Lucía")
    actions.add(new, "Pedir presupuesto")
    actions.add(old, "Revisar contrato")
    swindow.model.refresh()
    _attach(swindow)
    assert swindow.rail.top.itemAt(3).widget().toolTip() == "Action items (Ctrl+4)"
    swindow.show_page("actions")
    page = swindow.pages.currentWidget()
    assert isinstance(page, ActionsScreen)
    from PySide6.QtWidgets import QFrame

    from echo_studio.actions_ui import ClickFrame

    tile = lambda k: int(page.tiles[k].number.text())  # noqa: E731
    heads = [h.accessibleName() for h in page.list.findChildren(ClickFrame)]
    assert heads == ["Open Revisión semanal", "Open Planificación"]  # a card per meeting, newest first
    assert page.eyebrow.text() == "ACROSS 2 MEETINGS" and tile("open") == 3 and tile("unowned") == 2
    from echo_studio.actions_ui import RoundButton

    buttons = lambda name: [b for b in page.list.findChildren(RoundButton)  # noqa: E731
                            if b.accessibleName().startswith(name)]
    assert len(buttons("Done")) == 3 and not any(b.isChecked() for b in buttons("Send to tracker"))
    buttons("Done")[0].click()  # checked off: off the page, with Undo
    assert actions.load(lib.get(new.id))["items"][0]["done"] and tile("open") == 2
    assert page.list.undo_bar.isVisibleTo(page)
    page.list.undo_bar.undo()
    assert tile("open") == 3
    page.filter.setText("lucia")  # an owner, accents aside; filtered once typing pauses
    assert wait_until(lambda: [it["text"] for it in page.list.items] == ["Reservar sala"], 2)
    page.filter.setText("planificación")  # a meeting
    assert wait_until(lambda: [it["text"] for it in page.list.items] == ["Revisar contrato"], 2)
    page.filter.setText("nada de esto")
    assert wait_until(lambda: not page.list.isVisibleTo(page), 2) and page.empty_title.text() == "Nothing matches"
    page.filter.clear()
    page.reload()
    # The band's tiles filter, and an owner's chip.
    page.tiles["unowned"].click()
    assert [it["text"] for it in page.list.items] == ["Pedir presupuesto", "Revisar contrato"]
    page.tiles["unowned"].click()  # again: back to all
    assert len(page.list.items) == 3 and page.tiles["open"].isChecked()
    buttons("Send to tracker")[1].click()  # the envelope lights up: switched on for the tracker
    assert actions.load(lib.get(new.id))["items"][1]["state"] == "ready" and tile("ready") == 1
    assert buttons("Send to tracker")[1].isChecked()
    chip = next(b for b in page.findChildren(QPushButton) if b.objectName() == "ownerFilter")
    assert chip.text() == "Lucía  1"
    chip.click()
    assert [it["text"] for it in page.list.items] == ["Reservar sala"]
    next(b for b in page.findChildren(QPushButton) if b.objectName() == "ownerFilter").click()
    assert len(page.list.items) == 3
    rows = [r for r in page.list.findChildren(QFrame) if r.objectName() == "denseItem"]
    assert len(rows) == 3 and not page.list.findChildren(QCheckBox)  # done is the round check on the right
    buttons("Discard")[0].click()
    assert actions.load(lib.get(new.id))["items"][0]["discarded"] and tile("open") == 2
    page.list.undo_bar.undo()
    actions.add(lib.get(old.id), "Mandar la minuta")  # written elsewhere: there when the page shows again
    swindow.show_page("home")
    swindow.show_page("actions")
    assert tile("open") == 4
    page.list.findChildren(ClickFrame)[0].clicked.emit()
    assert swindow.page() == "recordings" and swindow.current().id == new.id
