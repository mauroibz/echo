"""Echo Studio: what Echo leaves out because it needs a language model or a cloud service.

An extension of Echo (see echo_app/extensions.py): installed next to it, it adds to the same app,
and Echo never imports it. It adds minutes (summaries and action items) from a language-model
server, and the user's calendar: the next meeting, each recording's event, and the meetings
recorded when they start. Nothing is sent anywhere until a server is set up in Settings,
Summaries; then each transcript is summarized when it is ready, unless the user turned that off.
The calendar is only read, from the private addresses set in Settings, Calendar.
"""

from __future__ import annotations

from . import config


def register_cli(sub) -> None:
    from . import cli

    cli.register(sub)


def doctor_checks() -> list:
    from echo_app.doctor import FAIL, OK, WARN, Check

    from . import llm

    checks = _calendar_check()
    cfg = config.load()
    if not cfg.enabled:
        return checks
    name = f"Summaries server ({config.host(cfg.llm_url)})"
    try:
        names = llm.models(cfg)
    except llm.LLMError as e:
        return checks + [Check(name, FAIL, str(e), "Check the address and key in Settings, Summaries, and "
                                                   "that the server is running.")]
    if names and cfg.llm_model not in names:
        return checks + [Check(name, WARN, f"answers, but has no model “{cfg.llm_model}”",
                               "It has: " + ", ".join(names[:8]) + ("…" if len(names) > 8 else ""))]
    return checks + [Check(name, OK, f"answers; model {cfg.llm_model}")]


def _calendar_check() -> list:
    from datetime import datetime, timedelta

    from echo_app import settings
    from echo_app.doctor import FAIL, OK, WARN, Check

    from . import calendar

    if not calendar.enabled():
        return []
    errors = calendar.refresh()
    if len(errors) == len(calendar.urls()):
        return [Check("Calendar", FAIL, errors[0], "Copy the private address again from the calendar's settings "
                                                   "into Settings, Calendar.")]
    now = datetime.now().astimezone()
    n = sum(1 for e in calendar.events(now, now + timedelta(days=7)) if not e.all_day)
    detail = f"{len(calendar.urls())} calendar(s), {n} meeting(s) in the next 7 days"
    if errors:
        return [Check("Calendar", WARN, detail + "; " + "; ".join(errors))]
    if config.load().auto_record and not settings.load()[0].background:
        return [Check("Calendar", WARN, detail, "Meetings record by themselves only while Echo runs: turn on "
                                                "“Keep Echo running in the tray” in Settings, General.")]
    return [Check("Calendar", OK, detail)]


def markdown_sections(rec) -> list[tuple[str, str]]:
    from . import summary

    data = summary.load(rec)
    return [(summary.heading(rec), summary.demoted(data["text"]))] if data else []


def bundle_parts(rec) -> list[tuple[str, str, str, str]]:
    """The minutes and the action items, for a bundle of the recording."""
    from . import actions, summary

    es = summary.language(rec) == "es"
    out = []
    data = summary.load(rec)
    if data:
        out.append(("summary", "Summary", summary.heading(rec), summary.demoted(data["text"])))
    items = actions.markdown(rec)
    if items:
        out.append(("actions", "Action items", "Acciones" if es else "Action items", items))
    return out


MIRROR_ITEM_KEYS = ("uid", "text", "description", "owner", "owner_email", "due", "at", "at_stamp", "context",
                    "done", "quote")


def mirror_metadata(rec) -> dict:
    """The calendar event and the live action items, for the mirror's metadata.json. The user's
    private note on an item, discarded items and the tracker hand-off state stay out."""
    from echo_app.library import Library

    from . import calendar, data, summary

    out: dict = {}
    ev = calendar.event_of(rec)
    if ev is not None:
        out["meeting"] = ev.as_dict()
    lib = Library(rec.folder.parent.parent)
    items = data.action_items(rec, lib=lib)
    if items:
        out["action_items"] = [{k: it[k] for k in MIRROR_ITEM_KEYS} for it in items]
    s = summary.load(rec)
    if s:
        out["minutes"] = {"created": s.get("created"), "template": s.get("template"),
                          "stale": summary.stale(rec, s)}
    return out


def mirror_private(rec) -> dict:
    """What a mirror gets instead of Studio's files: the action items without the user's private
    notes, and no Ask conversations (the user's own questions)."""
    import json

    from echo_app.fsutil import read_json

    from . import actions, ask

    out: dict = {ask.FILE: None}
    try:
        data = read_json(rec.path(actions.FILE))
    except (OSError, ValueError):
        return out
    if isinstance(data, dict) and isinstance(data.get("items"), list):
        data["items"] = [{**it, "note": ""} if isinstance(it, dict) else it for it in data["items"]]
        out[actions.FILE] = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    else:
        out[actions.FILE] = None  # unreadable: it might hold notes, so it stays home
    return out


_window = None
_jobs = None
_meetings = None


def settings_pages() -> list:
    from .calendar_ui import CalendarPage
    from .ui import SettingsPage

    return [("Summaries", SettingsPage(on_saved=_settings_saved)),
            ("Calendar", CalendarPage(on_saved=_settings_saved))]


def window_class():
    from .window import StudioWindow

    return StudioWindow


def active() -> bool:
    """Studio has something to show: a summaries server, or a calendar."""
    from . import calendar

    return config.enabled() or calendar.enabled()


def attach_window(window) -> None:
    from .jobs import Summarizer
    from .meetings import Meetings

    global _window, _jobs, _meetings
    _window = window
    _jobs = Summarizer(window.library)
    _meetings = Meetings(window)
    _meetings.message.connect(window.show_message)
    window.transcribed.connect(_meetings.transcribed)  # first: the summary reads the event it saves
    window.transcribed.connect(_jobs.transcript_ready)
    _build_pages(window)
    _meetings.start()
    _offer_view()


def open_minutes(rid: str, at: float | None = None) -> None:
    """Show a recording on its minutes (the Minutes view), playing from `at` when given."""
    from .ui import SummaryView

    _open_view(rid, SummaryView, at)


def open_actions(rid: str) -> None:
    """Show a recording on its Action items view."""
    from .ui import ActionsView

    _open_view(rid, ActionsView)


def _build_pages(window) -> None:
    """The rail's pages, on Studio's window (another extension's window gets none)."""
    from .window import StudioWindow

    if not isinstance(window, StudioWindow):
        return
    from .actions_ui import ActionsScreen
    from .home import HomeScreen
    from .people_ui import PeopleScreen

    window.rail_record = window.rail.add_record()
    window.rail_record.clicked.connect(window.recorder_panel.toggle_record)
    window.add_page("home", "Briefing", "house", HomeScreen(window, _meetings, open_minutes, window.show_settings,
                                                            open_actions), "Ctrl+1")
    window.add_page("recordings", "Recordings", "layers", window.recordings_page, "Ctrl+2")
    window.add_page("people", "People", "users", PeopleScreen(window.library, open_minutes,
                                                              window.open_profile_dialog), "Ctrl+3")
    window.add_page("actions", "Action items", "list-checks",
                    ActionsScreen(window.library, window.show_recording, open_actions, _jobs), "Ctrl+4")
    window.set_rail(active())


def _settings_saved() -> None:
    w = _window
    if w is None:
        return
    _offer_view()
    if _meetings is not None:
        _meetings.start()
    if hasattr(w, "set_rail"):
        w.set_rail(active())


def speaker_names(rec) -> list[str]:
    """The names to offer for a recording's speakers: who its calendar event invited."""
    from . import calendar

    w = _window
    return calendar.attendee_names(w.library, rec) if w is not None else []


def _offer_view() -> None:
    """The Minutes, Action items and Ask views, once a server is set up (at start, or right after
    Settings). The Action items tab carries how many are left to do."""
    from . import ask_ui
    from .ui import ACTIONS_TITLE, VIEW_TITLE, ActionsView, SummaryView

    w = _window
    if w is None or not config.enabled() or any(isinstance(v, SummaryView) for v in w.views.views()):
        return
    w.add_view(VIEW_TITLE, SummaryView(_jobs, message=w.show_message, show_recording=w.show_recording))
    view = ActionsView(_jobs, show_recording=w.show_recording)
    view.counted.connect(lambda n: _view_button(view).setText(f"{ACTIONS_TITLE}  {n}" if n else ACTIONS_TITLE))
    w.add_view(ACTIONS_TITLE, view)
    w.add_view(ask_ui.VIEW_TITLE, ask_ui.AskView(w.library, w.show_recording, w.show_message))


def _view_button(view):
    w = _window
    return w.views.buttons[w.views.views().index(view) + 1]


def _open_view(rid: str, kind, at: float | None = None) -> None:
    w = _window
    w.show_recording(rid, at)
    for k, v in enumerate(w.views.views(), 1):
        if isinstance(v, kind):
            w.views.buttons[k].click()
            break


def selection_actions(recs, what: str) -> list:
    """Ask…, in the menu of several recordings or of a collection, once a server is set up."""
    from . import ask

    if _window is None or not config.enabled() or not ask.transcribed(recs):
        return []
    return [("Ask…", "message-circle-question", lambda: open_ask(recs, what))]


def open_ask(recs, what: str) -> None:
    """The Ask view, asking about `recs`. The newest of them is shown, unless one already is."""
    from .ask import transcribed
    from .ask_ui import AskView

    w = _window
    ready = transcribed(recs)
    if w is None or not ready:
        return
    cur = w.current()
    if cur is None or cur.id not in {r.id for r in ready}:
        w.show_recording(ready[-1].id)
    for k, v in enumerate(w.views.views(), 1):
        if isinstance(v, AskView):
            v.set_scope(ready, what)
            w.views.buttons[k].click()
            break


def person_sections(name: str) -> list:
    from .actions_ui import person_section

    w = _window
    if w is None or not config.enabled():
        return []
    return [("Action items", person_section(w.library, name, w.show_recording))]
