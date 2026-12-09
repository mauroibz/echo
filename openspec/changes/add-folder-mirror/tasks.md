# Tasks

- [x] 1.1 `mirror.py`: rules, documents, metadata, the pass, removal, failures, the ledger, status; tests
- [x] 1.2 Settings keys and the Mirror page in Settings (refuses a missing folder); test
- [x] 1.3 The window: passes on change, at start, every 10 minutes and after Settings; the list's
      icon and Details' section; test driving the real window offscreen, and a look at a screenshot
- [x] 1.4 `echo-app mirror`; test
- [x] 1.5 The `mirror_metadata` hook and Studio's event, action items (no private notes) and minutes; tests
- [x] 1.6 Guide, design, README, changelog
- [ ] 1.7 A real pass into the user's Google Drive replica (needs the user's machine)

## Blocked

- **1.7** needs the user's synced Drive folder. Set Settings → Mirror to the folder the Drive
  client (or `rclone`) keeps in sync and a tag such as `exportar`; tag one transcribed meeting
  with a summary. Look for: within seconds its folder appears with `audio.*`, `transcript.md`,
  `transcript.json`, `summary.md`, `actions.md`, `metadata.json`; the Drive client uploads no
  `.*.tmp` or `.audio.partial.*` file that stays on Drive; the list shows the share icon and
  Details says "In the mirror since …"; removing the tag removes the folder from Drive; and the
  receiving system reads `metadata.json` (its `files` hashes match the uploaded files).
