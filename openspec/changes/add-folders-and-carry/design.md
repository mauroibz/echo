# Design: folders, the send switch, carrying by hand

## Decisions

- **A folder is a path in the existing field.** `meta.json`'s `collection` holds `Agency/Acme`; no
  new field, no index column, and a library copied to another computer keeps its tree.
- **A folder holds its subtree.** Opening it, bundling it, a mirror choosing it and `echo-app list
  --collection` all mean the folder and the folders inside it.
- **Removing a folder lifts its contents one level**, so removing a level in the middle of a tree
  does not scatter a client's meetings into Recordings.
- **Empty folders are looks.** A folder made before anything is filed is kept in `collections.json`
  (`made`) beside the icons: losing that file loses empty folders and icons, never a recording's place.
- **The switch is the mirror's existing check tag**, drawn as a cloud on the row and as a named
  switch in the header. What travels between computers does not change.
- **Carrying uses the mirror's writer and layout.** One folder per recording, named by id, with the
  documents and `metadata.json`, so the same folder goes onto another Echo or into a mirror.
- **Taking in is all or nothing and keeps the id.** Files are copied to a hidden folder, checked
  against `metadata.json`'s SHA-256, and renamed into place. An id already present is a duplicate.
- **Private files stay home**, as in a mirror: the folder is meant to be put on a shared drive.

## Decisions made while implementing

- Folder names: each level is cleaned as a name was (one line, 60 characters), up to six levels and
  200 characters; spaces around `/` are dropped. `spelling` matches level by level, so
  "agency/acme/New" joins "Agency/Acme".
- The tree sorts by the folded parts, so a folder's children come right after it, before its next
  sibling (a plain string sort put "Acme X" between "Acme" and "Acme/Sales").
- The command line keeps the word collection (`echo-app collections`, `--collection`); only the
  window says folder.
- A carried recording keeps its own folder; one with none takes the folder it was dropped into.
  It is queued for transcription only when it came without a transcript.
- Taking in skips `metadata.json` and `.md` files (when `metadata.json` is there): they describe the
  copy, would go stale after an edit, and a mirror would send the stale `transcript.md` because a
  recording's own file wins over a generated one.
- A dropped folder that holds carried recordings is not asked about a folder: they keep their own.
- A `.zip` is opened into `<data>/.carry/`, refusing absolute names and `..`, and removed after the
  import, whatever happened.
- The header's switch reads the list's copy of the recording, since the player keeps the object it
  opened and a move to another folder changes what is sent.
