# Echo design

How Echo is built and why. The README covers installing and using it; `openspec/specs/` holds
the behavior each part must keep, and `openspec/changes/archive/` the reasoning behind each
change.

## Principles

- **No lost audio.** Audio never passes through the UI process. Whatever bytes reached the disk
  are recoverable, whichever process dies.
- **Plain files are the truth.** Every recording is a folder. The SQLite index is a cache that
  can be rebuilt from the folders at any time.
- **Lean.** A few features done completely, defaults that work, and a short dependency list
  whose every entry has a reason.
- **No root, no surprises.** The install touches only the clone and the user's home, and gets
  the same hash-locked packages on every machine.
- **Local.** Echo sends nothing anywhere; the one connection it opens is the model download.
  Features that need a language model or a cloud service belong to an extension (see
  Extensions), not to Echo.

## Processes

| Process | Started by | Job |
|---|---|---|
| Window (`echo-app`) | the user | Library, controls, player, editor. Never imports torch. |
| Recorder supervisor (`echo-app _recorder ID`) | the window or the CLI, detached | Runs `pw-record` for one recording and finalizes it. |
| `pw-record` | the supervisor | Writes raw PCM to disk. |
| Transcription worker (`echo-app _worker`) | on demand, one per user | Loads the model on the GPU, works through queued recordings, exits when idle. |

Each of the first three can die without losing audio. The window talks to the supervisor
through files only: commands (pause, resume, stop) are one-line files in `takes/commands/`, read
on every 0.1 s tick, and the supervisor answers in `status.json`, a heartbeat written twice a
second with the random token it also put in `session.json`. A supervisor is alive while its
heartbeat is under 3 seconds old, carries the session's token and its process exists; nothing
reads `/proc`. A heartbeat that stops is given 10 seconds before recovery treats the supervisor
as dead, and recovery never touches a recording whose supervisor process still holds the
recording lock. The previous version's signals are still accepted, and a recording it started
(no token) is still stopped with a signal. All audio device access goes through
`audio/backend.py`; PipeWire is the only backend so far, and the tests use a command backend
that runs `tests/fake_capture.py` in place of `pw-record`. Locks are `locks.py`: `flock` on
POSIX, `msvcrt.locking` on Windows. Every action in the window is also a CLI command (`echo-app record`, `transcribe`,
`import` and so on), which is how the core is tested without a display.

## Storage

```
~/.local/share/echo/
  library.sqlite                  index with FTS5 search (rebuildable cache)
  recordings/<id>/                id = creation time + 4 hex digits
    meta.json                     title, source, created, duration, sha256, crop, gaps, markers,
                                  tags, notes, language, context line
    takes/take-NNN.raw            raw PCM, only while recording or awaiting finalize
    session.json, status.json     supervisor state and heartbeat, only while recording
    audio.<ext>                   recorded FLAC, the imported file byte for byte, or the sound
                                  of an imported video (meta.json's extracted_from names it)
    transcript.json               model output with passage times (replaced per run)
    transcript.corrected.json     the model output with dictionary corrections, each logged
    transcript.edited.txt         the user's text; the transcriber never writes it
    transcript.voices.json        each passage's voiceprint, for reassigning from "Said by" fixes
    transcript.relabeled.json     speakers reassigned from the fixes, read over transcript.json
    transcribe.requested          job marker with options
    transcribe.progress.json      written by the worker while it runs
    transcript.partial.json       finished passages, for resuming after a crash
    transcribe.error              last failure
  sets/<set id>.json              a linked set: title and member ids in order
  mirror.json, mirror.lock        what was copied to each mirror, per recording (a cache)
```

Writes are atomic (temporary file, fsync, rename, fsync of the folder). Crop is stored as in
and out points in `meta.json`; the original audio is never changed. Deleting moves the folder
to the desktop trash.

A linked set (voice notes that are one message) is a file of its own rather than a field in each
member's `meta.json`: the member order lives in one place, reordering rewrites one small file
instead of several, and a recording folder still moves on its own. Members that are missing are
skipped, not removed, so a recording restored from the trash rejoins its set. A recording is in
one set at most; if two files claim it (a sync conflict), the newer file wins and the older
claim is dropped when that file is next written.

## Recording

1. `echo-app record` takes a per-data-folder lock (one recording at a time) and starts a
   detached supervisor, which runs `pw-record --raw` into `takes/take-001.raw`.
2. The supervisor fsyncs the take every 2 seconds and writes `status.json` on each state change
   and twice a second, also while it finalizes. Pause, resume and stop are command files; each
   resume starts a new take.
3. A marker is a `mark` command; the supervisor stores the position in the captured audio
   (bytes so far across takes, so pauses and gaps are excluded) in `session.json`, and
   finalize, also after a crash, copies the markers into `meta.json`.
4. If capture dies, the supervisor restarts it into a new take with backoff and records the gap.
   After repeated failures on the chosen input it falls back to the default input and says so.
   It warns when the take stops growing and refuses to start with less than 1 GB free.
5. On stop, the takes are encoded to FLAC. The FLAC is kept only if it decodes to exactly the
   captured PCM (sha256 of the decoded samples); then the takes are deleted. Any failure leaves
   the takes in place and the recording marked "needs attention".
6. On startup the window and `echo-app recover` look for interrupted recordings: a live
   supervisor is reattached, a `pw-record` still writing its take without a supervisor is
   adopted (its process exists and the take was written within 3 seconds), and if everything is
   dead the takes are finalized.

Measured PipeWire behavior this relies on: SIGINT and SIGTERM flush everything; a SIGKILL of
`pw-record` loses at most its 4 KB buffer (about 40 ms); a missing or unplugged target falls
back to the default input; `stream.capture.sink=true` captures what the computer plays.

Before recording, a low-rate `pw-record` stream drives the level meter while the window is
shown. After four seconds of exact digital silence Echo says so, because a connected
microphone with its gain up never produces it: in the input's name under Record (and on the
meters), since a noise gate makes that silence in every pause and a line of text appearing
under the controls moved them; the welcome screen shows the full advice under its meter.

The gain slider sets the source node's own volume through `wpctl` (WirePlumber, installed with
PipeWire), the value the desktop's sound settings show. Echo does not scale samples itself:
PipeWire applies the volume before any reader, so the recording, the meter and other programs
all get the same input, and nothing about the recorder or its crash guarantees changes. `wpctl`
takes node ids, which change when a device returns, so the id is looked up by node name and
looked up again if setting fails. Monitors ("Computer audio") get no slider: their volume is the
speakers'. Up to 150%, PipeWire's software boost; past it there is mostly noise and clipping.

### Recording a call

With "Computer audio" on, the supervisor runs a second `pw-record` with no `--target` and
`stream.capture.sink=true`, which WirePlumber links to the default output's monitor and moves
when the default output changes. Reading a source or a monitor takes nothing from other
programs, so the call app keeps its microphone and its sound. The two captures form a pair of
takes, `take-NNN.raw` (the input) and `out-NNN.raw`, started together and stopped together
(signalled at the same moment from two threads; a capture frozen hard enough to ignore SIGINT
takes up to 5 s to kill, and the heartbeat goes on meanwhile so nothing takes the supervisor for
dead). If either dies or stalls, both end and a new
pair starts, and the gap is noted once; restarting only the failed one would leave the other
running across the gap with nothing to align it by. If the computer audio cannot start at all,
the input records alone with a warning. A crash adopts whichever captures still run; if only
one half survived, it is stopped and a new pair started. Elapsed time and markers keep counting
the input alone.

Measured on the development machine:

- Two captures on different devices (a USB microphone, a webcam microphone, the USB output's
  monitor and an HDMI output's monitor) grew by exactly the same number of samples over 300 s,
  47,998.27 per second each: PipeWire runs all streams on one graph clock and resamples each
  device into it. There is no drift to correct.
- The start can differ: a device woken from suspend began 299 ms after the others. Two captures
  started back to back on one output landed a click on the same sample in three runs of five
  and one 512-frame quantum (10.7 ms) apart in two, and in every run the files differed in
  length by exactly that offset, because SIGINT stops both in the same quantum.
- An idle output's monitor still delivers continuous silence, so the stall check works as is.
- WirePlumber remembers where the user moved a stream, keyed by its application name, and moves
  later streams of that name there. Both captures were "Echo", so moving the microphone to a noise
  gate's virtual source moved the computer audio there too and a call's tracks became one.
  The computer-audio capture is "Echo computer audio" (node `echo-recorder-computer`).

So a pair the supervisor stopped together (pause or stop, both running; marked `"align":
"end"` in `session.json`) is aligned at its end, which is exact whatever the startup delays
were; any other pair (one capture died first, or a crash) is aligned at its start, off by at most
the startup delay. The shorter take of a pair gets silence; nothing captured is trimmed. When
that silence goes on the input, markers and gap notes move with it.

Finalize interleaves the pairs into one two-channel FLAC (the input on channel 1, the computer
audio on 2) with `array` slices, an hour in 1.0 s, and verifies it as any recording: the hash of
the PCM fed to the encoder must match the decoded file. One file keeps crop, export, hashing and
"originals are never altered" unchanged. `meta.json` gets `channels: 2` and `tracks: ["mic",
"computer"]`; a two-channel file without `tracks` (an imported stereo file) is one source.
Playback, the waveform and the worker mix a call by summing the channels (`pan`), not by
ffmpeg's `-ac 1`, which averages them and would put each side 6 dB below its recorded level;
playback sends the sum to both ears through the limiter already used for the volume boost.

## Import

Files are probed with ffprobe, copied to a staging file, verified by hash and renamed into a new
recording folder unchanged. Duplicates are found by hash. WhatsApp names (`PTT-…`, `AUD-…`,
"WhatsApp Audio/Ptt … at/a las …", 12-hour and Spanish variants) give the recording its date.

A file with a real video stream (cover art, an attached picture, does not count) is imported as
its sound; the extension only decides which files a folder search considers. The track is the
one marked default, else the first: OBS's track 1 is the mix of every source and the others are
optional stems, so taking more would repeat voices. The format is decided, never asked:

| Track | Stored as | How |
|---|---|---|
| AAC, Opus, MP3, Vorbis, FLAC | `.m4a`, `.opus`, `.mp3`, `.ogg`, `.flac` | copied, no re-encoding |
| PCM | `.flac` | encoded, lossless |
| anything else (AC-3, E-AC-3, ALAC, WMA, …) | `.opus` | encoded at 128 kb/s, at most stereo |

Re-encoding a lossy track could only lose quality, so it is copied whenever an audio container
takes it; PCM stays lossless; for the rest Opus at 128 kb/s is transparent for speech. ffmpeg
writes to the staging folder, and a copy is verified by the packet hash of the source track
against the result (`-f streamhash`) or, when the container reframes the packets (ADTS AAC from
MPEG-TS into `.m4a`), by the hash of the decoded samples (`-f hash`); an encode must decode to
the source's length within 0.5 s. The video's own sha256, name, size, track number and method
go into `meta.json` as `extracted_from`, and duplicates are found by either hash, so a video
dropped twice is recognized before ffmpeg runs. The video is only read.

Measured on a 40-minute OBS meeting (H.264 with AAC 48 kHz stereo at 192 kb/s, 1.0 GB, file in
the page cache): `echo-app import` took 1.7 s from start to recording, of which hashing the video
0.7 s, copying the track 0.3 s and verifying 0.7 s; the result is a 57 MB `.m4a` with the same
2374.72 s. Hashing the decoded samples of that track takes 1.2 s. Transcribing it on the development GPU
took 57.6 s (model load included) and gave 124 passages, about 6,500 words and four speaker
clusters of 58, 48, 17 and 1 passages.

Watched folders (`watch_dirs` in settings) are scanned by `watch.py`, from the window (a
`QFileSystemWatcher` per folder with a 2-second debounce, plus a full look at start and every
five minutes) or from `echo-app import --watch` (polling). A file is imported once its size and
modification time have stayed the same for 3 seconds. `<data>/watch.json` remembers per folder
which files were handled, by size and modification time so they are not hashed again, and which
failed and why; a failure is reported once and retried only when the file changes. With
`watch_collections` on, each folder directly inside a watched one is scanned too and its files are
filed in a collection of its name; it is off by default because a phone's or a recorder's sync
folder has subfolders nobody meant as collections, and one level only for the same reason.

## Transcription

Model: [Cohere Transcribe](https://huggingface.co/CohereLabs/cohere-transcribe-03-2026)
(2 B parameters, about 4.2 GB in bf16) with the
[Surus Spanish LoRA adapter](https://huggingface.co/surus-ai/cohere-transcribe-spanish-MegaASR)
through PEFT. Both are pinned to commit hashes in `src/echo_app/models.py`, loaded from
safetensors only, without `trust_remote_code`, and with the Hugging Face hub offline at run
time.

1. ffmpeg decodes the audio (honoring crop) to 16 kHz mono.
2. silero-vad finds speech (threshold 0.4, 300 ms minimum silence, 100 ms padding).
3. Speech is planned into passages of at most 28 seconds, cut at the widest pause and preferring
   passages of 8 seconds or more. Paragraphs start at pauses of 2 seconds or more, after 90
   seconds of speech at the next half-second pause, and always after 150 seconds.
   With the speaker models, a passage is then cut where someone interrupts its main voice
   (see Speakers).
4. Passages are transcribed in batches of 8, halving the batch on GPU out-of-memory. Finished
   passages are saved as they complete, so a restarted job resumes where it stopped.

Each recording has a language (`meta.json`, else the default in settings), stored in the request
and the transcript. The model's tokenizer has tokens for about 180 languages, but the pinned
processor accepts 14; `models.PROCESSOR_LANGUAGES` mirrors that list so the window can offer it
without importing transformers, and a test compares the two. The Spanish adapter is applied to
Spanish only, Spanish and English have a style sentence, and the others get only the dictionary's
context. Chinese and Japanese passages are joined without spaces and their words are counted as
two characters each for the short-output check.

The model's decoder accepts text in its context slot, though the model card does not say so.
Echo puts a style sentence there ("El texto que sigue está escrito en español correcto, con
mayúsculas, tildes y signos de puntuación."). In one 102-passage test chapter it cut the
passages transcribed without punctuation from 48 to 1. Naming people and terms there also fixes
their spelling. If a passage comes back implausibly short (under 0.4 words per second), it is
retried with the style sentence only, then with no context, so context can never silently drop
speech. The same happens when the model was very unsure of a passage (mean token log-probability
below -0.5; ordinary passages measured -0.01 to -0.17): with the dictionary's sentence in the
context, one 8-second passage came back as a confident-sounding fragment ("Debido a que no se
puede", -1.17) that had enough words to pass the first check, and the retry recovered the
sentence. The more confident text is kept, unless it is a loop: the same one to three words six
or more times running. A meeting on 2026-10-28 had one word and a period forty times where
another run wrote the sentence, and an unsure passage whose retry, "Y, y, y, y, …", won for being more
confident and no shorter. A phrase of four to eight words four or more times running is a loop
too, and so is more than 8 words a second (fast Spanish is about 4): on a call of 2026-12-03 a
2.6 s turn on a speakerphone came back as a six-word phrase ending in an attendee's name nine
times. Over the 11,185 passages of the user's library these two rules caught 31 more, all of
them loops, many of them the context sentence's names or the style sentence itself. A loop is
retried like a short passage, a retry that loops is never kept, and one that stays is cut down
to two repetitions and flagged `loop`.

Each passage in `transcript.json` (version 2) carries `flags` and its `logprob`: `retried`
(the kept text came from a retry), `short` (still short after the retries), `loop` (see above)
and `low` (more than 1.5 standard deviations below the recording's mean log-probability,
computed when the job ends; fixed thresholds do not carry over between microphones). Asking `generate` for the scores cost
1.3% of GPU time on a 20-minute recording. The editor shades a flagged passage while its text is
still the model's, using the same alignment as the margin, so editing it clears the mark.

### Dictionary

`~/.config/echo/glossary.toml` holds people and terms, each with a canonical spelling,
aliases and when it was last used. It is applied in two layers, both driven by the app:

- **In the model.** Every request builds a context sentence: the recording's optional line
  ("who is speaking, what about"), then "Personas: … Términos: …" with the most recently used
  entries first, cut at about 120 tokens. It is stored in `transcribe.requested`, so the worker
  needs nothing new, and recorded in the transcript. The short-output retry described above is
  the safety net against a sentence that breaks a passage.
- **After the model.** The corrector replaces recorded aliases, and multi-word names within a
  0.9 similarity ratio, in a copy (`transcript.corrected.json`), logging each replacement so
  the editor underlines it and can undo it; undone spots are kept in that file and never
  corrected again. A single common word is never replaced. It runs in the worker after each
  job and in the window whenever the dictionary changed, so a new alias reaches old
  transcripts without re-transcribing. It never runs on text the user edited.

Entries are learned, not typed. On each save of an edit, the edited words are aligned with the
model's (difflib on folded words). A replacement of one to three words is offered as a chip
under the editor when its new spelling is capitalized away from a sentence start, or when the
same replacement was made in another recording (counted in `~/.local/state/echo/
candidates.json`). Pure case or accent fixes of the 5,000 most common Spanish words are
ignored ("como" to "cómo"). Declining mutes the word. Capitalized words typed into a title are
offered the same way.

The stock feature extractor needs librosa; Echo subclasses it to use transformers' own Slaney
mel filterbank, which matches librosa to within 4e-9 and keeps librosa, numba, scipy and
scikit-learn out of the environment.

The queue is the marker files in each recording folder. One worker per user holds a lock in the
runtime directory; if the user switches data folders, the worker hands over through a
`worker.wanted` file, because the GPU holds one model at a time. The worker exits after a
configurable idle time to free GPU memory.

Measured on a 10 GB desktop card of the RTX 30 series: 20 minutes of speech in 18 seconds and
32 minutes in 23 seconds, including model load.

GPU memory, measured on that card with 28-second passages: the weights take 3.9 GB, and the
model peaks at 4.4 GB with one passage per batch and 5.0 GB with eight (the default), plus
about 0.4 GB the driver keeps. The engine halves the batch when memory runs out. With less than
4.8 GB free when the model loads, or on a card without native bfloat16 (older than the RTX 30
series, where emulated bfloat16 is slower than the processor), it loads on the processor
instead, and it does the same if loading on the GPU runs out of memory. The CUDA build of torch
runs on the processor too, so this needs no second install; the installer still picks the
processor build for cards under 6 GB, which is 4 GB smaller.

### On the processor

The same model runs on the CPU with the same planning and output. The engine there uses int8
weights for the linear layers (dynamic quantization; the LoRA layers stay float), one thread
per physical core, and batches of four passages when 6 GB of memory are free. Measured on a
6-core desktop processor (with AVX-512 BF16) against the GPU output on the same passages, with word
agreement in parentheses (lower case, punctuation ignored):

| Recording | GPU | float32 | bf16 | int8 | int8, batch 4 |
|---|---|---|---|---|---|
| 6.4 min, own microphone | 134× | 5.0× (99.90%) | 9.8× (100%) | 13.5× (99.90%) | 17.1× (99.90%) |
| 20.7 min, audiobook chapter | 164× | 5.4× (99.93%) | 9.8× (99.97%) | 13.9× (99.20%) | 19.1× (99.17%) |
| 62.3 min, four chapters | 176× | 5.3× (99.84%) | 9.5× (99.96%) | 13.3× (99.06%) | 16.8× (99.02%) |

Speeds are seconds of audio per second of recognition; speech detection adds about 25 s per
hour of audio on either device, and loading the model 3 s (GPU) or 9 s (CPU, quantizing). With
11 threads instead of 6, float32 was slower (4.6× against 5.4×): hyperthreads share the vector
units. So an hour of audio takes about 50 seconds on the GPU and four to five minutes on this
processor.

The rule was to keep the fastest configuration that agrees with the GPU on at least 99% of
words on all three recordings; int8 with batches of four is it. Most of its differences are
punctuation, and in several places it kept words the GPU run dropped. bf16 agrees more closely
(99.96% or better) at half the speed and needs a CPU with native bf16 (AVX-512 BF16 or AMX);
it is the choice if the remaining int8 differences turn out to matter in daily use.

### Passage times for edited text

The editor, the margin times, follow-along and the timed exports (SRT, VTT, JSON, "copy with
timestamps") all need to know which passage a piece of the shown text belongs to, also after the
user has edited it. `align.py` aligns the folded words of the model text and the shown text with
difflib; each passage starts at the first of its words that still matches, a passage whose words
were all deleted is dropped, words added after a paragraph break belong to the next passage, and
a start that would go backwards (a sentence moved elsewhere) is ignored. While the user types,
the alignment is redone 0.4 s after the last keystroke.

Tags are stored as typed in `meta.json` and compared folded (case and accents ignored), like
the search. The index (schema 2) has a `tags` table and puts the notes in the full-text body;
a schema change drops and rebuilds the index, so older installs pick both up on first start.
A tag's category is the text before its first colon (`client:Acme`), with text on both sides;
nothing about categories is stored apart from the tags, so there is nothing to migrate or keep
in sync. `#client:` matches the folded prefix `client:` in the `tags` table, so a plain tag
named `client` is not in the category. Markdown exports write `#client/Acme`, the nested form
Obsidian reads, since colons are not allowed in its tags.

Search by speaker uses two more tables (schema 4): `spoken`, full text of what each named speaker
said in each recording (the shown text, edited or corrected, cut into passages with
`align.cues` as the exports do), and `speakers`, who speaks where and for how long. Both come
from `meta.json` and the transcripts, so a rename or an edit re-indexes with the folder. `@ana`
is matched against the few names in `speakers` in Python (each `_`-separated word the start of
consecutive words of the folded name) and then filtered in SQL by exact names; with words, the
words must match `spoken` rows of those people, and FTS5's `snippet()` gives the line shown under
each result. The window passes the speaker numbers to the transcript, whose find keeps only
matches inside their passages. Only named speakers are indexed: "Speaker 2" is not a person.

People are everyone in the dictionary's people, everyone with a profile and every name given to
a speaker. A profile (notes and tags) is a file per person in the data folder's `people/`, since
notes about a person are the user's content and belong with the recordings they describe; one
file each keeps two machines editing different people apart, and an empty profile has no file.
Aliases stay in the dictionary, where transcription reads them, and voices in `voices.json`; the
People window edits all three. The index reads the profiles' tags into `person_tags` (schema 5)
on every sync, as it does the few set files, and a tag filter matches a recording that carries
the tag or where someone who carries it speaks. The voice sample plays the person's longest
passage in their latest recording through a `Playback` of the window's own.

### Speakers

After recognition the worker labels passages by speaker, on the processor: a voice embedding per
passage of 1.5 s or more (WeSpeaker's ResNet34 trained on VoxCeleb, Apache-2.0, a pinned 27 MB
ONNX file run with onnxruntime), Kaldi filterbank features computed in numpy (they match
torchaudio's `kaldi.fbank` to 1e-3), and agglomerative clustering on the cosine distance between
cluster centroids, stopping at 0.35. Shorter passages take the previous speaker; a "speaker" with
under 8 s of speech joins the nearest one; a recording with one speaker gets no labels. Each
speaker change starts a paragraph. The transcript keeps each speaker's centroid, and naming a
speaker stores it as that person's voice (`voices.json` next to the dictionary), so a later
recording suggests the name (see "One speaker per person" below for when).

Measured on conversations built from nine LibriVox readers (two to four speakers, 10 minutes
each), also passed through one shared phone-band, 12 kb/s Opus and noise channel: every
threshold from 0.30 to 0.55 found every speaker count and assigned all speech correctly; with
the shared channel, errors began at 0.60. Single-speaker recordings, the user's own desk
microphone among them, stayed one speaker even at 0.15. Chapters read by the same reader
measured 0.956 or more between centroids, different readers 0.72 at most. Embedding runs at
about 120× real time on a 6-core CPU. Labels are per passage, so a passage that straddles a turn
(the planner joins speech across pauses under 2 s) would get one speaker: in a two-reader test
with quick turns that was 27 s of 165 s, and a short interruption inside a long paragraph was
never labeled. The cuts below are for that.

Before recognition, right after speech detection, a segmentation model (pyannote's
segmentation-3.0, MIT, as exported to ONNX by onnx-community, 6 MB, pinned, run with
onnxruntime like the embedding model) looks at each planned passage in 10 s windows every 2.5 s
and says, every 17 ms, which of up to three local speakers talks, two at once included. Local
speakers are numbered afresh in each window, so each window's are matched to the earlier ones on
their overlap; a frame is a speaker's when 40% of the windows over it say so. The passage's
main voice is the local speaker with the most frames, and anyone else for 0.4 s or more (spans
under 1 s apart joined) is cut out (`speakers.interruptions`, `planning.cut`): each cut goes to
the quietest point within 0.25 s outside the span, which for an interruption in a pause is the
pause, and the piece becomes a passage marked `interrupting`. The model then transcribes it like
any other passage, so the interruption has its own text, and the editor, exports, search,
merges and fixes need nothing new. The spans are kept in the partial file (`turns`) next to the
speech regions, so a resumed job plans the same passages; a partial file from before has none
and is finished uncut. Clustering is as before; an `interrupting` passage that clustered with
the voice around it, or was too short to embed, takes the nearest other speaker on its track by
its embedding (from 0.4 s of audio), or the only other one. Without the segmentation model, or
for a monologue, nothing is cut.

Measured on conversations built from 20 Spanish readers of Multilingual LibriSpeech (two or
three speakers, about 6.5 minutes each, an interruption of 0.5 to 2.5 s every 4 to 14 s, in a
pause or over the speaker, clean or through a room channel; ten readers to tune, ten to test).
On the held-out half (52 minutes, 216 interruptions), labeling per passage at 0.4 showed 5% of
the interruptions as someone else and labeled 88% of the speech right; with the cuts and 0.35,
68% and 92%, at about two wrongly cut pieces per 10 minutes. Interruptions under a second in a
pause are mostly missed (7 of 25). At 0.4, two speakers merged into one in three of eight tuning
conversations; at 0.35, in one. Twenty six-minute monologues, clean and through the room
channel, stayed one speaker at 0.35. Larger embedding models (WeSpeaker ResNet293, CAM++) were
no better there. Segmentation and embeddings together run at about 78× real time on a 6-core
CPU. Details in `openspec/changes/add-speaker-turns/design.md`.

A recorded call is transcribed track by track (`Worker._passages`): speech is detected on the
microphone and on the computer audio separately, each track is planned into passages from its own
audio, and the passages are merged in order of time, each keeping its track. The speech model
hears a passage from its own track, never the mix, so a cough on the user's microphone while
they are muted in the call stays out of the other side's words, and two people talking at once
both keep their words (their passages overlap in time). The side of a passage is the track it
came from, a fact rather than a guess: before this, the mix was transcribed and each passage
given to a side by comparing the tracks' loudness, which on a real 77-minute call put 26 of 343
passages on the wrong side (10 after measuring each track against its own usual level), and a
remark said over someone took their words with it. Only the computer audio is cut for
interruptions, by the segmentation model on that track alone and from a second: on a real
20-minute call, 0.4 s made 276 passages of 60, 115 under 1.5 s and 25 heard as "Gracias."
(backchannels, breaths and line noise are turns too), against 122, 6 and 1 from 1 s. The
microphone has the user alone and is not cut. A change of side always starts a paragraph. A call
whose two tracks are one sound (at the same level in 30% of the speech frames) is transcribed and
labeled as from one microphone. Details in `openspec/changes/transcribe-call-tracks/design.md`.

The other side's speakerphone can send the user's voice back into the computer audio, and
without headphones the microphone hears the call, so one thing can be said on both tracks. Such
an echo is found by its words (`planning.echoes`): a passage with at least two words of three
letters or more, more than half of whose words repeat the other track's within a second of it, in
runs of two or more in the same order, repeats that track (words shared out of order are not
enough: a reply of the user's had 7 of its 9 longer words in a minute of the other side's speech,
in runs of one); of the two, the one with fewer words (an echo loses some) or the later one is dropped,
kept in the transcript as `dropped`. Loudness could not do it without a level tuned to one
microphone and one computer: on the 77-minute call, 34 passages of the computer audio overlapped
the user's speech; one was the user coming back (two words in order, the third garbled), and
the others were replies and backchannels, some quieter than the echo.

The microphone of a call is one speaker, the user, and is not clustered or cut: its sound alone is
clean enough that clustering split the user in two on the 77-minute call. That holds for one
person at a headset; for a call taken with others in the room at the microphone, the setting
`call_mic_alone` (and a recording's own `mic_alone` in `meta.json`, from the transcript's ⋯ menu)
turns it off, and the microphone is then cut by segmentation and clustered like the computer
audio. A recording from one source is always clustered. The computer audio's voices
are clustered on their own, so a voice in the room and a voice in the call are never one
speaker, however alike they sound, and the user is speaker 1. An echo inside a longer passage of
the other side stays: passages are timed, words are not. Voiceprints come from each passage's own
track.

Naming happens in a bar over the transcript, one unnamed speaker at a time, most speech first,
with 6 s of their longest passage to hear; asking per speaker is what makes a sample possible,
and naming a voice unheard is guessing. It waits while the dictionary's suggestion chip is shown
and never takes focus. "Not now" is stored as `naming_dismissed` in `meta.json`. The user's own
name is a setting (`your_name`) and their voice an ordinary `voices.json` entry. The worker names
the user, and only the user, in `meta.json`: in a call the one speaker on the microphone track
(certain, so that centroid is folded into the voice), otherwise the speaker it suggests as the
user (not folded back, so one wrong match cannot drift the voice). It never replaces a name the
user gave. Other people stay suggestions the user confirms: a name written silently and wrongly
into a transcript costs more than a click, and the 0.85 threshold was measured on audiobook
readers. The speakers record in the transcript notes `me` and, for calls, each speaker's `tracks`.

"Same person as…" stores a merge in `meta.json` (`speaker_merges`, a speaker's number to the one
it was merged into), and `Recording.speaker()` resolves every passage's number through it:
exports (through `speaker_name`), the index, the margin, find, the naming bar and the People
window all ask it, so `transcript.json` stays the model's output and a merge is undone by
dropping an entry. The kept speaker's name wins, or takes the folded one's if it had none.
Naming a merged speaker folds the average of its parts' voices into the person's, once. The
paragraph breaks the worker made at the speaker change stay, since removing them would rewrite
the shown text that the editor and an edited copy are aligned to. A new transcription numbers
speakers afresh, so the worker drops the merges.

"Said by" fixes are a list in `meta.json` (`speaker_fixes`): the passage (segment index), the
speaker and their name at the time, and for words split off a passage the exact words with times
estimated from their character position in the passage (the model times passages, not words).
Each carries the transcript's `created` time and applies only to that transcript, so a new
transcription neither misapplies them nor loses them: they remain labeled examples (a time span
and who spoke) for tuning the labeling. `align.speaker_pieces` cuts the shown text into speaker
pieces from the aligned passages and the fixes, finding a split's words inside its passage; the
exports (`align.cues`, hence the index), the margin and find all use it. Splitting inserts
paragraph breaks around the words as one undoable edit, so the text, its labels and the exports
agree; if the user later rewrites the split words, the split stops applying rather than guessing.

A fix also reassigns the rest of the recording (`relabel.py`). The worker keeps every passage's
voiceprint, the embedding it was clustered from, in `transcript.voices.json` (four decimals,
about 1 MB an hour), so the window can do it at once in pure Python without the audio or the
model. Each speaker is the mean of its passages as the user has them, fixes applied; each
passage goes to the nearest speaker, twice, but only moves when it is 0.1 closer to the other
than to its own, and in a call only to a speaker on its track. Fixed passages never move, and a
short passage without a voiceprint follows the one before it, as the worker labeled it. The
result is `transcript.relabeled.json`, which `Recording.transcript()` reads over the model's
transcript (so everything that reads speakers follows); "Back to the speakers Echo found"
deletes it and a new transcription removes it. Describing a speaker by its fixed passages alone
was tried first and was worse: the passages a user fixes are the ones that sounded most like
someone else. On the synthetic conversations, 3 fixes took speech labeled right from 97.7%
(fixes alone) to 98.6%; where two voices are too alike for the embeddings, it helps little.
Details in `openspec/changes/add-speaker-relabel/design.md`.

A person's voice in `voices.json` is the mean of one part per recording (`parts`, by recording
id). Naming them again in a recording replaces its part, and a rename or a merge that leaves a
name out of the recording takes its part back, so a recording named five times weighs one and a
wrong name does not linger. A voice from before parts were kept counts as its mean times its
recording count.

Pieces under 1.5 s, which only the cuts make, often come back from the model as "Gracias." when
it cannot make them out, as confidently as real words: 21 of 96 in one real meeting. Padding
them with silence made the model invent other text instead. Such a passage is kept with no text
(the words in `dropped`).


**One speaker per person** (`speaker_groups.py`, stdlib only). On real calls the labeling above
split people: a 3-person call came out as 9 speakers and a 6-person one as 19. Measured on the
user's 10 latest calls, from the stored centroids only: without headphones each voice reaches
both tracks, and since clustering is per track almost everyone appeared twice (0.84 to 0.96
similar across tracks, while different voices across tracks were 0.78 at most), plus fragments
of 8 to 40 s. So after labeling the speakers are joined, as ordinary merges the user can undo,
when they sound like the same known person, when they are on different tracks and at least 0.82
similar, or when one has under 1.5% of the speech (and under a minute): it joins the nearest
voice. Speakers named differently by the user are never joined. On those calls the 3-person call
became 3 speakers, the 6-person one 10, with no join of two people the user had named apart. It
runs in the worker after labeling and in the window, once per recording (`speakers_grouped`), on
recordings labeled before it.

Known voices: a leave-one-out test on the user's 28 named speakers (each matched against the
voices learned from the other recordings) found the right person best every time, at 0.74 to
0.95, with the best wrong person at 0.61 at most. A speaker is suggested from 0.75 when that
person leads everyone else by 0.1, using the voices as they are now (so older recordings get
suggestions as voices are learned), and named without asking from 0.85 with a lead of 0.2 for a
voice learned from at least two recordings. Such a name is marked (`speakers_by_voice`) and does
not teach the voice, so a wrong match cannot drift it; renaming makes it the user's. A
recording transcribed again drops those names with its merges.
### Audio backends

All device access goes through `audio/backend.py`. PipeWire (its command-line tools) is used
wherever it runs the audio devices; elsewhere PortAudio through `sounddevice`
(`ECHO_AUDIO_BACKEND` forces one). With PortAudio the capture is a stream inside the supervisor
that a writer thread appends to the take, fsynced every two seconds by the supervisor's loop as
before; a supervisor crash loses at most those two seconds, and there is no capture process to
adopt, so recovery finalizes. A device that records only at its own rate (Windows' shared mode)
makes the session take that rate before any audio exists. PortAudio sources are named
`pa:<host API>:<device name>` and offer no "Computer audio" and no listening (yet). Measured on
this Fedora machine through PortAudio's ALSA layer: recording with pause and markers, and a
SIGKILL of the supervisor, which recovery turned into a verified recording of the audio so far.

## Command line for scripts and agents

`echo-app transcribe` is the scripted entry point: inputs are recording ids, or files and
folders that go through the importer (`DUPLICATE` resolves to the existing recording), resolved
all at once so a missing input stops the command before anything is imported or queued. A
recording whose transcript is done, queued or running is not queued again without `--again`;
together with duplicate detection this makes a rerun after a timeout cost nothing. `--format`
waits and renders through `export.render_transcript`, the same text the window exports.

Waiting polls the recording's files every 0.5 s, as the window does; the worker stays a separate
detached process, so `--timeout` only stops the waiting (exit code 3). Results go to standard
output and everything else to standard error, where progress is a redrawn line on a terminal
and otherwise one line per stage change and per further 10%, so a captured log stays short.
Before importing, the command checks that transcription and the models are installed.

`cli_json.record` builds the one dictionary every `--json` output uses for a recording (`list`,
`info`, and `transcribe` nested under each input's `recording`); its key list `KEYS` is pinned by
a test, since scripts depend on it. None of these commands imports Qt; a test runs them in a
process without display variables and checks `PySide6` was never loaded.

Measured as an agent runs it, with no display variables, on the 40-minute meeting video from
the import section and an empty library: `echo-app transcribe <video> --format md --timeout 540`
exited 0 after 57 s with the Markdown transcript on standard output and 35 lines on standard
error (imported, queued, then the stages `loading`, `detecting`, `transcribing` with time left,
and `speakers`, each in steps of about 10%). The same command again took 0.6 s, queued nothing
and printed the identical transcript.

## Window

PySide6 (`PySide6-Essentials` only). Playback is ffmpeg piped into `pw-play`, which avoids
QtMultimedia and the several hundred megabytes of the Addons wheel. Speed (`atempo`) and volume
(`volume`) are ffmpeg filters, and changing either restarts the pipeline at the same position;
the volume slider applies 150 ms after it stops moving, so a drag is one restart. Above 100% an
`alimiter` (limit 0.97, no make-up gain) follows the gain: five minutes of a quiet meeting
(mean -31 dB) at 400% had 70,908 samples at full scale without it and none with it, and starting
the pipeline took 0.07 s either way. The volume is a viewing preference like the selection, kept
per recording and per set in `~/.local/state/echo/ui.json` (`volumes`), never in `meta.json`. A second launch forwards
its files to the running window over a local socket. Closing the window while recording leaves a
tray icon; the recording continues.

The look ("Lagoon") lives in `src/echo_app/ui/theme.py`: color tokens for light and dark, the
palette, one stylesheet, icons tinted at paint time and the wave painter. Custom-drawn widgets
read the current tokens when they paint, so switching appearance is live. Icons (Lucide) and the
interface typeface (Manrope) are bundled so Echo looks the same on any desktop; transcripts use
the desktop's own text face.

The window shows one thing at a time and keeps the rest a click away. There is no menu bar and
no status bar: the menus are in a button at the top of the sidebar (F10), with every action also
on the window so its shortcut works with the menu closed, and messages are a toast over the
bottom of the content. At rest the recorder is only Record and the input's name; the input list,
level, listen, gain and computer audio are in a popup under that name, fed by the same idle
monitor, and the waves keep showing the input's level. The selected recording is a header (title,
one line, tags, actions), the transcript and the player docked under it, and Details at the
right. `PlayerPanel` and `TranscriptPanel` keep owning their widgets and logic; the window only
places them (`player.header`, `player.dock`, the pieces `DetailsPanel` puts under headings), and
the transcript's own toolbar is hidden. Speaker names are drawn by the editor over each turn, in
the blank line that precedes it (`QPlainTextEdit` ignores per-block line heights and margins, so
the blank line is the room there is; the first turn gets it from the document margin). A turn
that does not follow a blank line keeps its name in the margin, so a name never covers text.

Motion (`ui/motion.py`) marks changes of state in 120 to 420 ms: the recording block fading in, a
pulsing dot (amber and blinking when paused), a ring on the marker button and a marker dropping
onto the waveform, new rows sliding into the list and a sweep along running progress, the play
icon crossing over, smooth scrolling to the passage that plays, Details sliding, the toast
fading. Painted motion shares one 30 Hz clock that runs only while something holds it and the
window is shown. Every helper jumps to its end state when motion is off (Settings, GNOME's
`enable-animations`, KDE's `AnimationDurationFactor=0`, or `ECHO_REDUCE_MOTION=1`, which the
tests set), so behavior is the same either way. Qt stylesheets have no transitions or
transforms, so hover lifts from the design were left out rather than faked.

The window's code is split by what it is about, so no module has to be read whole to change one
thing. `main_window` builds the parts, keeps the state, follows the selection and owns the
window's lifecycle; its actions on the list (`window_library`), search and import
(`window_search`) and recording from outside the window (`window_capture`) are mixins, and small
widgets live in `window_parts`. The transcript panel is the same: `transcript` shows, saves and
follows, `editor` is the text widget with its margin and speaker names, and `transcript_sets`,
`transcript_speakers` and `transcript_find` are its mixins over the helpers in `transcript_text`.
The player's waveform is `waveform`; the input's meter, list and panel are `inputs`. Mixins hold
methods only: every widget and every piece of state is created in the class's own `__init__`,
so reading `_build_parts` (or the panel's `_build`) shows everything a mixin can touch.

The recording dock (`ui/record_dock.py`) is a frameless `Qt.Tool` window with
`WindowStaysOnTopHint`, drawn as a pill in the sidebar's gradient. It holds no recording logic:
its buttons call the recorder panel, and it reads the session's status on its own 200 ms timer
while shown, so the window, the dock, the tray and the CLI always agree. A press on it starts
`startSystemMove()`, which also works on Wayland, where a window cannot place itself; its place
is kept in `ui.json` (`dock_pos`) and restored where the platform allows. Under Wayland,
GNOME and KWin ignore the stay-on-top hint; KWin can keep the dock above by the user's own
rule, which the guide explains. Markers from the dock
or the tray skip the note field, which lives in the hidden window. The window's shortcuts do not
reach a hidden window, so the dock has its own (Ctrl+R, Ctrl+Shift+R, M, Ctrl+Shift+D).

### Collections

A collection is the `collection` field of each recording's `meta.json` and nothing else: no file
per collection, no table. It exists while a recording names it, so there is no empty collection to
clean up, nothing to keep consistent when recordings are deleted or the data folder is copied, and
the index needs no column (the list model and the command line group the recordings they already
hold). The cost is that renaming rewrites one small file per member, which for a batch of tens is
nothing. Names compare folded, as tags do, so "entrevistas" typed later joins "Entrevistas".

One collection per recording, where tags allow many: a collection answers "where is it", which
decides whether the day-to-day list shows it, and a recording in two places would be in the list
and out of it. The list model keeps a scope (a collection, or none) next to the search filter; a
search ignores the scope, because the user looking for a sentence does not know where it was filed,
and selecting a recording from elsewhere moves the scope to it. The recording being made always
shows. The bar of rows is hidden until a collection exists, so a library without one is unchanged.

New recordings are filed where `record_collection` in the settings says, chosen under Record and
passed to `recorder.start`, which writes it with the recording's first `meta.json`: a recording
killed mid-way is recovered already in its place. It is a setting and not window state because
the command line, the system-wide shortcut and an extension's automatic recordings start
recordings too. Extensions tell a batch from the day's work with `collections.apart(rec)` (in a
collection and imported), not by the collection alone, so someone who records every meeting into
a client's collection keeps their briefing and their calendar.

Icons are a symbol and a color (`hospital:coral`), the symbol one of the bundled Lucide icons and
the color a theme role, so they are drawn like every other icon in the window and follow the
theme. Emoji were the first idea and do not work: the Qt in Echo's environment resolves emoji to
the system's color font and draws nothing for it (Qt 6.12 with Noto Color Emoji in COLRv1 on
Fedora 44, on the Wayland and offscreen platforms alike; forcing a monochrome family did not
change which font was chosen). A recording's icon is in its `meta.json`. A collection's is in
`<data>/collections.json`, the one thing about a collection that is not in its recordings: it
holds only looks, keyed by folded name, and losing it loses icons and nothing else.

Asking on a drop only from two files up keeps the common case (one voice note, one meeting video)
free of a dialog, and with a collection open nothing is asked: the open place is the answer.

**Folders inside folders.** The window calls collections folders, and a name is a path joined by
`/` ("Agency/Acme/Sales"): still one field per recording, so nesting added no file and no index
column. A parent exists while something is filed below it; `collections.group` returns the whole
tree in reading order (sorted by the folded parts, so a folder's children come before its next
sibling), each folder holding its own recordings and those below it. Opening a folder shows its
subtree, which is what "everything for this client" means; a row from a folder below says which.
Renaming or moving a folder rewrites the prefix in each recording below it, and removing one lifts
what was in it one level rather than emptying the tree into Recordings. Moving a folder into itself
is refused. The one thing not in recordings is a folder made before anything is filed in it, kept
as `made` in `collections.json` beside the icons, so the user can lay out the structure first and
drag recordings in after; losing the file loses those empty folders and nothing else. A mirror that
chose a folder takes the folders inside it (`collections.within`), and renaming, moving or removing
a folder updates the mirrors that chose it, so a folder keeps going where it went.

**One switch per work mirror.** The row's mirror checkbox read as a generic checkbox with no
meaning; it is now a cloud in the same place and with the same state colors (faint: does not go;
arrow: going; check: there; amber: failed), and the open meeting's header shows the same switch
with the mirror's name, so the choice is made where the meeting is read. Both still set the
mirror's check tag, so nothing changed in what travels between computers. A folder's menu sends the
whole folder by adding it to the mirror's `collections`.

### Linked sets

A set is one row in the list model (a flat list with heading, recording, set and part rows,
rather than a tree view restyled for one level of nesting). Selecting it gives the transcript
panel and the player a set instead of a recording.

The transcript panel shows a set in the same editor as a recording, laid out as fixed lines (each
part's heading, a status line for a part without text, a blank line between parts) around each
part's editable text. A part map turns document positions into (part, position) and times into
set time, so find, follow-along, passage times, flags, dictionary underlines and playing the
passage at the cursor work unchanged. Three layers keep an edit from landing in the wrong
recording: the editor refuses keys, pastes and menu actions whose range is not inside one part's
text; a check after every change undoes one that reached a heading anyway (an input method); and
saving refuses to split a document whose headings changed. Each part's text is saved only when
it differs from what was loaded, through the same edited-text file as a single recording.

The player plays a set on one timeline: each part's cropped span, end to end. One ffmpeg decode
runs per part, and the next part starts when one ends; measured through PipeWire on this machine,
a hand-over adds about 0.15 s, which falls in the pause between voice notes. The waveform joins
each part's cached peaks, so a set needs no extra decoding. Crop and markers belong to a part and
are edited on it.

After an import, WhatsApp notes are checked for bursts: desktop exports carry the time in the
name (a note starting within 10 minutes of the previous one's end continues it), Android exports
a running number per day (the next number, or up to two further, continues it). The window
offers a run in a banner and never links one on its own.

### System-wide shortcuts

Ctrl+Alt+R and Ctrl+Alt+N are bound through the XDG desktop portal's GlobalShortcuts interface
(KDE Plasma 6, GNOME 46+), which shows its own confirmation dialog once. A portal session lives as
long as the D-Bus connection that created it, so a thread in the window keeps one connection open
and turns the portal's Activated signals into Qt signals. QtDBus aborts inside libdbus when asked
to build the portal's `a(sa{sv})` argument, so this uses `jeepney`, a small pure-Python D-Bus
library. Without a portal, the same actions are CLI commands to bind in the desktop's settings.

## Extensions

An extension is an optional package next to `echo_app` that adds to the same app: one install,
one window, one data folder. The only one planned is Echo Studio (`echo_studio`), for summaries
and other features that need a language model or a cloud service. Echo ships without it and is
complete without it.

Echo looks for the names in `extensions.KNOWN` and imports the ones the installer included:
`install.sh --with-studio` writes `.install-extensions` in the clone, the launcher passes it as
`ECHO_EXTENSIONS`, and `--without-studio` removes it (both remembered across installs, like the
transcription profile). Run without the launcher (from a checkout, in tests), every known
extension present is loaded. `echo-app doctor` names the loaded ones. Entry points would
need Echo installed as a distribution, which it is not. An extension's module defines any of a
few hooks, each called where Echo already does that kind of work: `register_cli` (subcommands),
`doctor_checks`, `markdown_sections` (sections in a recording's note, after its header),
`bundle_parts` (the parts of a recording a bundle can carry besides the transcript, each with a
key, a label for the dialog, a heading and its Markdown; the mirror writes each as a file),
`mirror_metadata` (keys added to a mirrored recording's `metadata.json`), `mirror_private` (the
extension's files a mirror gets filtered or not at all),
`settings_pages` (Settings tabs with an `apply()` run on OK), `window_class`, `attach_window`
`person_sections` (sections under a person's notes in People, rebuilt for each person) and
`selection_actions` (entries in the menu of several selected recordings or of a collection: Studio's Ask…). An import or a hook that raises is logged and skipped, and a window class that
fails falls back to Echo's own, so recording and transcription never depend on an extension's
code. `ECHO_NO_EXTENSIONS=1` starts Echo without any, and the test suite always runs that way.

The main window is built in two steps, `_build_parts` (make and connect the recorder, search, tag
bar, list, player and transcript) and `_build_layout` (put them in the sidebar, the header, the
reading card and Details),
so an extension's window can subclass it and lay the same parts out its own way without copying
the wiring. `add_view(title, widget)` puts a view beside the transcript, chosen with a switch
that only exists once a view is added; a view's `show_subject(rec, linked)` is called on every
selection change and whenever the shown recording's files change. `add_screen(title, icon, widget)`
puts a screen in place of the selected recording (a list across recordings, a question box),
opened by a checkable button beside People; the button again, or a click in the list, goes back.
`show_recording(id, at)` selects a recording and plays it from `at`, for an extension that cites
a passage. `transcribed(id)` is emitted when a recording's `transcript.json` is written while the
window runs. `Index.passages(query)` returns the passages that match a search (recording, start
and end, speaker, text with a passage either side), for an extension that quotes what was said:
it reads the matching recordings' cues rather than indexing passages, so the index schema is
unchanged.

`tests/test_extensions.py` parses the core's modules and fails if one imports an extension, a
network library (`socket`, `ssl`, `http`, `urllib.request`, `requests`, `httpx`) or Qt's
networking beyond the local single-instance socket; `huggingface_hub` is allowed in `models.py`
only.

## Mirrors

A mirror gathers recordings from several Echos in one folder: a homelab with every meeting of a
desktop and a laptop, a work server with the meetings each one tagged for it. It is a folder, not a
connector: Echo opens no connection and holds no account, so whatever makes the folder reachable (a
mounted share, Syncthing, a Drive client, `rclone`) carries the meetings on, and the core keeps its
rule of no network code.

**One layout.** A mirror is an Echo data folder: `recordings/<id>/` holds the recording's own files
as Echo stores them, and `echo-mirror.json` at the top says it is a mirror. That is the
simplification the feature rests on: no export format to keep in step with the library, several
sources merge because recording ids (time plus random hex) do not collide across computers and
each Echo writes only its own, and an Echo opened on the folder reads it with the code it already
has. For readers that are not Echo each recording folder also gets `transcript.md` (with times, so
a reader can cite a moment), one Markdown file per part the `bundle_parts` hook offers (so a new
document an extension adds reaches mirrors with no change here), and `metadata.json`, written last,
with the recording's facts, the device it came from, every file with its SHA-256 and size, and
what extensions return from `mirror_metadata(rec)`; an extension's key never replaces one of Echo's.
Linked sets with a copied member are copied as their files in `sets/`.

**What stays home.** Files that exist only while recording or transcribing (a copy would make the
reading Echo think work is pending), voiceprints, and what an extension marks private through
`mirror_private(rec) -> {name: bytes or None}`: Studio sends `actions.json` with each item's private
note emptied and keeps `ask.json`. One rule for every mirror: a homelab gains nothing from those
files, since the Echo reading it does not edit.

**Which recordings.** A mirror (`mirrors` in settings: name, folder, `everything`, `check`,
`collections`, `tags`) takes every recording, or the chosen ones: those carrying its check tag, those
filed in one of its collections, and those with a tag a rule selects (`category:` every tag of that
category, any other rule one tag). The checkbox on each row is a tag rather than a field of its own:
the choice then travels in `meta.json` to the other computers, `echo-app tag` sets it, search finds
it, and nothing new is stored. Only the recording's own tags count, not its people's (which search
does count), so a meeting never leaves because of who spoke in it. A recording goes once its
transcript is done. The first form of a mirror (`folder` and `tags` only) still reads: `*` was a
backup, and the first plain tag acted as the tick.

**Smaller audio.** A mirror with `audio = "opus"` gets lossless audio (Echo's own FLAC) as Opus at
48 kb/s: on a 33-minute two-track call 75 MB became 14 MB. Recording stays lossless and verified
bit for bit; only the copy that leaves is lossy, checked to decode to the same length (as an
imported file that is re-encoded is), written under a temporary name and renamed. Both tracks of a
call stay in their channels. The mirror's `meta.json` names `audio.opus`, so an Echo reading the
mirror plays it, and `metadata.json` adds `audio_compact` (from, codec, bitrate). The ledger keeps the
source FLAC's size and time against the copy's hash, so the encode runs once per recording.
Switching a mirror between original and Opus rewrites its recordings: the file of the other kind
is removed from the copy like any file the recording no longer has.

**An archive.** Nothing is removed from a mirror for a recording that was deleted or lost its tag:
a homelab is where meetings survive freeing space on a laptop, and a mirror written by several
computers cannot tell a recording another one wrote from one this one forgot. Within a recording
still copied, files it no longer has (a reverted edit) are removed, so the copy reads like the
recording. A recording's folder removed from the mirror after it was copied is not written back
until the recording changes: a local folder an uploader empties once the cloud has each recording
would otherwise fill again every pass. A mirror without its `echo-mirror.json` is filled whole.

**Writing.** Every file goes under a hidden temporary name and is renamed into place, `meta.json`
after the files it describes (an Echo reading the mirror lists a recording only once it has
`meta.json`), and `metadata.json` last. What was copied is kept per mirror in `<data>/mirror.json`:
each file's size, modification time and hash, and the recording folder's modification time at the
copy. Every write in Echo and Studio renames a file into place, which touches the recording's
folder, so that time says cheaply whether anything changed: an unchanged recording costs a `stat`
per pass, and the list asks for every row on each repaint without reading a transcript. The ledger
is a cache; without it a pass copies again. A failure is kept per recording and mirror, shown and
retried; the others go on. A mirror's folder must exist (Echo never creates it, so a share that is
not mounted is reported instead of being filled on the local disk underneath), and a folder holding
a library that is not a mirror, this Echo's own included, is refused.

The window passes over the recordings that changed three seconds after the change (a summary
follows its transcript), over the library at start and every ten minutes (retries, and a folder
that came back), and after Settings is saved. Passes take a file lock in the data folder, so
`echo-app mirror` from a timer and the window never write at once.

**Reading a mirror.** `Library` sees `echo-mirror.json` and opens read-only: `fsutil` refuses every
atomic write inside the folder for the rest of the process, `create` and `delete` refuse, the
search index moves to the cache folder (keyed by the mirror's path, so a read-only share works and
two readers never share a database), and the window turns off what writes (recording, import,
editing, tags, notes, rename, delete, transcription), skips recovery, watched folders and its own
mirrors, and says so in its title. Studio neither summarizes nor reads the calendar there. Editing
is off rather than lost: the computer that made a recording copies it again at its next change and
would undo an edit made in the mirror. Two-way editing would need conflict handling, and syncing
the data folder itself (see `docs/sync.md`) already covers sharing one library both ways.


### Carrying a recording by hand

A meeting recorded on a computer with no mirror reaches another Echo through `carry`: `copy_out`
writes `<dest>/<id>/` with the mirror's own writer (`mirror._write`, the original audio, tag
"copied by hand"), so the folder is the same as a mirror entry, with the same private files left
out, and a person can drop it into a mirror's `recordings/` as well as onto another Echo. Taking it
in (`carry.take_in`, reached from `importer.import_paths`, so a drop, the file picker and
`echo-app import` all do it) keeps the recording's id, which is unique across computers, so the
same meeting brought twice is a duplicate rather than a second copy, and a mirror that both
computers write gets one folder for it. It copies the recording's own files to a hidden
`recordings/.carry-*` folder, checks each against the SHA-256 in `metadata.json` (or the audio
against `meta.sha256` for a folder copied from a data folder), and renames the folder into place: a
half download is refused whole and the library never lists half a meeting. `metadata.json` and the
`.md` documents are left out, since they describe the copy and would go stale after an edit (and a
mirror would send the stale one, as a recording's own file wins over a generated document). A
`.zip` (what a Drive folder download gives) is opened into `<data>/.carry/` with names that would
escape it refused, and removed after. A carried recording keeps its own folder; one with none
takes the folder it was dropped into. It is transcribed only if it came without a transcript.

## Packaging and dependency risk

| Thing | Where |
|---|---|
| CPython 3.14 | downloaded by uv (`python-preference = "only-managed"`); the system Python is never used |
| Packages | `<clone>/.venv`, from `uv.lock` with sha256 hashes, wheels only (`no-build = true`) |
| `sounddevice` (base) | PortAudio audio where PipeWire does not run the sound: Windows, macOS, PulseAudio-only Linux. Its Windows and macOS wheels carry PortAudio; on Linux it uses the system's `libportaudio` and is only loaded when needed. Brings `cffi`. |
| `onnxruntime` (transcription profiles) | Runs the 27 MB speaker-embedding model and the 6 MB speaker-segmentation model on the processor in every profile; torch could not load the ONNX exports without a converter. Brings `flatbuffers` and `protobuf`. |
| `jeepney` (base, Linux) | D-Bus for the global-shortcuts portal; QtDBus cannot marshal its argument types. Pure Python, no dependencies. |
| `send2trash` (base) | The desktop trash on Windows and macOS; Linux keeps Echo's own freedesktop code. Pure Python. |
| Echo itself | not built or installed as a package (`package = false`); `bin/echo-app` runs the source tree |
| Launcher, menu entry, icon | `~/.local/bin`, `~/.local/share/applications`, `~/.local/share/icons` |
| Models | `~/.cache/huggingface/hub` |

The default install has PySide6 and numpy and records, imports, plays and edits.
`--with-transcription` adds torch, transformers, peft and silero-vad in one of three compute
profiles, uv extras that differ only in where torch comes from: `cuda` (PyPI's torch, with the
CUDA libraries inside the wheels, so the host needs only the NVIDIA driver; about 5 GB),
`cpu` (PyTorch's CPU-only wheels; about 1 GB) and `rocm` (PyTorch's ROCm wheels, Linux only).
The extras conflict with each other and the PyTorch indexes are `explicit`, so one hash-locked
`uv.lock` covers all three and nothing else is ever resolved from those indexes. The installer
picks the profile from the hardware (`nvidia-smi` or `/proc/driver/nvidia`, then `/dev/kfd`);
the profile in use is read back from torch's version tag (`+cpu`, `+rocm7.2`). Each finished
job records its speed in `~/.local/state/echo/speed.json`, from which the window, the model
dialog and doctor say how long transcription takes on this computer.

A GitHub Actions workflow (`.github/workflows/test.yml`) runs the fast suite on Ubuntu and in a
Fedora container for each pull request and each push to `main` (once per push: a newer push
cancels the run still going), and checks that the transcription profile still resolves from the
lockfile. The suite runs through `.github/run-tests.sh`: some tests wait on real processes and
timers, and a shared runner is sometimes slow enough to miss one, so the failed tests run once
more alone. A test that passes then shows as a "Flaky tests" warning on the run, to be fixed;
one that fails again fails the job. `install.sh` installs the pinned Python with `uv python install` before syncing, because
distribution builds of uv (Fedora's) turn automatic Python downloads off. Releases are tagged
`vX.Y.Z` and listed in `CHANGELOG.md`.

`exclude-newer` in `pyproject.toml` keeps resolution at least two weeks behind the newest
releases. Updating is deliberate: move the date, `uv lock --upgrade`, review the diff, run the
tests.

Not chosen: running the worker in a Podman container (needs a root-installed GPU toolkit per
machine), serving the model with vLLM (unverified LoRA support, larger dependency tree),
Flatpak (CUDA inside Flatpak is painful and the recorder needs raw PipeWire), and distro Python
packages (Fedora's torch is CPU-only).

## Next

- **A personal adapter.** A LoRA trained on the user's own corrected transcripts (the model
  and edited texts Echo keeps side by side), for systematic errors prompting cannot fix. Not
  before the dictionary has been in daily use. See `docs/roadmap.md`.
- **Speaker turns inside a passage.** Splitting passages where the voice changes, before
  recognition, would label quick exchanges exactly.
