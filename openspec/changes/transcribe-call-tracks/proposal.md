# Proposal

## Why

Calls are transcribed from the mix of both tracks, and the tracks only decide, by loudness, which
side said each passage. On a real 77-minute call that went wrong in short bursts: a remark said
over someone was cut out and transcribed from the mix, so the other person's words came out as
the user's; a cough on the user's microphone while muted in the call sat inside the other side's
passage, in the sound the model heard and in their voiceprint; and loudness put passages on the
wrong side (26 of 343, 10 after measuring each track against its own usual level). The two sides
are already recorded apart, so nothing needs guessing.

## What Changes

- In a call, speech is detected and transcribed on each track on its own, and the passages of
  both are merged in order of time, each with its track. Two people talking at once both keep
  their words.
- The side of a passage is its track. The loudness comparisons that chose it
  (`louder_track`, `track_turns`, `interrupting_sides`, `split_spans`) are removed.
- Only the computer audio is cut for interruptions, by segmentation on that track, from a second.
- A passage that repeats what the other track says at the same time (the other side's
  speakerphone sending the user's voice back, or a microphone hearing the call) is found by its
  words and dropped, with no level tied to a microphone or a computer.
- A change of side starts a paragraph.
- A call's microphone is one speaker, the user, and is not cut, unless a setting (Settings, on by
  default) or the recording's ⋯ menu says others in the room speak at it; then it is cut and
  clustered like the computer audio.

## Capabilities

### Modified Capabilities
- `transcription`: speaker changes in a call (from `add-call-turns`, not archived yet), now
  transcription of each side from its own track.

## Impact

`src/echo_app/worker/service.py`, `planning.py` and `speakers.py`; `settings.py`
(`call_mic_alone`), `library.py` (`mic_alone`), `transcription.py`, the transcript's ⋯ menu and
Settings; `tests/test_worker.py`,
`test_planning.py`, `test_speakers.py`; `docs/design.md`, `docs/guide.md`, CHANGELOG. Transcripts
of calls gain a `track` per passage. Recordings that are not calls are unchanged, and their
partial results still resume.
