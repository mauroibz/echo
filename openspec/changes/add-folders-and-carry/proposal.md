# Folders inside folders, one switch to send, and carrying a meeting by hand

## Why

Past meetings were hard to keep in order: collections were a flat list, while the user's work is a
tree (a client under the company that serves it, an internal folder beside it). The mirror's
checkbox on each row read as a generic checkbox, not as "this goes to work". And a meeting recorded
on a laptop with no mirror set up had no way into the desktop's history and the work Drive short of
configuring mirrors, tags and Drive on the laptop.

## What Changes

- Collections are folders in the window and nest by a path (`Agency/Acme`). Folders can be made
  empty, dragged onto each other, renamed or moved with what they hold, and removed (contents go up
  one level). Opening a folder shows its subtree. A mirror that chose a folder takes the folders
  inside it, and follows a rename.
- The row's mirror checkbox becomes a cloud with the same states, and the open meeting's header gets
  a switch per work mirror with its name. A folder's menu sends the whole folder.
- Copy for another computer: a recording written whole to a chosen folder in a mirror entry's layout.
  Dropping that folder, a `.zip` of it, or a recording folder from a data folder on Echo takes it in
  with its id, checked file by file, all or nothing. `echo-app copy-out`, and `echo-app import`
  takes the same folders.

Not in this change: carrying private notes, Ask conversations or voiceprints (they stay home, as in a
mirror); carrying linked sets; replacing a recording already present.

## Capabilities

### Modified Capabilities

- `desktop-app`, `library-storage`, `mirror`, `audio-import`, `command-line`

## Impact

`src/echo_app/collections.py`, `carry.py` (new), `importer.py`, `mirror.py`, `cli.py`, `cli_rec.py`;
`ui/collections.py`, `ui/window_collections.py`, `ui/library_view.py`, `ui/window_mirror.py`,
`ui/window_library.py`, `ui/window_search.py`, `ui/main_window.py`, `ui/details.py`, `ui/player.py`,
`ui/recorder_panel.py`, `ui/dialogs.py`, six Lucide icons; `tests/test_folders_and_carry.py`;
`docs/guide.md`, `docs/design.md`, `CHANGELOG.md`. No new dependency: `zipfile` and `hashlib` are
the standard library. Depends on `add-folder-mirror`.
