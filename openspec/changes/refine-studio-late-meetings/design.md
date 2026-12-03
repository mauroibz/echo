## Context

`Meetings` starts a recording at an event's start and stops it 10 minutes after its end. The
Briefing's hero shows the recording (clock, notes, Stop) but not Pause. The window's
`start_recording(title)` names a recording; `calendar.attach` gives it `event.json`, the title and
the attendees as context. A recording made by hand outside an event's slot matches no event.

## Decisions

- **Record now goes through `Meetings`, not the window.** `record_now(ev)` starts the recording
  the way `tick` does, so `_started` attaches the event before anything else reads the recording.
  The meeting is marked `started`, which already means "not again" for `will_record` and shows
  "Recorded" in Coming up.
- **Only a recording that started by itself stops by itself.** A meeting recorded now is by
  definition not at the calendar's time, so its end says nothing. `Meetings.auto_stop` keeps which
  kind is running.
- **Pauses move the stop back.** The tick sees the recording paused and adds the time it stayed
  paused to the grace after the end. Measured at the tick (every 20 s), which is precise enough
  for a 10-minute grace; no new signal from the base recorder is needed. Paused, it is never
  stopped: nothing is being recorded, and the user is evidently waiting for the meeting.
- **Pause is the panel's.** The hero calls `recorder_panel.toggle_pause`, as Ctrl+Shift+R, the
  dock and the tray do; the hero reads the state back from the session each second.
- **Passed meetings: today only.** Yesterday's meeting moved to today would be in today's
  calendar if anyone cared to move it; listing past days would turn Coming up into a calendar
  copy. A passed meeting is left out once a recording of today carries its event, including one
  recorded by hand in its slot and matched afterwards.

## Decisions made while implementing

- The Coming up button is a small coral waveform (the symbol Record wears) before the switch,
  shown only while nothing is being recorded; a recording in progress refreshes the list.
- The hero says "In the calendar from 12:36 to 13:21" for a meeting recorded now, instead of
  "Event ends at": the calendar's end is not this recording's.
