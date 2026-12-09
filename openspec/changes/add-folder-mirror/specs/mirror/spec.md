## ADDED Requirements

### Requirement: Mirrors take recordings by tag
The user SHALL be able to list mirror folders in Settings, each with rules: `*` takes every
recording, `category:` every recording with a tag of that category, any other rule recordings with
that tag, compared without case or accents; tags carried by people SHALL NOT count. A recording
SHALL be copied only once its transcript is done. Echo SHALL NOT create a mirror's folder, and
SHALL refuse a folder that holds an Echo library that is not a mirror, its own included.

#### Scenario: A homelab and a work server
- **WHEN** the homelab's rule is `*`, the work server's is `exportar, client:`, and three transcribed recordings are tagged `client:Acme`, `exportar` and `nota`
- **THEN** the homelab has all three and the work server the first two

#### Scenario: Unmounted folder
- **WHEN** a mirror's folder is on a share that is not mounted
- **THEN** no folder is created and each recording it takes shows that the folder is not there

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
While mirrors are set up, the list SHALL mark each recording a mirror takes as copied, waiting for
its transcript, waiting to be copied, or failed (with several mirrors, the one that needs
attention), and Details SHALL have a line per mirror with the time it was copied or why not, and
open its folder. The window SHALL copy changed recordings within seconds, pass over the whole
library at start and every ten minutes, and say a failure once.

#### Scenario: Tagging a meeting
- **WHEN** the user tags a transcribed meeting `exportar` with the window open
- **THEN** within seconds it is in the work server's mirror and Details says since when, with a button that opens its folder

### Requirement: Mirrors from the command line
`echo-app mirror` SHALL do one pass over every mirror, `--status` SHALL write nothing, `--force`
SHALL read every recording again, and `--json` SHALL print each mirror with its pass and the state
of every recording it takes. It SHALL exit with 2 when no mirror is set up or the recordings folder
is itself a mirror, and with 1 when a recording or a folder failed.

#### Scenario: From a timer
- **WHEN** `echo-app mirror --json` runs with one mirror for `exportar` and one tagged meeting
- **THEN** the meeting is copied and the output lists it with state `synced`
