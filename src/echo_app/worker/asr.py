"""Speech detection and recognition. The only module that touches torch and the model."""

from __future__ import annotations

import logging
import os
import re
from typing import Callable

import numpy as np

from .. import models

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
LANGUAGE = "es"

NO_SPACE_LANGUAGES = {"ja", "zh"}  # written without spaces between words


def word_count(text: str, language: str = LANGUAGE) -> int:
    """Words in a passage; for Chinese and Japanese, about one word per two characters."""
    if language in NO_SPACE_LANGUAGES:
        return len("".join(text.split())) // 2
    return len(text.split())


# A passage whose mean token log-probability falls below this is transcribed again without the
# push toward known names, and the more confident text is kept.
RETRY_BELOW_LOGPROB = -0.5


# How hard the decoder is pushed toward the names it is given, in logits. Measured 2026-12-24 on
# calls whose names neither model writes unaided; twice as much writes names nobody said.
NAME_PUSH = {models.LARGE: 7.0, models.SMALL: 4.0}

# Words the tokenizer writes in one or two pieces are ones the model met often enough to spell. Pushing
# them did harm: over 11,000 words of ten other calls, a nickname became the full name six times.
PUSH_FROM_PIECES = 3


def min_words(seconds: float) -> int:
    """Fewest words a passage of speech this long should produce (very conservative)."""
    return 1 if seconds < 2.5 else int(seconds * 0.4)


# The same one to three words said six or more times running: the model stuck in a loop. Seen
# 2026-10-28 in a meeting: one word and a period forty times, where another run wrote the
# sentence it began; and an unsure passage retried into "Y, y, y, y, …", which the retry kept for being more
# confident and no shorter. Real speech repeats less ("sí, sí, sí", "no, no, no, no").
LOOP = re.compile(r"((?:\b\w+\b[\s,.;:!?¿¡…-]*){1,3}?)\1{5,}", re.IGNORECASE)
# A phrase of four to eight words said four or more times running. Seen 2026-12-03 on a call: a
# 2.6 s turn heard on a speakerphone came back as a six-word phrase ending in an attendee's name
# from the context sentence, nine times; the guard above, made for one to three words, let it
# through unretried. People do not repeat a whole phrase four times in a row.
PHRASE_LOOP = re.compile(r"((?:\b\w+\b[\s,.;:!?¿¡…-]*){4,8}?)\1{3,}", re.IGNORECASE)
# More words than anyone says in the time: the same call's loop was 55 words in 2.6 s (21 a
# second). Fast Spanish runs at about 4 words a second, so this only catches text the audio
# cannot hold, whatever shape the hallucination takes.
WORDS_PER_SECOND_MAX = 8.0


def looping(text: str) -> bool:
    return LOOP.search(text) is not None or PHRASE_LOOP.search(text) is not None


def runaway(text: str, seconds: float, language: str = LANGUAGE) -> bool:
    """The model wrote what the clip cannot hold: a loop, or far more words than its length allows."""
    return looping(text) or word_count(text, language) > WORDS_PER_SECOND_MAX * seconds + 6


def unloop(text: str) -> str:
    """A loop cut down to two of its repetitions."""
    for pattern in (PHRASE_LOOP, LOOP):
        text = pattern.sub(lambda m: m.group(0)[:2 * len(m.group(1))], text)
    return text.strip()


class ModelsMissing(RuntimeError):
    pass


class NotEnoughMemory(RuntimeError):
    pass


OOM_MESSAGE = ("Not enough GPU memory for the transcription model (it needs about 5 GB free). "
               "Close other programs that use the GPU and try again.")
CPU_OOM_MESSAGE = ("Not enough memory for the transcription model (it needs about 4 GB free). "
                   "Close other programs and try again.")


def is_oom(e: BaseException) -> bool:
    """CUDA out-of-memory arrives as OutOfMemoryError or as a generic AcceleratorError; on the
    processor it is MemoryError, or a RuntimeError from the allocator."""
    if isinstance(e, MemoryError):
        return True
    msg = str(e).lower()
    return e.__class__.__name__ == "OutOfMemoryError" or "out of memory" in msg or "failed to allocate" in msg


# Measured on a 10 GB card: the model holds 4.4 GB on the GPU with one passage per batch and
# 5.0 GB with eight, and the driver keeps about 0.4 GB of its own. With less free than this, the
# GPU cannot hold the model and the processor transcribes instead.
GPU_MIN_FREE = int(4.8 * 2**30)


def gpu_usable(torch) -> tuple[bool, str]:
    """Whether the GPU can run the model, and why not. bfloat16 needs the hardware support of an
    RTX 30 series (Ampere) card or newer; emulated, it is slower than the processor."""
    if not torch.cuda.is_available():
        return False, "no usable NVIDIA GPU"
    try:
        native = torch.cuda.is_bf16_supported(including_emulation=False)
    except TypeError:  # older torch
        native = torch.cuda.get_device_capability()[0] >= 8
    if not native:
        return False, "the GPU predates the RTX 30 series (no native bfloat16)"
    free, _total = torch.cuda.mem_get_info()
    if free < GPU_MIN_FREE:
        return False, f"only {free / 2**30:.1f} GB of GPU memory is free (the model needs about 5 GB)"
    return True, ""


def physical_cores() -> int:
    """Physical cores: hyperthread siblings share the vector units, so more threads than cores
    is slower (5.4x against 4.6x real time with 6 against 11 threads on a 6-core desktop CPU)."""
    cores = set()
    try:
        with open("/proc/cpuinfo") as f:
            phys = core = None
            for line in f:
                key, _, value = line.partition(":")
                key = key.strip()
                if key == "physical id":
                    phys = value.strip()
                elif key == "core id":
                    core = value.strip()
                elif not key and core is not None:
                    cores.add((phys, core))
                    phys = core = None
            if core is not None:
                cores.add((phys, core))
    except OSError:
        pass
    if cores:
        return len(cores)
    logical = os.cpu_count() or 2
    return max(1, logical // 2 if logical >= 4 else logical)


def available_memory() -> int | None:
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return None


def cpu_batch_size(available: int | None) -> int:
    """Passages per batch on the processor: up to 4, as memory allows. The small model peaked at 4.2 GB
    in float32 and 2.2 GB in bfloat16 with four."""
    if available is None:
        return 2
    if available >= 6_000_000_000:
        return 4
    return 2 if available >= 3_000_000_000 else 1


def cpu_dtype(torch):
    """bfloat16 on processors that compute with it natively, else float32. Never int8: dynamic
    quantization, which suited the previous model, changed one word in five of the small one."""
    try:
        caps = torch.cpu.get_capabilities()
    except (AttributeError, RuntimeError):
        return torch.float32
    return torch.bfloat16 if caps.get("avx512_bf16") or caps.get("amx_bf16") else torch.float32


def _quiet_libraries() -> None:
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")
    os.environ["HF_HUB_OFFLINE"] = "1"  # never touch the network at run time
    import warnings

    warnings.filterwarnings("ignore", category=UserWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    from transformers.utils import logging as hf_logging

    hf_logging.set_verbosity_error()
    hf_logging.disable_progress_bar()


def bias_table(tokenizer, names, strength: float) -> dict[tuple[int, ...], dict[int, float]]:
    """{tokens written so far: {next token: push}} that leads the decoder along each name's spelling.

    The first token of a name also starts many ordinary words, so it gets half the push.
    """
    table: dict[tuple[int, ...], dict[int, float]] = {}
    for name in names:
        ids = tokenizer.encode(name, add_special_tokens=False)
        if len(ids) < PUSH_FROM_PIECES:
            continue
        for k, token in enumerate(ids):
            push = strength / 2 if k == 0 and len(ids) > 1 else strength
            row = table.setdefault(tuple(ids[:k]), {})
            row[token] = max(push, row.get(token, 0.0))
    return table


def name_processor(table, prompt_len: int):
    """A logits processor that applies `bias_table`. transformers' own sequence_bias does the same
    one name at a time, a tensor operation for each at every token."""
    from transformers import LogitsProcessor

    longest = max((len(k) for k in table), default=0)

    class Names(LogitsProcessor):
        def __call__(self, input_ids, scores):
            tails = input_ids[:, max(prompt_len, input_ids.shape[1] - longest):].tolist() if longest else \
                [[]] * input_ids.shape[0]
            rows, cols, push = [], [], []
            for r, tail in enumerate(tails):
                add: dict[int, float] = {}
                for k in range(min(longest, len(tail)) + 1):
                    for token, b in table.get(tuple(tail[len(tail) - k:]), {}).items():
                        add[token] = max(b, add.get(token, 0.0))
                rows += [r] * len(add)
                cols += add.keys()
                push += add.values()
            if rows:
                import torch

                at = (torch.tensor(rows, device=scores.device), torch.tensor(cols, device=scores.device))
                scores = scores.index_put(at, torch.tensor(push, device=scores.device, dtype=scores.dtype),
                                          accumulate=True)
            return scores

    return Names()


class Engine:
    """Loads lazily; holds the model until the worker exits. The large model on a GPU that can hold
    it, the small one on the processor."""

    def __init__(self, use_gpu: bool = True):
        self.use_gpu = use_gpu
        self.ref: models.ModelRef | None = None  # the model in use, once loaded
        self._model = None
        self._processor = None
        self._vad = None
        self._tables: dict[tuple[str, ...], dict] = {}
        self.device = "cpu"
        self.batch_size = 8
        self.on_processor_because = ""  # why the processor was used although GPU use was asked for

    # ---- loading ----
    def load(self) -> None:
        if self._model is not None:
            return
        _quiet_libraries()
        import torch

        cuda = False
        if self.use_gpu and torch.cuda.is_available():
            cuda, why = gpu_usable(torch)
            if not cuda:
                self.on_processor_because = why
                log.warning("transcribing on the processor: %s", why)
        try:
            try:
                self._load_on(cuda)
            except Exception as e:
                if not (cuda and is_oom(e)):
                    raise
                # Another program took the GPU memory meanwhile: the processor still works.
                self._release()
                cuda = False
                self.on_processor_because = "the GPU ran out of memory while loading the model"
                log.warning("transcribing on the processor: %s", self.on_processor_because)
                self._load_on(False)
        except Exception as e:
            if is_oom(e):
                self._release()
                raise NotEnoughMemory(OOM_MESSAGE if cuda else CPU_OOM_MESSAGE) from e
            raise
        if not cuda:
            torch.set_num_threads(physical_cores())
            self.batch_size = cpu_batch_size(available_memory())
        log.info("%s loaded on %s (%s, batch %d, %d threads)", self.ref.repo, self.device, self._model.dtype,
                 self.batch_size, torch.get_num_threads())

    def _load_on(self, cuda: bool) -> None:
        import torch
        from transformers import AutoProcessor, CohereAsrV2ForConditionalGeneration

        ref = models.LARGE if cuda else models.SMALL
        if not models.is_cached(ref):
            raise ModelsMissing("The transcription model is not downloaded yet. "
                                "Download it from the welcome screen or run: echo-app models download")
        folder = models.snapshot_dir(ref)
        self._processor = AutoProcessor.from_pretrained(folder)
        model = CohereAsrV2ForConditionalGeneration.from_pretrained(
            folder, dtype=torch.bfloat16 if cuda else cpu_dtype(torch), attn_implementation="sdpa",
            use_safetensors=True)
        self.device = "cuda" if cuda else "cpu"
        self._model = model.to(self.device).eval()
        self.ref = ref
        self._tables.clear()

    def _release(self) -> None:
        import gc

        import torch

        self._model = None
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    # ---- speech detection ----
    def speech_regions(self, audio: np.ndarray, progress: Callable[[float], None] | None = None) -> list[tuple[float, float]]:
        import torch
        from silero_vad import get_speech_timestamps, load_silero_vad

        if self._vad is None:
            self._vad = load_silero_vad(onnx=False)
            torch.set_num_threads(max(1, min(4, (os.cpu_count() or 2) - 1)))
        wav = torch.from_numpy(audio.astype(np.float32) / 32768.0)

        def cb(pct):
            if progress:
                progress(float(pct) / 100.0)

        ts = get_speech_timestamps(wav, self._vad, sampling_rate=SAMPLE_RATE, return_seconds=False,
                                   min_silence_duration_ms=300, speech_pad_ms=100, threshold=0.4,
                                   progress_tracking_callback=cb)
        return [(t["start"] / SAMPLE_RATE, t["end"] / SAMPLE_RATE) for t in ts]

    # ---- recognition ----
    def transcribe(self, clips: list[np.ndarray], names=(), language: str = LANGUAGE) -> list[str]:
        """Transcribe int16 16 kHz clips (each at most ~30 s) in `language`."""
        return [text for text, _flags, _lp in self.transcribe_flagged(clips, names, language)]

    def transcribe_flagged(self, clips: list[np.ndarray], names=(),
                           language: str = LANGUAGE) -> list[tuple[str, list[str], float | None]]:
        """(text, flags, mean token log-probability) per clip.

        `names` are words the decoder is pushed to spell as given. A passage whose text is
        implausibly short, loops or was written without confidence is transcribed again without
        them, so a name can never silently cost speech. A passage that still loops gets a beam
        search and then a run that detects the language. Flags say what the user should check:
        "retried" when the kept text came from such a retry, "short" when it stayed short, "loop"
        when it stayed a loop and was cut down.
        """
        names = tuple(names)
        words = lambda t: word_count(t, language)  # noqa: E731
        results = self._transcribe_batch(clips, names, language)
        texts = [t for t, _lp in results]
        logprobs = [lp for _t, lp in results]
        flags: list[list[str]] = [[] for _ in clips]
        secs = [len(c) / SAMPLE_RATE for c in clips]
        loops = lambda t, i: runaway(t, secs[i], language)  # noqa: E731
        short = lambda t, i: words(t) < min_words(secs[i])  # noqa: E731
        unsure = lambda lp: lp is not None and lp < RETRY_BELOW_LOGPROB  # noqa: E731

        def retry(which: list[int], better, **how) -> None:
            if not which:
                return
            for i, (t, lp) in zip(which, self._transcribe_batch([clips[i] for i in which], language=language, **how)):
                if t != texts[i] and not loops(t, i) and better(i, t, lp):
                    log.info("passage retried (%s): %d -> %d words", how or "without names", words(texts[i]), words(t))
                    texts[i], logprobs[i] = t, lp
                    if "retried" not in flags[i]:
                        flags[i].append("retried")

        if names:
            retry([i for i, t in enumerate(texts) if short(t, i) or loops(t, i) or unsure(logprobs[i])],
                  lambda i, t, lp: words(t) > words(texts[i]) or loops(texts[i], i)
                  or (lp is not None and logprobs[i] is not None and lp > logprobs[i] and words(t) >= words(texts[i])))
        # Measured on 635 passages of real calls: of the large model's loops a beam search undid one
        # and detecting the language another. Neither ever added speech to a short passage, where
        # other models heard next to nothing either.
        for how in ({"beams": 3}, {"detect": True}):
            retry([i for i, t in enumerate(texts) if loops(t, i)], lambda i, t, lp: True, **how)
        for i, t in enumerate(texts):
            if loops(t, i):
                texts[i] = unloop(t)
                flags[i].append("loop")
            if short(texts[i], i):
                flags[i].append("short")
        return list(zip(texts, flags, logprobs))

    def _transcribe_batch(self, clips: list[np.ndarray], names: tuple[str, ...] = (), language: str = LANGUAGE,
                          beams: int = 1, detect: bool = False) -> list[tuple[str, float | None]]:
        """Halves the batch on GPU out-of-memory."""
        import torch

        self.load()
        try:
            return self._run(clips, names, language, beams, detect)
        except Exception as e:
            if not is_oom(e):
                raise
            if self.device != "cpu":
                torch.cuda.empty_cache()
            if len(clips) == 1:
                raise NotEnoughMemory(OOM_MESSAGE if self.device != "cpu" else CPU_OOM_MESSAGE) from e
            mid = len(clips) // 2
            self.batch_size = max(1, mid)
            log.warning("out of %smemory; batch size now %d", "GPU " if self.device != "cpu" else "",
                        self.batch_size)
            return (self._transcribe_batch(clips[:mid], names, language, beams, detect)
                    + self._transcribe_batch(clips[mid:], names, language, beams, detect))

    def _run(self, clips: list[np.ndarray], names: tuple[str, ...], language: str, beams: int,
             detect: bool) -> list[tuple[str, float | None]]:
        import torch
        from transformers import LogitsProcessorList

        audio = [c.astype(np.float32) / 32768.0 for c in clips]
        inputs = self._processor.apply_transcription_request(audio, language=None if detect else language)
        inputs.pop("audio_chunk_index", None)
        inputs = inputs.to(self.device, dtype=self._model.dtype)
        prompt_len = inputs["decoder_input_ids"].shape[1]
        extra = {}
        if names:
            if names not in self._tables:
                self._tables[names] = bias_table(self._processor.tokenizer, names, NAME_PUSH[self.ref])
            extra["logits_processor"] = LogitsProcessorList([name_processor(self._tables[names], prompt_len)])
        longest = max(len(c) for c in clips) / SAMPLE_RATE
        with torch.inference_mode():
            out = self._model.generate(**inputs, max_new_tokens=min(900, int(longest * 12) + 32), num_beams=beams,
                                       do_sample=False, return_dict_in_generate=True, output_logits=beams == 1,
                                       **extra)
            texts = self._processor.batch_decode(out.sequences[:, prompt_len:], skip_special_tokens=True)
            if beams > 1:
                return [(t.strip(), None) for t in texts]
            # The model's own log-probability of each chosen token (before the push toward names),
            # averaged over the passage's real tokens.
            steps = self._model.compute_transition_scores(out.sequences, out.logits, normalize_logits=True)
        gen = out.sequences[:, -steps.shape[1]:]
        special = torch.tensor(self._processor.tokenizer.all_special_ids, device=gen.device)
        real = ~torch.isin(gen, special)
        mean = (steps.float().nan_to_num(neginf=0.0) * real).sum(dim=1) / real.sum(dim=1).clamp(min=1)
        return [(t.strip(), round(float(m), 4) if t.strip() else None) for t, m in zip(texts, mean.cpu())]

    def model_info(self) -> dict:
        ref = self.ref or models.LARGE
        return {"base": f"{ref.repo}@{ref.revision}", "device": self.device}
