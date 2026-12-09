## ADDED Requirements

### Requirement: Recordings carried from another Echo
Importing SHALL take in, whole, a recording folder another Echo wrote (by copying out, from a mirror,
or straight from a data folder), each one found inside a folder given, and those inside a `.zip`.
It SHALL keep the recording's id, title, date, folder, tags, transcript, edits, speakers, markers
and an extension's files, and SHALL NOT take in `metadata.json` or the Markdown documents written
for other readers. Every file SHALL be checked against the SHA-256 in `metadata.json` (or the audio
against `meta.json`'s hash) and the recording SHALL appear only once all of it is in place; one that
fails SHALL leave nothing behind. A recording whose id is already present SHALL be a duplicate and
left alone, and one still being recorded SHALL be refused. A `.zip` SHALL be opened into the data
folder, refusing names that would land outside it, and removed afterwards.

#### Scenario: A download cut short
- **WHEN** a carried folder's audio is shorter than the file `metadata.json` lists
- **THEN** the import is refused naming that file, and the library has nothing new

#### Scenario: Brought twice
- **WHEN** the same carried folder is imported again
- **THEN** it is reported as already in the library and the first copy is unchanged
