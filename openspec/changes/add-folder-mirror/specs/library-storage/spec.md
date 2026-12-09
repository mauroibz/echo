## ADDED Requirements

### Requirement: A mirror is read, not written
When the data folder holds `echo-mirror.json`, Echo SHALL open it read-only: it SHALL NOT create,
change or delete anything in it, SHALL keep its search index in the cache folder, and the window
SHALL turn off recording, importing, editing, tags, notes, renaming, deleting and transcription and
say that the folder is a mirror.

#### Scenario: Reading the homelab
- **WHEN** the user points an Echo at the homelab mirror and opens a meeting
- **THEN** it can search, play and read it, Record is off, the transcript cannot be edited, and the mirror's files are unchanged
