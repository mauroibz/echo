# Design: a mirror folder

## Decisions

- **A folder, not a connector.** Echo writes to a local folder and opens no connection. A Drive
  client, `rclone`, or `scp` from a timer carries it on; the core keeps its rule of no network
  code, and the same feature serves any system that reads files.
- **Tags decide.** `mirror_tags` is a list; a rule `category:` matches any tag of that category,
  any other rule matches one tag, compared without case or accents as search does. Only the
  recording's own tags count, never its people's: a meeting must not leave because of who spoke.
- **Ready means transcribed.** A recording is copied once its transcript is done. Extensions'
  documents (a summary written later) arrive with the next pass after they are written.
- **Documents come from `bundle_parts`.** Every part an extension offers for bundles becomes
  `<key>.md`, so a new document (questions, notes) reaches the mirror with no change in the core.
  Structured data goes through one new hook, `mirror_metadata(rec) -> dict`, merged into
  `metadata.json` without replacing Echo's keys.
- **Mirror semantics.** Leaving the rule (tag removed, rule removed, recording deleted) removes
  the files Echo wrote and the folder when empty; others' files and the folder with them stay.
- **Never half a meeting.** Every file is written under a hidden name and renamed; `metadata.json`
  goes last and lists every file with its SHA-256 and size.
- **The folder must exist.** Echo never creates it, so an unmounted cloud folder is reported
  instead of silently filling the local disk underneath.
- **Change detection by the recording folder's mtime.** Every write in Echo and Studio renames a
  file into place, which touches the folder, so one `stat` says whether a recording changed.

## Decisions made while implementing

- Folder names are `<date> <title>` (the vault's note name without `.md`), with ` (<id>)` added on
  a clash; a title change renames the folder, as the vault renames notes.
- The ledger lives in the data folder (`mirror.json`), not in the mirror, so the reader sees only
  meetings; it belongs to one mirror folder and starts empty when the folder changes (the old
  folder is left as it is).
- Linked sets are mirrored as their separate recordings: a reader files meetings, and each part
  is one.
- Audio is the original when there is no crop, else the cropped span as FLAC, as Export does.
- The transcript Markdown carries passage times, so a reader can cite a moment.
- Studio's `metadata.json` keys: `meeting` (the calendar event), `action_items` (live items with
  uid, text, description, owner and owner_email, due, time and quote, context, done; never the
  private note, the tracker state or discarded items) and `minutes` (created, template, stale).
- The window passes over changed recordings 3 s after the change, over the library at start and
  every 10 minutes, and after Settings; a toast reports a new failure once, not on every pass.
- `echo-app mirror` exits 2 without a folder and tags, 1 when a recording or the folder failed.
