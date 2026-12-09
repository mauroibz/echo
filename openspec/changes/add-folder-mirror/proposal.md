# Mirrors: every computer's meetings in one place

## Why

The user records on a desktop and a laptop and wants every meeting gathered on a homelab, and the
meetings they choose on a work server that a company's agents read. Bundles and the vault export
are made by hand or written in a format of their own. What was missing is a folder that holds the
chosen recordings complete (audio, transcripts, minutes, metadata), that several Echos can fill,
that stays in step as recordings change, and that an Echo can open to read them all.

## What Changes

- Settings → Mirrors: folders, each a backup (every recording) or the chosen ones: ticked with a
  checkbox on each row, filed in some collections, or with some tags (`client:` a whole category).
- A mirror is laid out as Echo's data folder (`recordings/<id>/`, `sets/`, marked by
  `echo-mirror.json`), plus `transcript.md`, a Markdown file per bundle part and `metadata.json` per
  recording for readers that are not Echo. Several computers can copy into one mirror.
- Nothing is removed from a mirror when a recording is deleted or untagged.
- Private notes on action items, Ask conversations and voiceprints stay home.
- An Echo whose recordings folder is a mirror opens it read-only.
- The list shows an icon per copied recording and Details a line per mirror.
- `echo-app mirror [--status] [--force] [--json]`.
- Hooks `mirror_metadata(rec)` and `mirror_private(rec)`; Studio adds the calendar event and the
  action items, and filters its files.

Not in this change: sending action items to a tracker (Studio's `item --sent` hand-off stays as it
is), copying over SSH, reading Drive's meeting recordings, editing through a mirror.

## Capabilities

### New Capabilities

- `mirror`

### Modified Capabilities

- `extensions`, `library-storage`

## Impact

`src/echo_app/mirror.py` (new), `library.py`, `fsutil.py`, `index.py`, `settings.py`, `cli.py`,
`extensions.py`, `ui/window_mirror.py` (new), `ui/main_window.py`, `ui/library_view.py`,
`ui/details.py`, `ui/dialogs.py`, `ui/watch.py`, `ui/window_search.py`; `src/echo_studio/__init__.py`,
`jobs.py`, `meetings.py`; `tests/test_mirror.py`, `tests/test_studio.py`, `tests/conftest.py`;
`docs/guide.md`, `docs/design.md`, `docs/sync.md`, `README.md`, `CHANGELOG.md`. No new dependency:
hashing, copying and locking use the standard library and Echo's own `fsutil` and `locks`.
