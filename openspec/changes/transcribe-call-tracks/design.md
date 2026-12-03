# Design

## Each track transcribed on its own

`Worker._transcribe` decodes a call's two tracks at 16 kHz (`decode_track`) instead of the mix,
runs speech detection on each, plans each track's regions into passages with its own quietest
points, cuts the computer audio's passages where segmentation hears another voice (from
`CALL_MIN_TURN`, as `add-call-turns` measured), and merges the two lists by start time. Each
passage carries `track`; its clip and its voiceprint come from that track. A call whose tracks
are one sound (`tracks_differ`) is still one source.

The microphone is not cut by segmentation and its voices are not clustered (`label(alone=…)`):
it has the user alone. On the real call, clustering the microphone's now clean sound split the
user into two speakers. For a call taken with others in the room at the microphone, the user asked
for a way to turn this off. `settings.call_mic_alone` is on by default, and a recording's
`meta.mic_alone` overrides it when set from the transcript's ⋯ menu ("Only me at the
microphone", shown only for calls). When it is off, the microphone's passages are cut by
segmentation and clustered like the computer audio's. The choice is part of a call's
partial-results key, and the call's turns are kept per track. Changing it takes effect when the
recording is transcribed again, as with Label speakers. `transcription.mic_alone` holds the
rule outside the worker package, so the window never imports it.

Merged passages overlap where both sides talk. The transcript is ordered by start; the view, its
follow-along and the exports already take passages in that order and need no change.

Speech detection now runs twice, once per track, and passages cover what each track says, so a
moment where both talk is transcribed twice (once per side). On the 77-minute call both tracks
had speech at once for 100 s.

## Partial results

A call's partial file has `"tracks": 2` in its key and its regions as two lists. Partial files of
other recordings are unchanged and still resume; a call's partial from the previous version does
not match the key and is started over.

## Echoes by their words

With headphones the microphone hears only the room, but the other side's speakerphone can send
the user's voice back faintly into the computer audio, and without headphones the microphone
hears the call. The user asked that nothing depend on values tuned to one microphone or
computer, and loudness can't avoid that. On the 77-minute call, the 34 computer-audio passages
that overlapped the user's speech were transcribed and compared with what the user said around
them. One repeated it: two of its three words came back in order, and the third was garbled. The
others were replies and short backchannels, some quieter than the echo, so a level cut would
have dropped them.

`planning.echoes` runs on the finished passages. A passage with at least `ECHO_MIN_WORDS` words of
three letters or more repeats the other track when more than `ECHO_SHARE` of its words match that
track's words within `ECHO_LAG` seconds, in runs of `ECHO_RUN` or more in the same order. The
first version counted shared words in any order. On the real call that dropped one of the
user's replies, which had 7 of its 9 longer words somewhere in the other side's minute of speech,
in runs of one. With runs required, nothing real was dropped. Of the two, the echo is the one with fewer words, since an echo
loses some, or the later one if they are equal. The echo keeps its text as `dropped`, like a
"Gracias." heard in a fragment. Short words don't count, so "sí, sí" said on both sides is never
an echo. A one-word echo stays in the transcript, which is the cheaper mistake.

## Decisions made while implementing

- The removed loudness helpers had no other callers; `tracks_differ` stays, with its floor, since
  it only tells whether the tracks are one sound.
- `Passage.track` defaults to 0, so passages of a single source keep their shape.

## Measured on the real call

The 77-minute call, transcribed again on the development GPU from a copy of the recording:

- **Mix (before):** 370 passages, 13,005 words, 158 s.
- **Tracks (now):** 360 passages, 13,566 words, 194 s.

The extra words are mostly the moments where both sides spoke, which the mix had given to one
of them. Every passage of the microphone is now the user's, and nothing real was dropped as an
echo. Passages said over someone keep their words: a remark of the user's while the other side
talked had come out mixed into that side's passage.

Voices sharing one speakerphone on the other side are still not told apart. The segmentation
model hears nothing to cut in that far-field sound, and no change here was meant to fix that.
