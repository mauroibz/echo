## ADDED Requirements

### Requirement: Names are recognized by their sound
Echo SHALL replace a capitalized word that sounds like one known name (of the dictionary or of the
recording's own line) with that name, as a visible and reversible correction. It SHALL leave alone
common words, common first names, known names, acronyms, and words equally close to two names.
Undoing such a correction SHALL hold for that word in every recording when the name is in the
dictionary, and at that spot otherwise. No approval SHALL be asked.

#### Scenario: A new spelling of a known name
- **WHEN** "Quillén" is in the dictionary and the model writes "Kiyen"
- **THEN** the transcript shows "Quillén" underlined, with no alias entered by the user

#### Scenario: Undone once
- **WHEN** the user undoes that correction
- **THEN** "Kiyen" stays as it is in this and every other recording

## MODIFIED Requirements

### Requirement: Used when transcribing
Every transcription request SHALL carry the names in the recording's own optional line, then the
dictionary's, most recently used first up to a fixed number, and the decoder SHALL be led toward
the spelling of the uncommon ones. A passage that comes back short, looping or unsure SHALL be
transcribed again without them. The transcript SHALL record the names.

#### Scenario: Known term in a new recording
- **WHEN** "Surus" is in the dictionary and a new recording mentioning it is transcribed
- **THEN** the transcript the user sees spells it "Surus" and its provenance lists the name
