## Why

Meetings rarely happen exactly when the calendar says. Two cases came up in use:

- A meeting recorded by itself at its calendar time actually began later. The recording ran on
  silence, and pausing it meant going to Recordings: Pause lived only in the sidebar of Echo's
  window, not on the Briefing where the recording shows.
- A meeting was moved (earlier, later, another day) without the invitation being updated.
  Recording it with the rail's Record gave a recording with no title, attendees or invitation,
  unless it happened to fall in the calendar slot.

## What Changes

- **Pause on the Briefing.** While recording, the Briefing's hero has Pause / Resume next to Stop
  recording. Paused, the clock turns amber and the hero says nothing is recorded until resumed.
- **A paused meeting ends later.** A recording Studio started by itself is stopped 10 minutes
  after the calendar's end plus however long it was paused, and never while paused.
- **Record now on a meeting.** Every meeting not recorded yet in Coming up (today's and the next
  days') has a Record now button, and the hero's next meeting has Record it now (Record this
  meeting once under way). The recording takes the meeting's title, invitation and attendees as
  if it had started by itself. It is not stopped by the calendar's end, and the meeting is not
  started again at its calendar time.
- **Today's passed meetings stay listed.** A meeting of today whose calendar slot ended without a
  recording stays in Coming up with Record now (and no switch), for a meeting moved later.
- The hero's "Record it" (turn auto-record back on) reads **Record when it starts**, so it is not
  mistaken for Record it now.

This reverses `refine-studio-record-and-actions`' "the hero SHALL NOT offer another way to start a
recording" at the user's request: the rail's Record starts a recording, but only a meeting's own
button gives it the meeting's metadata.

## Capabilities

### Modified Capabilities

- `studio-home` (from `add-studio-home`, `refine-studio-after-first-use` and
  `refine-studio-record-and-actions`, not yet archived)
- `studio-auto-record` (from `add-studio-auto-record`, not yet archived)

## Impact

- Code: `src/echo_studio/meetings.py` (`record_now`, `recordable`, `paused`, the stop moved by
  pauses), `src/echo_studio/home.py` (Pause / Resume, Record now buttons, passed meetings).
- No base Echo change: Pause is the recorder panel's `toggle_pause`.
- Files: none new; `studio-meetings.json` records a meeting recorded now under `started`.
- `docs/guide.md`, `CHANGELOG.md`. No new dependency.
