# Cohere Transcribe 2, a small model for the processor, and names by their sound

## Why

The second version of the model is out in a stable transformers release, needs no account, and does
without the Spanish adapter. On the processor the previous model took about 15 GB of memory; the new small one takes
2 to 4 GB. Names the model does not know came back spelled differently each time (one had
17 spellings in 56 recordings), so the user had to correct each spelling.

## What Changes

- The large model on a GPU, the small one on the processor; no Hugging Face token.
- The Spanish adapter, its setting and its CLI flag go, and with them peft.
- A name entered once is corrected however it was spelled, by its sound; undoing one is remembered.
- The decoder is led toward uncommon names, instead of the context sentence the model no longer takes.

## Capabilities

### Modified Capabilities

- `transcription`, `dictionary`, `desktop-app`, `installation`, `transcript-editor`

## Impact

`models.py`, `worker/asr.py`, `worker/service.py`, `transcription.py`, `dictionary.py`, `sounds.py`
(new), `data/es_names.txt` (new), `features.py`, `doctor.py`, `settings.py`, `cli_tr.py`,
`ui/dialogs.py`, `ui/transcript.py`, `pyproject.toml`, `uv.lock`, docs and tests.
