## MODIFIED Requirements

### Requirement: Where extensions add
An extension SHALL be able to add command-line subcommands, setup checks, sections to a
recording's Markdown note, parts to choose for a recording's bundle (also written to mirrors),
keys to a mirrored recording's metadata, which of its files a mirror gets filtered or not at all,
Settings pages, views next to the transcript, actions to
the window, the names offered first when naming a recording's speakers, and to replace the main
window with a subclass that lays out the same parts. The window SHALL signal when a recording's
transcript is written.

#### Scenario: A view next to the transcript
- **WHEN** an extension adds a view titled "Summary"
- **THEN** a switch with Transcript and Summary appears over the transcript, and the view is told which recording is selected each time the selection changes

#### Scenario: A section in exported notes
- **WHEN** an extension returns a section for a recording and the recording is exported as Markdown
- **THEN** the note has that section after its header and before the transcript

#### Scenario: Metadata in the mirror
- **WHEN** an extension returns `{"meeting": {...}}` for a mirrored recording
- **THEN** its `metadata.json` has the `meeting` key, and the extension cannot replace the recording's `id`

#### Scenario: A private file stays home
- **WHEN** an extension returns `{"notes.json": None}` from `mirror_private` for a recording
- **THEN** the recording's copy in every mirror has no `notes.json`
