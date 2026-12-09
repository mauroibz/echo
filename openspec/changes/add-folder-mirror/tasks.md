# Tasks

- [x] 1.1 `mirror.py`: rules, Echo's layout, documents, metadata, private files, sets, the archive
      rule, failures, the ledger, status for several mirrors; tests
- [x] 1.2 Settings `mirrors` (folder and tags per mirror) and the Mirrors page (refuses a missing
      folder, a library that is not a mirror, its own); tests
- [x] 1.3 The window: passes on change, at start, every 10 minutes and after Settings; the list's
      icon and Details' lines; test driving the real window offscreen, and a look at a screenshot
- [x] 1.4 Read-only over a mirror: `Library`, `fsutil.protect`, the index in the cache, the
      window, Studio's jobs and calendar; tests (two libraries into one mirror, a window over it),
      and a look at a screenshot
- [x] 1.5 `echo-app mirror`; test
- [x] 1.6 Hooks `mirror_metadata` and `mirror_private`; Studio's event, action items and minutes,
      notes and Ask kept home; tests
- [x] 1.7 Guide, design, sync, README, changelog
- [x] 1.9 Backup or chosen recordings: a checkbox per mirror on each row, in Details and in the row
  menu; collections; the Settings page as a list and a form; `--add` with `--all`, `--check`,
  `--collections`; the first form still read; tests for each
- [x] 1.10 Smaller audio per mirror: Opus 48 kb/s of lossless audio, checked by length, `meta.json`
  pointing at it, encoded once; Settings checkbox and `--audio opus`; test
- [ ] 1.8 Real passes into the user's homelab and work Drive replica from two computers (needs the
      user's machines)

## Blocked

- **1.8** needs the user's desktop, laptop, homelab share and synced work folder. On each computer,
  Settings → Mirrors: the homelab folder as a backup, the work folder as chosen recordings (ticked,
  plus `client:`). Tick one transcribed meeting with a summary for the work folder. Look for: the homelab gets
  `recordings/<id>/` for every transcribed recording of both computers; the work folder only the
  ticked one, with `actions.json` carrying no private note and no `ask.json` or
  `transcript.voices.json`; no `.*.tmp` file stays in either; the list shows the share icon and
  Details a line per mirror; deleting a meeting on the laptop leaves it on the homelab; and an Echo
  pointed at the homelab (Settings → Recordings folder, restart) lists both computers' meetings,
  says "mirror, read only" and cannot edit them.
