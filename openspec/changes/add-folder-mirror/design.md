# Design: mirrors

## Decisions

- **A folder, not a connector.** Echo writes to a folder it can reach and opens no connection; a
  mounted share, Syncthing, a Drive client or `rclone` carries it on. The core keeps its rule of no
  network code, and one feature serves a homelab and a company's agents alike.
- **Echo's own layout.** A mirror is a data folder (`recordings/<id>/`, `sets/`) marked by
  `echo-mirror.json`. Ids do not collide across computers and each Echo writes only its own
  recordings, so several sources merge, and an Echo reads a mirror with the code it has. Readers
  that are not Echo get `transcript.md`, a Markdown file per `bundle_parts` part and
  `metadata.json` in each recording folder.
- **Tags decide, per mirror.** `*` takes everything, `category:` a whole category, any other rule
  one tag, compared as search compares tags; only the recording's own tags count.
- **Ready means transcribed.**
- **An archive (the user's choice).** A deleted or untagged recording stays in every mirror. To
  take one out, the user removes the tag and deletes its folder there.
- **Reading is read-only (the user's choice).** An Echo opened on a mirror records, imports and
  edits nothing; the computer that made a recording would undo an edit at its next copy.
- **Private files stay home, in every mirror (the user's choice).** Action items' private notes and
  voiceprints; extensions filter their files through `mirror_private`.
- **Never half a meeting.** Hidden temporary names renamed into place; `meta.json` after the files
  it describes, `metadata.json` last.
- **The folder must exist**, and one holding a library that is not a mirror is refused.
- **Change detection by the recording folder's mtime**, since every write renames into it.

## Decisions made while implementing

- Settings keep `mirrors` as a list of tables (`folder`, `tags`); `settings.py` learned to read and
  write that one shape, still a flat file.
- Studio's Ask conversations (`ask.json`) also stay home: they are the user's own questions.
- The ledger (`<data>/mirror.json`) is keyed by mirror folder; per recording it keeps each copied
  file's size, modification time and hash, so audio is copied again only when it changes.
- Files a recording no longer has (a reverted edit) are removed from its copy; the archive rule is
  about recordings, not about stale files inside one.
- Settings asked for tag rules per folder; that read as a syntax to learn. A mirror is now a
  backup (every recording) or the chosen ones: ticked with a checkbox on each row, in collections,
  or with tags. The tick is a tag (the mirror's name unless set), so it needs no new field in
  `meta.json`, syncs between computers and works from `echo-app tag`. Settings keeps the first form
  readable (`*` → backup, first plain tag → the tick). A backup marks a row only when it needs a look:
  on every row the mark would say nothing.
- A mirror can take an Opus copy (48 kb/s) of lossless audio instead of the FLAC, to keep a work
  Drive small (the user chose 48 kb/s over 32 after the size table: 26 against 14 MB an hour). The
  original is never touched and stays lossless; Opus already exists as the import's encode, so no
  dependency is added.
- `echo-app mirror --add` takes `--all`, `--name`, `--check`, `--collections` and `--tags`, so an
  assistant sets up both kinds without the window.
- A recording folder removed from the mirror whole, after it was copied, is not written back while
  the recording is unchanged (the ledger marks it `away`). The Drive setup this was built for
  uploads the mirror with `rclone copy` and then deletes uploaded folders to save local space;
  rewriting them would refill the disk every ten minutes. A folder that is there without
  `metadata.json` is repaired, and a mirror without `echo-mirror.json` (a new disk) is filled whole.
- The audio is the original file; a crop travels in `meta.json` (Echo applies it) and in
  `metadata.json` (`crop`), so a reader that wants the cropped span cuts it.
- Read-only is enforced at two levels: the window turns off what writes, and `fsutil.protect`
  makes every atomic write inside the mirror raise `ReadOnlyError` for the process. The search
  index moves to `~/.cache/echo/mirrors/<hash of the path>/`.
- The device in `metadata.json` is the host name from `platform.node()` (the core may not import
  `socket`).
- The window passes over changed recordings 3 s after the change, over the library at start, every
  10 minutes and after Settings; a toast says each failure once.
- `echo-app mirror` exits 2 without a mirror or when the recordings folder is itself a mirror, and 1
  when a recording or a folder failed.
