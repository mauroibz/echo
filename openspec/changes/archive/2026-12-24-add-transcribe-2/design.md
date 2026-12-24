# Design

Measurements are in `docs/design.md`, Transcription.

- **Two models, chosen by device.** The large one is too slow on a processor. A GPU profile downloads
  both, so the fallback to the processor still works.
- **No streaming.** The streaming models measured differ from the large model two to three times as
  much as the small one does, and a finished recording gains nothing from it.
- **bfloat16 or float32 on the processor, never int8.** Every int8 variant changed 18 to 21% of the words.
- **Correction by sound after the model, plus a push on the decoder.** The sound rule does most of the
  work, on a copy, visibly and reversibly. The push recovers mentions the rule cannot see.
- **Dependencies.** transformers 5.27 brings httpx2, httpcore2, truststore, kernels and tomlkit through
  huggingface-hub 2; peft, accelerate, psutil, httpx, httpcore and certifi leave. Echo adds none itself.

## Decisions made while implementing

- The heard spelling is not stored as an alias: the sound finds it again, and the worker does not
  write the user's configuration file while Settings may have it open.
- An undone sound correction goes in the entry's `never` list. When the name came only from the
  recording's line there is no entry, so only that spot is remembered.
- Common first names are neither pushed nor corrected, and words of one or two tokens are not pushed:
  both turned nicknames into full names.
- Only passages that loop get a beam search or language detection; short ones gained nothing.
- transformers' `sequence_bias` runs one tensor operation per name and token, so the push is an own
  logits processor over a table.
