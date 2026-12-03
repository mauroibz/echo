## MODIFIED Requirements

### Requirement: Speaker changes in a call
In a recorded call, each track SHALL be transcribed from its own audio and the passages of both
merged in order of time, each passage on the side of its track, and every passage of the
microphone SHALL be the user's unless the user said, in Settings or for that recording, that
others speak at their microphone; then the microphone's voices SHALL be told apart like the
computer audio's. Passages of the computer audio
SHALL be cut where someone other than their main voice speaks for at least a second, by the
segmentation model run on the computer audio alone. A passage that repeats what the other track
says at the same time SHALL be left out of the text, recognized by its words and not by any level
tied to a microphone or computer. A call whose two tracks hold the same sound SHALL be transcribed
and labeled like a recording from one microphone.

#### Scenario: The user speaks over someone on the call
- **WHEN** a person on the call talks for ten seconds and the user says "¿y eso cuándo?" over the middle of it
- **THEN** the transcript has the person's ten seconds whole and the user's words as a passage of their own, labeled as the user

#### Scenario: A cough while muted
- **WHEN** the user coughs while someone on the call is talking
- **THEN** the other person's passage is transcribed from the computer audio alone, without the cough

#### Scenario: Two people on the call
- **WHEN** one person on the call answers another inside what the planner made one passage
- **THEN** the answer is a passage of its own with the second person's label

#### Scenario: The user's voice comes back from the call
- **WHEN** the other side's speakerphone sends "mandamos el presupuesto el viernes" back into the computer audio while the user says it
- **THEN** the transcript has it once, as the user's

#### Scenario: Others in the room at the microphone
- **WHEN** the user turns off "Only me at the microphone" for a call where a colleague beside them spoke too, and transcribes it again
- **THEN** the colleague is a speaker of their own on the user's side

#### Scenario: Both tracks recorded the microphone
- **WHEN** a call was recorded with the same sound on both tracks
- **THEN** it is transcribed and labeled as from one microphone
