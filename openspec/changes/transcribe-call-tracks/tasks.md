# Tasks

## 1. Worker

- [x] 1.1 Speech detected and passages planned per track, merged by time with `Passage.track`;
  clips and voiceprints from the passage's track; tests
- [x] 1.2 Segmentation cuts on the computer audio only; the loudness side helpers removed; tests
- [x] 1.3 Partial results of a call keyed by `tracks` and resumed per track; test
- [x] 1.4 `planning.echoes` drops a passage that repeats the other track; tests
- [x] 1.5 The microphone of a call is one speaker (`label(alone=…)`) unless `call_mic_alone` or the
  recording's `mic_alone` says otherwise, then cut and clustered; Settings checkbox and ⋯ menu
  toggle; tests
- [x] 1.6 Transcribe the real 77-minute call with both versions and compare (on the GPU, a copy
  of the recording)

## 2. Documents

- [x] 2.1 `docs/design.md`, `docs/guide.md`, CHANGELOG
