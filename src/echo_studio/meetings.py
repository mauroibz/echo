"""The calendar in the window: fetched every few minutes, each recording given its event, and the
meetings with a video link recorded when they start.

Echo must be running for a meeting to be recorded, which is what "Keep Echo running in the tray"
is for. A meeting is started at most once: when the user stops it early, or turns it off on the
Briefing before it starts, Studio leaves it alone. The user can also turn on a meeting without a
link (an in-person one). What was started, skipped or wanted is kept in a small state file, so
restarting Echo in the middle of a meeting does not start it again.

Calendars are often wrong about when a meeting happens. A meeting recorded by itself that has not
begun yet can be paused until it does; the stop after its end moves back by as long as the
recording was paused. A meeting moved to another time without the calendar knowing (today's, also
one whose slot has passed, or a later one) can be recorded now from the Briefing: the recording
takes the meeting's title, attendees and invitation as if it had started by itself, is not stopped
by the calendar's end time, and the meeting is not started again at its calendar time.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QTimer, Signal

from echo_app import paths, recorder
from echo_app.fsutil import atomic_write_json, read_json
from echo_app.ui.common import run_task

from . import calendar, config, ics

log = logging.getLogger(__name__)

TICK_MS = 20_000
START_WINDOW_S = 10 * 60  # a meeting found already running (Echo opened late) is recorded this far in
STOP_AFTER_S = calendar.AFTER_END_S  # past the event's end, a recording Studio started is stopped
KEEP_DAYS = 3  # how long a started meeting is remembered after it started
PARTS = ("started", "skipped", "wanted")


def key(ev: ics.Event) -> str:
    return f"{ev.uid}@{ev.start.isoformat()}"


def _state_path():
    return paths.state_dir() / "studio-meetings.json"


class Meetings(QObject):
    changed = Signal()  # the calendar was read again, or a meeting was skipped or started
    message = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.library = window.library
        self.active: tuple[str, ics.Event] | None = None  # (recording id, event) Studio is recording
        self.auto_stop = False  # whether the calendar's end stops it (it started by itself)
        self._starting: tuple[ics.Event, bool] | None = None  # (event, started by itself)
        self._paused_at: datetime | None = None  # when the tick first saw the recording paused
        self._paused_s = 0.0  # how long it was paused before, which moves the stop back
        self._state = self._load()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self.refresh)
        self._tick_timer = QTimer(self)
        self._tick_timer.timeout.connect(self.tick)
        window.recorder_panel.started.connect(self._started)
        window.recorder_panel.stopped.connect(self._stopped)

    def start(self):
        """Begin reading the calendar (now, then every few minutes) and watching for meetings."""
        if not calendar.enabled() or self.library.read_only:
            self._refresh_timer.stop()
            self._tick_timer.stop()
            self.changed.emit()
            return
        self.refresh()
        self._refresh_timer.start(calendar.REFRESH_MINUTES * 60_000)
        self._tick_timer.start(TICK_MS)

    def refresh(self):
        def done(errors):
            for e in errors:
                log.warning("calendar: %s", e)
            self.changed.emit()
            self.tick()

        run_task(calendar.refresh, on_done=done, on_error=lambda msg: log.warning("calendar: %s", msg))

    # ---- what the home shows ----
    def upcoming(self, now: datetime | None = None) -> list[ics.Event]:
        return calendar.upcoming(now) if calendar.enabled() else []

    def next_event(self, now: datetime | None = None) -> ics.Event | None:
        """The meeting on now or next, today or tomorrow."""
        evs = calendar.upcoming(now, hours=36) if calendar.enabled() else []
        return evs[0] if evs else None

    def by_default(self, ev: ics.Event) -> bool:
        """Whether the meeting records by itself unless turned off: it has a video link and the
        setting is on."""
        return config.load().auto_record and bool(ev.link)

    def will_record(self, ev: ics.Event) -> bool:
        k = key(ev)
        if k in self._state["started"]:
            return False
        return k in self._state["wanted"] or (self.by_default(ev) and k not in self._state["skipped"])

    def was_started(self, ev: ics.Event) -> bool:
        return key(ev) in self._state["started"]

    def set_record(self, ev: ics.Event, on: bool):
        """The user's toggle for one meeting: kept only where it differs from the default."""
        k = key(ev)
        stamp = ev.end.isoformat()  # remembered until the meeting is over and a few days more
        self._state["skipped"].pop(k, None)
        self._state["wanted"].pop(k, None)
        if on and not self.by_default(ev):
            self._state["wanted"][k] = stamp
        elif not on and self.by_default(ev):
            self._state["skipped"][k] = stamp
        self._save()
        self.changed.emit()

    def skip(self, ev: ics.Event, on: bool = True):
        self.set_record(ev, not on)

    def is_skipped(self, ev: ics.Event) -> bool:
        return key(ev) in self._state["skipped"]

    def is_wanted(self, ev: ics.Event) -> bool:
        return key(ev) in self._state["wanted"]

    def recordable(self, now: datetime | None = None) -> list[ics.Event]:
        """Today's meetings that ended in the calendar without being recorded, then those coming up:
        what "Record now" is offered on, for a meeting held at another time than the calendar's."""
        now = now or datetime.now().astimezone()
        if not calendar.enabled():
            return []
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return [e for e in calendar.events(midnight, now) if not e.all_day and e.end <= now
                and not self.was_started(e) and key(e) not in self._recorded_today(midnight)]

    def _recorded_today(self, midnight: datetime) -> set[str]:
        """The meetings today's recordings belong to (one recorded by hand and matched by its time)."""
        out = set()
        for rec in self.library.all():
            try:
                if datetime.fromisoformat(rec.meta.created).astimezone() < midnight:
                    continue
            except ValueError:
                continue
            ev = calendar.event_of(rec)
            if ev is not None:
                out.add(key(ev))
        return out

    def record_now(self, ev: ics.Event) -> bool:
        """Record the meeting now, whatever the calendar's time: it was moved, or started early or
        late. False when something is being recorded already."""
        if self.window.recording_id() is not None or self._starting is not None:
            self.message.emit("Something is being recorded: stop it first.")
            return False
        self._starting = (ev, False)
        if not self.window.start_recording(ev.title):
            self._starting = None
            return False
        self._state["started"][key(ev)] = datetime.now().astimezone().isoformat()  # not again at its time
        self._state["wanted"].pop(key(ev), None)
        self._save()
        return True

    def paused(self) -> bool:
        sess = self.window.recorder_panel.session
        try:
            return sess is not None and sess.status().get("state") == recorder.S_PAUSED
        except Exception:  # noqa: BLE001 - a status read racing the stop
            return False

    # ---- recording the meetings ----
    def tick(self, now: datetime | None = None):
        now = now or datetime.now().astimezone()
        if self.active is not None:
            rid, ev = self.active
            if not self.auto_stop or self.window.recording_id() != rid:
                return
            # Paused while the meeting had not begun (or during a break): it ends that much later.
            # Measured at the tick, so to within TICK_MS; while paused it is never stopped.
            if self.paused():
                self._paused_at = self._paused_at or now
                return
            if self._paused_at is not None:
                self._paused_s += max(0.0, (now - self._paused_at).total_seconds())
                self._paused_at = None
            if now > ev.end + timedelta(seconds=STOP_AFTER_S + self._paused_s):
                self.window.stop_recording()
                self.message.emit(f"Stopped recording “{ev.title}”: the meeting ended {STOP_AFTER_S // 60} "
                                  "minutes ago" + (", counting the pause." if self._paused_s else "."))
            return
        if self.window.recording_id() is not None or self._starting is not None:
            return  # the user is recording something: leave it
        for ev in self.upcoming(now):
            if ev.start <= now < min(ev.end, ev.start + timedelta(seconds=START_WINDOW_S)) and self.will_record(ev):
                self._starting = (ev, True)
                if self.window.start_recording(ev.title):
                    self._state["started"][key(ev)] = now.isoformat()
                    self._save()
                else:
                    self._starting = None
                return

    def _started(self, rid: str):
        starting, self._starting = self._starting, None
        if starting is None:
            return
        ev, auto = starting
        self.active, self.auto_stop = (rid, ev), auto
        self._paused_at, self._paused_s = None, 0.0
        rec = self.library.get(rid)
        if rec is not None:
            calendar.attach(rec, ev)
        self.message.emit(f"Recording “{ev.title}”" + (", from your calendar." if auto else "."))
        tray = getattr(self.window, "tray", None)
        if auto and tray is not None and not self.window.isVisible():
            tray.showMessage("Echo", f"Recording “{ev.title}”, from your calendar. Stop it from the tray.")
        self.changed.emit()

    def _stopped(self, rid: str):
        was_ours = self.active is not None and self.active[0] == rid
        self.active, self.auto_stop = None, False
        if not was_ours and calendar.enabled():
            run_task(lambda: self._attach(rid), on_done=lambda _r: self.changed.emit())
        else:
            self.changed.emit()

    def _attach(self, rid: str):
        rec = self.library.get(rid)
        return calendar.attach_if_found(rec) if rec is not None else None

    def transcribed(self, rid: str):
        """Before the summary: the recording's event (an imported one may match too) and the emails
        the calendar teaches about the people named in it."""
        if self.library.read_only:
            return
        rec = self.library.get(rid)
        if rec is None:
            return
        try:
            calendar.attach_if_found(rec)
            calendar.learn_emails(self.library, rec)
        except OSError as e:
            log.warning("calendar for %s: %s", rid, e)

    # ---- state ----
    def _load(self) -> dict:
        try:
            d = read_json(_state_path())
        except (OSError, ValueError):
            d = {}
        cutoff = datetime.now().astimezone() - timedelta(days=KEEP_DAYS)
        out = {}
        for part in PARTS:
            out[part] = {}
            for k, when in (d.get(part) or {}).items() if isinstance(d, dict) else []:
                try:
                    if datetime.fromisoformat(when) >= cutoff:
                        out[part][k] = when
                except (TypeError, ValueError):
                    pass
        return out

    def _save(self):
        try:
            atomic_write_json(_state_path(), self._state, mkdir=True)
        except OSError as e:
            log.warning("meetings state: %s", e)
