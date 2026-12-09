# A mirror folder for tagged meetings

## Why

Meetings the user records and decides to share have to reach a system that reads files (a
company's agents reading a synced Google Drive folder). Bundles and the vault export are made by
hand or carry every recording; what was missing is a folder that holds exactly the meetings the
user marked, complete (audio, transcript, minutes, metadata), and stays in step as they change.

## What Changes

- Settings → Mirror: a folder and a list of tags. Recordings carrying one of the tags are copied
  there, one folder each: audio, `transcript.md`, `transcript.json`, one Markdown file per part
  an extension offers for bundles (Studio: summary, action items), and `metadata.json`.
- Category rules (`client:`) send a whole kind automatically; a plain tag sends meetings chosen one
  by one. Removing the tag or deleting the recording takes it out.
- The list shows an icon per mirrored recording and Details says when it was copied, or why not.
- `echo-app mirror [--status] [--force] [--json]`.
- A `mirror_metadata(rec)` hook; Studio adds the calendar event, the action items (without the
  user's private notes) and the summary's date.

Not in this change: sending action items to a tracker (Studio's `item --sent` hand-off stays as
it is, unused by the mirror), copying over SSH, and reading Drive's own meeting recordings.

## Capabilities

### New Capabilities

- `mirror`

### Modified Capabilities

- `extensions`

## Impact

`src/echo_app/mirror.py` (new), `settings.py`, `cli.py`, `extensions.py`,
`ui/window_mirror.py` (new), `ui/main_window.py`, `ui/library_view.py`, `ui/details.py`,
`ui/dialogs.py`; `src/echo_studio/__init__.py`; `tests/test_mirror.py`, `tests/test_studio.py`;
`docs/guide.md`, `docs/design.md`, `README.md`, `CHANGELOG.md`. No new dependency: hashing,
copying and locking use the standard library and Echo's own `fsutil` and `locks`; a cropped
span is cut with ffmpeg as exports already do.
