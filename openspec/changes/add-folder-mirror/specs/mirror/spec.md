## ADDED Requirements

### Requirement: Mirrors take every recording or the chosen ones
The user SHALL be able to list mirror folders in Settings, each with a name and either every
recording (a backup) or the chosen ones. Chosen recordings SHALL be those ticked for that mirror
(the tick is a tag, by default the mirror's name, so it travels with the recording), those filed in
the collections the mirror names, and those with a tag a rule selects: `category:` any tag of that
category, any other rule that tag, compared without case or accents; tags carried by people SHALL
NOT count. A recording SHALL be copied only once its transcript is done. Echo SHALL NOT create a
mirror's folder, and SHALL refuse a folder that holds an Echo library that is not a mirror, its own
included. A mirror written in the first form (`tags` only) SHALL read as a backup when its tags
hold `*`, and otherwise as chosen recordings whose first plain tag is the tick.

#### Scenario: A homelab and a work server
- **WHEN** the homelab copies every recording, the work server takes ticked recordings, the collection Clientes and `client:`, and four transcribed recordings are ticked, filed in Clientes, tagged `client:Acme` and tagged `nota`
- **THEN** the homelab has all four and the work server the first three

#### Scenario: Unmounted folder
- **WHEN** a mirror's folder is on a share that is not mounted
- **THEN** no folder is created and each recording it takes shows that the folder is not there

### Requirement: A mirror can take smaller audio
A mirror set to Opus SHALL receive lossless audio as Opus at 48 kb/s instead of the original file,
checked to decode to the original's length, with its `meta.json` naming the Opus file and its
`metadata.json` saying what it came from. The recording's own audio SHALL NOT change, and audio that
is already compressed SHALL go as it is. The encode SHALL run again only when the original changes.

#### Scenario: A work Drive with smaller audio
- **WHEN** a 33-minute call recorded as FLAC is ticked for a mirror set to Opus
- **THEN** the mirror holds `audio.opus` of about 14 MB instead of 75 MB, an Echo reading the mirror plays it, and the FLAC on the computer is unchanged

### Requirement: A mirror is an Echo data folder
A mirror SHALL hold `echo-mirror.json`, each copied recording as `recordings/<id>/` with the
recording's own files, and the linked sets of copied recordings in `sets/`. Files that exist only
while recording or transcribing, voiceprints, and files an extension marks private SHALL NOT be
copied. Each recording folder SHALL also hold `transcript.md` with speakers and times, one Markdown
file per part extensions offer for bundles, and `metadata.json` with the recording's id, title,
date, length, crop, language, tags, the tag that sent it, people, speakers, the device it came from
and every file with its SHA-256 and size. Every file SHALL be written under a temporary name and
renamed into place, `meta.json` after the recording's other files and `metadata.json` last.

#### Scenario: A meeting with minutes
- **WHEN** a meeting with Echo Studio's summary and action items is copied
- **THEN** its folder holds its audio, `meta.json`, `transcript.json`, `summary.json`, `actions.json` without private notes, `transcript.md`, `summary.md`, `actions.md` and `metadata.json` listing the others

### Requirement: Several computers fill one mirror
Echos on several computers SHALL be able to copy into one mirror, each writing only its own
recordings, so the mirror holds the recordings of all of them.

#### Scenario: Desktop and laptop
- **WHEN** a desktop and a laptop both copy every recording into the homelab
- **THEN** an Echo reading the homelab lists the recordings of both

### Requirement: A mirror is an archive
A copied recording that changes SHALL be copied again, only the files that differ, and files it no
longer has SHALL be removed from its copy. A recording that is deleted, loses its tag or no longer
matches a rule SHALL stay in the mirror. A recording that could not be copied SHALL keep its reason
and be retried. A recording whose folder was removed from the mirror after it was copied SHALL not
be written again until it changes, unless the mirror lost its `echo-mirror.json` or the pass is
forced.

#### Scenario: Freeing the local folder an uploader reads
- **WHEN** an uploader copies the mirror to Drive and the user deletes a recording's folder from the local mirror
- **THEN** the next pass leaves it out, Details says the copy was moved out, and an edit to the recording copies it again whole

#### Scenario: Freeing space on a laptop
- **WHEN** the user deletes a meeting on the laptop after it was copied to the homelab
- **THEN** the homelab still holds it complete

#### Scenario: A failed copy is retried
- **WHEN** copying a recording's audio fails because the disk is full and space is freed later
- **THEN** the recording shows the failure, has no `meta.json` in the mirror, and is complete after the next pass

### Requirement: The window shows mirrors
While mirrors are set up, each list row SHALL have a checkbox per mirror of ticked recordings: empty
when that mirror does not take it, ticked when the tick sends it, a bare check when a collection or
a tag does, colored by whether it is copied, still to go or failed; a click SHALL tick or untick it.
Details SHALL have the same boxes ("Send to <name>") and the row menu SHALL tick a selection. Other
mirrors SHALL mark a row only when it needs attention (a backup) or with its state (a mirror of
collections or tags). Details SHALL have a line per mirror with the time it was copied or why not,
and open its folder. The window SHALL copy changed recordings within seconds, pass over the whole
library at start and every ten minutes, and say a failure once.

#### Scenario: Ticking a meeting
- **WHEN** the user ticks a transcribed meeting's Trabajo box in the list with the window open
- **THEN** it gets the tag `trabajo`, within seconds it is in the work server's mirror, the box turns foam, and Details says since when, with a button that opens its folder

#### Scenario: Unticking a copied meeting
- **WHEN** the user unticks a meeting already copied to Trabajo
- **THEN** the tag goes, the copy stays in the mirror, and the window says so

### Requirement: Mirrors from the command line
`echo-app mirror` SHALL do one pass over every mirror, `--status` SHALL write nothing, `--force`
SHALL read every recording again, and `--json` SHALL print each mirror with its pass and the state
of every recording it takes. `--add FOLDER` with `--all`, or any of `--check TAG`, `--collections`
and `--tags`, SHALL set up a mirror (or change the one in that folder) with the checks Settings
applies, and `--remove FOLDER` SHALL stop one, leaving its contents. It SHALL exit with 2 when no
mirror is set up, a mirror cannot be added, or the recordings folder is itself a mirror, and with 1
when a recording or a folder failed.

#### Scenario: From a timer
- **WHEN** `echo-app mirror --json` runs with one mirror ticked by `exportar` and one ticked meeting
- **THEN** the meeting is copied and the output lists it with state `synced`
