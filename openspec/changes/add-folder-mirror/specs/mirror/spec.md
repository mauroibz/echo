## ADDED Requirements

### Requirement: Tagged recordings go to a mirror folder
The user SHALL be able to choose a folder and a list of tags in Settings. A recording SHALL be
mirrored when one of its own tags equals a rule, or belongs to the category of a rule written as
`category:`, compared without case or accents; tags carried by people SHALL NOT count. A recording
SHALL be mirrored only once its transcript is done. Echo SHALL NOT create the folder; when it is
missing, Echo SHALL report it and write nothing.

#### Scenario: Automatic and chosen
- **WHEN** the rules are `exportar, client:` and three recordings are tagged `client:Acme`, `exportar` and `nota`
- **THEN** the first two are in the mirror and the third is not

#### Scenario: Unmounted folder
- **WHEN** the mirror folder is on a drive that is not mounted
- **THEN** no folder is created and the window says the folder is not there

### Requirement: A folder per mirrored recording
Each mirrored recording SHALL be a folder named after its date and title holding its audio (the
cropped span when cropped), its transcript as Markdown with speakers and times and as JSON with
passage times, one Markdown file per part extensions offer for bundles, and `metadata.json` with
the recording's id, title, date, length, language, tags, the tag that sent it, people, speakers
and every file with its SHA-256 and size. Every file SHALL be written under a temporary name and
renamed into place, and `metadata.json` SHALL be written after the files it lists.

#### Scenario: A meeting with minutes
- **WHEN** a meeting tagged `exportar` has a transcript, a summary and action items from Echo Studio
- **THEN** its folder holds `audio.flac`, `transcript.md`, `transcript.json`, `summary.md`, `actions.md` and `metadata.json` listing the other five

### Requirement: The mirror follows the library
A mirrored recording that changes SHALL be written again, only the files that differ, its folder
renamed when its title changes. A recording that loses its tag, no longer matches a rule, or is
deleted SHALL leave the mirror: the files Echo wrote SHALL be removed, and its folder when nothing
else is in it. A recording that could not be written SHALL keep its reason and be retried.

#### Scenario: Untagging
- **WHEN** the user removes `exportar` from a mirrored meeting in whose folder a reader added a file
- **THEN** Echo's files are removed and the folder stays with the reader's file only

#### Scenario: A failed copy is retried
- **WHEN** copying a recording's audio fails because the disk is full and space is freed later
- **THEN** the recording shows the failure, has no `metadata.json` in the mirror, and is complete after the next pass

### Requirement: The window shows the mirror
While a mirror is set up, the list SHALL mark each mirrored recording as in the mirror, waiting
for its transcript, waiting to be copied, or failed, and Details SHALL say which with the time it
was copied or the reason it failed, and open its folder. The window SHALL copy changed recordings
within seconds, pass over the whole library at start and every ten minutes, and say a failure
once.

#### Scenario: Tagging a meeting
- **WHEN** the user tags a transcribed meeting `exportar` with the window open
- **THEN** within seconds its folder is in the mirror and Details says since when, with a button that opens the folder

### Requirement: Mirror from the command line
`echo-app mirror` SHALL do one pass, `--status` SHALL write nothing, `--force` SHALL read every
recording again, and `--json` SHALL print the pass and each tagged recording's state. It SHALL exit
with 2 when no mirror is set up and with 1 when a recording or the folder failed.

#### Scenario: From a timer
- **WHEN** `echo-app mirror --json` runs with a folder and tags set and one tagged meeting
- **THEN** the meeting's folder is written and the output lists it with state `synced`
