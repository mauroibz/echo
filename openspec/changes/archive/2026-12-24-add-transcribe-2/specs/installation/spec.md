## MODIFIED Requirements

### Requirement: Doctor self-check
`echo-app doctor` SHALL report pass, warn or fail for each prerequisite: PipeWire capture
tool, ffmpeg and the decoders needed for supported import formats, interpreter version,
lockfile sync, free disk space in the data directory, and, when the full profile is
installed, GPU visibility and presence of the pinned model
revisions. Each non-passing line SHALL state how to fix it. The command SHALL exit non-zero
when any check fails.

#### Scenario: Missing ffmpeg
- **WHEN** ffmpeg is not on PATH
- **THEN** doctor shows a failing ffmpeg line with the package to install and exits non-zero

#### Scenario: Healthy machine
- **WHEN** all prerequisites are present
- **THEN** every line passes and the exit status is zero
