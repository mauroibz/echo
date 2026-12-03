## MODIFIED Requirements

### Requirement: Recording a meeting under way
While the next meeting has not been recorded, the Briefing's hero SHALL offer to record it now
(Record this meeting once it is under way, Record it now before), and every meeting in Coming up
not recorded yet SHALL have a Record now button. A meeting recorded this way SHALL get its title,
invitation and attendees as one recorded by itself does.

#### Scenario: Joined late
- **WHEN** "Sync de producto" started five minutes ago, was skipped, and the user opens the Briefing
- **THEN** the hero shows Record this meeting, and the recording it starts is titled "Sync de producto"

#### Scenario: Moved earlier
- **WHEN** "Roadmap review" is at 15:00 in the calendar, it begins at 14:20, and the user presses Record it now
- **THEN** the recording is titled "Roadmap review", carries its event and attendees, and nothing starts again at 15:00

## ADDED Requirements

### Requirement: Pause on the Briefing
While recording, the Briefing's hero SHALL offer Pause and, paused, Resume, as the recorder does,
and SHALL show that nothing is recorded while paused.

#### Scenario: The meeting has not begun
- **WHEN** a meeting started recording by itself at 15:00 and the others are not there yet
- **THEN** the user presses Pause on the Briefing, the clock stops and turns amber, and Resume carries on in the same recording

### Requirement: Today's passed meetings
A meeting of today whose calendar time has ended without a recording of it SHALL stay in Coming
up with Record now and without a record switch.

#### Scenario: Moved later
- **WHEN** "Cliente semanal" was at 10:00 in the calendar and is held at 16:00
- **THEN** at 16:00 it is still listed under TODAY, ended in the calendar, and Record now records it with its metadata
