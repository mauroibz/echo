## MODIFIED Requirements

### Requirement: Model provenance
Each transcript SHALL record the model repository and revision used, the language, the creation
time, and the names given to the model, if any.

#### Scenario: Inspect provenance
- **WHEN** a transcript is created with names in the dictionary
- **THEN** its stored data names the model's revision and those names

### Requirement: Runs on the installed device with stated speed
Transcription SHALL run on the device of the installed profile (CUDA, ROCm or CPU) with the same
passage planning and output format: the large model on a GPU, the small one on the processor, also
when a GPU profile falls back to it. The small model on the processor SHALL agree with itself on a
GPU at 99% of words or better. Echo SHALL download only the models the profile can use, and SHALL
tell the user the expected transcription speed on this computer, measured from completed jobs,
before they queue long recordings.

#### Scenario: First transcription on CPU
- **WHEN** a 10-minute recording is transcribed on the `cpu` profile
- **THEN** it completes with the small model and the same passage structure as on GPU, and afterwards
  the welcome screen and doctor show the measured minutes per hour of audio

#### Scenario: The GPU is taken
- **WHEN** another program holds the GPU's memory and a transcription starts
- **THEN** it runs on the processor with the small model, already downloaded

### Requirement: Language per recording
Each transcription SHALL use the recording's language, defaulting to the global setting. The
available languages SHALL be those the pinned models support.

#### Scenario: English voice note
- **WHEN** the user sets a recording's language to English and transcribes it
- **THEN** the transcript is English and records that language
