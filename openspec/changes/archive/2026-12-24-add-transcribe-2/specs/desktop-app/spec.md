## MODIFIED Requirements

### Requirement: First run
On first launch Echo SHALL show a single welcome screen to choose the microphone with a live level
meter and, when transcription is installed but the models are missing, to download them with a
progress bar, with no account needed. Skipping it SHALL
leave a fully working recorder.

#### Scenario: Skip the download
- **WHEN** the user closes the welcome screen without downloading the models
- **THEN** recording works, and transcription actions explain how to download the models

### Requirement: Settings and setup check
Settings SHALL fit on one page: data folder, sample rate, mono or stereo, automatic transcription,
and worker idle time. A "Check setup" dialog SHALL show the doctor results with
fixes.

#### Scenario: Change sample rate
- **WHEN** the user sets the sample rate to 44.1 kHz
- **THEN** the next recording uses 44.1 kHz
