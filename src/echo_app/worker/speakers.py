"""Who speaks when: a voice embedding per passage, clustered per recording (numpy, onnxruntime).

The embedding model is WeSpeaker's ResNet34 trained on VoxCeleb (models.SPEAKER), exported to
ONNX and run on the processor in every compute profile; it takes Kaldi filterbank features,
computed here as WeSpeaker computes them (80 mel bins over 25 ms Hamming frames every 10 ms,
then the mean removed). Labels are per passage. Before recognition, a segmentation model
(models.SEGMENTATION) finds where someone other than a passage's main voice speaks, and the
passage is cut there, so a short interruption becomes a passage of its own.
"""

from __future__ import annotations

import itertools
import logging
import math
from typing import Sequence

import numpy as np

from .. import models

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MIN_SECONDS = 1.5  # shorter passages take a neighbor's speaker instead of an embedding of their own
# Two clusters whose centroids are closer than this cosine distance are one speaker. Measured on
# conversations built from nine LibriVox readers, also through one shared degraded channel:
# every threshold from 0.30 to 0.55 found every speaker and assigned 100% of the speech right,
# merging errors began at 0.60, and single-speaker recordings (including a desk-microphone
# monologue) never split even at 0.15. On Spanish readers with quick turns 0.4 merged two people
# in three of eight conversations, 0.35 in one. See docs/design.md.
THRESHOLD = 0.35
# What `dictionary.recognize` was tuned with: different chapters by one reader measured 0.956 or
# more, different readers 0.72 at most. Suggestions now use speaker_groups.SUGGEST, measured on calls.
RECOGNIZE = 0.85
MIN_SPEAKER_SECONDS = 8.0  # a "speaker" with less speech than this joins the nearest other one
MIN_GLIMPSE = 0.4  # an interruption shorter than this has no embedding, too little to tell voices by
# Segmentation (models.SEGMENTATION): someone other than a passage's main voice for this long is
# cut out as an interruption; shorter runs were mostly noise. Spans closer than JOIN are one.
MIN_TURN = 0.4
JOIN = 1.0


# ---- features ---------------------------------------------------------------------------------

def _mel(f):
    return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def _mel_banks(num_bins: int = 80, n_fft: int = 512, rate: int = SAMPLE_RATE, low: float = 20.0) -> np.ndarray:
    """Kaldi's triangular mel filters (num_bins, n_fft // 2 + 1), the Nyquist column empty."""
    high = rate / 2
    mel_low, mel_high = _mel(low), _mel(high)
    delta = (mel_high - mel_low) / (num_bins + 1)
    freqs = np.arange(n_fft // 2) * (rate / n_fft)
    mels = _mel(freqs)
    banks = np.zeros((num_bins, n_fft // 2 + 1), dtype=np.float32)
    for b in range(num_bins):
        left, center, right = mel_low + b * delta, mel_low + (b + 1) * delta, mel_low + (b + 2) * delta
        up = (mels - left) / (center - left)
        down = (right - mels) / (right - center)
        banks[b, :n_fft // 2] = np.maximum(0.0, np.minimum(up, down))
    return banks


_BANKS = None
_WINDOW = None


def fbank(samples: np.ndarray, num_bins: int = 80) -> np.ndarray:
    """Log mel filterbank features (frames, num_bins) of int16 16 kHz audio, mean removed.

    Matches torchaudio.compliance.kaldi.fbank(waveform * 32768, num_mel_bins=80, frame_length=25,
    frame_shift=10, dither=0, window_type="hamming") followed by mean normalization.
    """
    global _BANKS, _WINDOW
    if _BANKS is None:
        _BANKS = _mel_banks(num_bins)
        n = np.arange(400)
        _WINDOW = (0.54 - 0.46 * np.cos(2 * math.pi * n / 399)).astype(np.float32)
    x = np.asarray(samples, dtype=np.float32)
    if len(x) < 400:
        return np.zeros((0, num_bins), dtype=np.float32)
    count = 1 + (len(x) - 400) // 160
    idx = np.arange(400)[None, :] + 160 * np.arange(count)[:, None]
    frames = x[idx]
    frames = frames - frames.mean(axis=1, keepdims=True)  # remove the DC offset
    frames = np.concatenate([frames[:, :1] * (1 - 0.97), frames[:, 1:] - 0.97 * frames[:, :-1]], axis=1)
    frames *= _WINDOW
    power = np.abs(np.fft.rfft(frames, n=512, axis=1)) ** 2
    feats = np.log(np.maximum(power.astype(np.float32) @ _BANKS.T, np.finfo(np.float32).eps))
    return feats - feats.mean(axis=0, keepdims=True)


# ---- embeddings ---------------------------------------------------------------------------------

class Embedder:
    def __init__(self):
        self._session = None

    @staticmethod
    def available() -> bool:
        if not models.speaker_cached():
            return False
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            return False
        return True

    def load(self):
        if self._session is None:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4  # leaves the rest of the machine to the recognizer
            path = models.snapshot_dir(models.SPEAKER) / models.SPEAKER.required[0]
            self._session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])

    def embed(self, samples: np.ndarray) -> np.ndarray:
        """A unit-length voice embedding (256) of one passage."""
        self.load()
        feats = fbank(samples)
        out = self._session.run(None, {"feats": feats[None].astype(np.float32)})[0][0]
        return out / max(1e-9, float(np.linalg.norm(out)))


# ---- segmentation -------------------------------------------------------------------------------

SEG_WINDOW = 10 * SAMPLE_RATE  # the length the model was trained on
SEG_STEP = 270  # samples between output frames
# About 2.5 s, a whole number of frames so the windows' frames line up: four windows see each
# frame. A 5 s hop missed more interruptions.
SEG_HOP = 148 * SEG_STEP
SEG_HALF = 495  # half the receptive field: frame i is centered at i * SEG_STEP + SEG_HALF
SEG_ACTIVE = 0.4  # share of the windows over a frame that must hear a speaker for it to count
# The model's seven classes: nobody, one of three local speakers, or two of them at once.
_POWERSET = ((), (0,), (1,), (2,), (0, 1), (0, 2), (1, 2))


class Segmenter:
    def __init__(self):
        self._session = None

    @staticmethod
    def available() -> bool:
        if not models.is_cached(models.SEGMENTATION):
            return False
        try:
            import onnxruntime  # noqa: F401
        except ImportError:
            return False
        return True

    def load(self):
        if self._session is None:
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 4
            path = models.snapshot_dir(models.SEGMENTATION) / models.SEGMENTATION.required[0]
            self._session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])

    def window(self, samples: np.ndarray) -> np.ndarray:
        """(frames, 3) activity, 0 or 1, of up to three local speakers in at most 10 s of audio."""
        self.load()
        x = np.zeros(SEG_WINDOW, dtype=np.float32)
        x[:len(samples)] = np.asarray(samples[:SEG_WINDOW], dtype=np.float32) / 32768.0
        classes = self._session.run(None, {"input_values": x[None, None]})[0][0].argmax(axis=1)
        act = np.zeros((len(classes), 3), dtype=np.float32)
        for c, members in enumerate(_POWERSET):
            for m in members:
                act[classes == c, m] = 1.0
        return act


def local_activity(window, samples: np.ndarray) -> np.ndarray:
    """(frames, 3) share of windows hearing each local speaker over a clip of any length.

    `window` is Segmenter.window. Windows of 10 s every 2.5 s; local speakers are numbered
    afresh in each window, so each window's are matched to what the earlier ones heard on their
    overlap, choosing the order that agrees most.
    """
    n = len(samples)
    frames = max(0, (n - 2 * SEG_HALF) // SEG_STEP + 1)
    total = np.zeros((frames, 3))
    count = np.zeros(frames)
    if not frames:
        return total
    starts = list(range(0, max(1, n - SEG_WINDOW + 1), SEG_HOP))
    if n > SEG_WINDOW and starts[-1] + SEG_WINDOW < n:
        starts.append(-(-(n - SEG_WINDOW) // SEG_STEP) * SEG_STEP)  # the last window, on a frame
    for start in starts:
        act = window(samples[start:start + SEG_WINDOW])
        f0 = start // SEG_STEP
        act = act[:max(0, min(len(act), frames - f0, (min(n, start + SEG_WINDOW) - start) // SEG_STEP))]
        if not len(act):
            continue
        seen = count[f0:f0 + len(act)] > 0
        if seen.any():
            heard = total[f0:f0 + len(act)][seen] / count[f0:f0 + len(act)][seen][:, None]
            order = max(itertools.permutations(range(3)), key=lambda o: float((heard * act[seen][:, o]).sum()))
            act = act[:, order]
        total[f0:f0 + len(act)] += act
        count[f0:f0 + len(act)] += 1
    seen = count > 0
    total[seen] /= count[seen][:, None]
    return total


def interruptions(activity: np.ndarray, start: float, min_turn: float = MIN_TURN) -> list[tuple[float, float]]:
    """Spans (seconds) where someone other than the main voice of a passage starting at `start`
    speaks for at least `min_turn`, including over the main voice; spans closer than JOIN are one."""
    if not len(activity):
        return []
    act = activity >= SEG_ACTIVE
    main = int(np.argmax(act.sum(axis=0)))
    other = act[:, [m for m in range(3) if m != main]].any(axis=1)
    spans: list[tuple[float, float]] = []
    i = 0
    while i < len(other):
        if not other[i]:
            i += 1
            continue
        j = i
        while j < len(other) and other[j]:
            j += 1
        if (j - i) * SEG_STEP / SAMPLE_RATE >= min_turn:
            s = start + (i * SEG_STEP + SEG_HALF) / SAMPLE_RATE
            e = start + (j * SEG_STEP + SEG_HALF) / SAMPLE_RATE
            if spans and s - spans[-1][1] < JOIN:
                spans[-1] = (spans[-1][0], e)
            else:
                spans.append((s, e))
        i = j
    return spans


# ---- calls -----------------------------------------------------------------------------------------
# A call has the user alone on the microphone and everyone else on the computer audio, and with
# headphones each track hears only its side, so a change of side needs no model: it is where the
# other track speaks. Frames of TURN_FRAME; a track speaks in a frame above TRACK_FLOOR (int16
# RMS; a gate's silence and a quiet line are below), however loud the other one is: requiring it
# to be twice as loud found 27 of 56 interruptions said over someone on the synthetic calls,
# against 55 of 56 without (add-call-turns design.md). A run of the main side's speech shorter
# than TURN_HOLD inside the other side's does not end it.
TURN_FRAME = 0.05
TRACK_FLOOR = 100.0
TURN_HOLD = 0.2
# In a call only turns of a second or more are cut out, on either track. On a real 20-minute
# call, cutting from 0.4 s made 276 passages of the 60 uncut ones, 115 of them under 1.5 s and 25
# heard as "Gracias." (backchannels, breaths and the line's noise are turns too); from 1 s, 122
# passages, 6 under 1.5 s, 1 "Gracias.". On the synthetic calls it catches fewer interruptions
# under a second (add-call-turns design.md).
CALL_MIN_TURN = 1.0


def _speaks(part: np.ndarray, rate: int) -> np.ndarray:
    """Per TURN_FRAME frame of (N, 2) samples, whether each track speaks: (frames, 2) bools."""
    n = max(1, int(TURN_FRAME * rate))
    f = len(part) // n
    x = part[:f * n].astype(np.float64).reshape(f, n, -1)
    return np.sqrt((x ** 2).mean(axis=1)) > TRACK_FLOOR


# A call whose two tracks are the same sound (both captures ended up on the microphone, see
# audio/pipewire.py): in two such real calls 54% and 100% of the frames with speech had the
# tracks within 12% of each other, against under 1% in two calls recorded right.
SAME_LEVEL = 0.12  # in log10, about 1 dB
SAME_TRACKS = 0.3  # share of speech frames at the same level above which the tracks are one


def tracks_differ(stereo: np.ndarray, rate: int) -> bool:
    """Whether a call's tracks hold different sides, rather than one sound recorded twice."""
    on = _speaks(stereo, rate)
    n = max(1, int(TURN_FRAME * rate))
    f = len(on)
    if not f or not on.any():
        return True
    rms = np.sqrt((stereo[:f * n].astype(np.float64).reshape(f, n, 2) ** 2).mean(axis=1))
    ratio = np.abs(np.log10(np.maximum(rms[:, 0], 1.0) / np.maximum(rms[:, 1], 1.0)))
    speech = on.any(axis=1)
    return float((ratio[speech] < SAME_LEVEL).mean()) < SAME_TRACKS


def track_turns(stereo: np.ndarray, rate: int, start: float, end: float,
                min_turn: float = MIN_TURN) -> list[tuple[float, float]]:
    """Spans (seconds) of a call's passage from `start` to `end` where the side that is not the
    passage's main one speaks for at least `min_turn`; `stereo` is (N, 2) at `rate`."""
    on = _speaks(stereo[int(start * rate):int(end * rate)], rate)
    if not len(on):
        return []
    main = int(on[:, 1].sum() > on[:, 0].sum())
    mine, other = on[:, main], on[:, 1 - main]
    runs: list[list[int]] = []  # [first frame, end frame, frames of the other side]
    i, f = 0, len(on)
    while i < f:
        if not other[i]:
            i += 1
            continue
        j = i
        while j < f and other[j]:
            j += 1
        if runs and (i - runs[-1][1]) * TURN_FRAME < JOIN and mine[runs[-1][1]:i].sum() * TURN_FRAME < TURN_HOLD:
            runs[-1][1] = j
            runs[-1][2] += j - i
        else:
            runs.append([i, j, j - i])
        i = j
    return [(start + a * TURN_FRAME, start + b * TURN_FRAME) for a, b, frames in runs
            if frames * TURN_FRAME >= min_turn]


TURN_SHARE = 0.3  # an interrupting piece is the other side's when that side speaks in this much of it


def interrupting_sides(stereo: np.ndarray, rate: int, spans: Sequence[tuple[float, float]], sides: Sequence[int],
                       interrupting: Sequence[bool]) -> list[int]:
    """Sides of a call's passages with the interruptions corrected: talking over someone, the
    interrupter is often the quieter track, but a piece cut out of a passage where the other side
    speaks is that side's (on the synthetic calls this took interruptions said over someone shown
    as someone else, cut from the mix, from 32 of 56 to 46). The voice around a piece is the
    passage before it (after it, at the start)."""
    out = list(sides)
    for i, (start, end) in enumerate(spans):
        if not interrupting[i]:
            continue
        host = next((sides[j] for j in range(i - 1, -1, -1) if not interrupting[j]),
                    next((sides[j] for j in range(i + 1, len(spans)) if not interrupting[j]), sides[i]))
        on = _speaks(stereo[int(start * rate):int(end * rate)], rate)
        if len(on) and on[:, 1 - host].mean() >= TURN_SHARE:
            out[i] = 1 - host
    return out


def split_spans(spans: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Overlapping spans as adjacent ones, cut at every edge: a change between two people on the
    computer audio inside the call's turn keeps its own piece."""
    edges = sorted({x for s in spans for x in s})
    out: list[tuple[float, float]] = []
    for a, b in zip(edges, edges[1:]):
        if any(s <= a and b <= e for s, e in spans):
            out.append((a, b))
    return out


# ---- clustering ---------------------------------------------------------------------------------

def cluster(embs: np.ndarray, threshold: float = THRESHOLD) -> list[int]:
    """Agglomerative clustering on cosine distance between cluster centroids.

    Repeatedly merges the two closest clusters until no two are closer than `threshold`; the
    similarity matrix is updated only for the merged cluster, so it stays fast for hours of
    passages. Returns a cluster index per embedding.
    """
    n = len(embs)
    if n == 0:
        return []
    sums = np.array(embs, dtype=np.float64)
    alive = np.ones(n, dtype=bool)
    owner = list(range(n))
    centroids = sums / np.linalg.norm(sums, axis=1, keepdims=True)
    sim = centroids @ centroids.T
    np.fill_diagonal(sim, -np.inf)
    while alive.sum() > 1:
        i, j = np.unravel_index(np.argmax(sim), sim.shape)
        if 1.0 - sim[i, j] > threshold:
            break
        sums[i] += sums[j]
        alive[j] = False
        sim[j, :] = -np.inf
        sim[:, j] = -np.inf
        owner = [i if o == j else o for o in owner]
        c = sums[i] / np.linalg.norm(sums[i])
        centroids[i] = c
        row = centroids @ c
        row[~alive] = -np.inf
        row[i] = -np.inf
        sim[i, :] = row
        sim[:, i] = row
    return owner


def _clusters(passages, embs: dict[int, np.ndarray], idx: list[int], threshold: float) -> list[list[int]]:
    """Passage indices grouped by voice, with speakers of very little speech folded in."""
    groups = cluster(np.stack([embs[i] for i in idx]), threshold)
    by_group: dict[int, list[int]] = {}
    for i, g in zip(idx, groups):
        by_group.setdefault(g, []).append(i)
    dur = {g: sum(passages[i][1] - passages[i][0] for i in members) for g, members in by_group.items()}
    centroid = {g: _unit(np.mean([embs[i] for i in members], axis=0)) for g, members in by_group.items()}
    # Fold speakers with little speech into the nearest real one (a cough, a short aside).
    big = [g for g in by_group if dur[g] >= MIN_SPEAKER_SECONDS] or [max(dur, key=dur.get)]
    for g in list(by_group):
        if g not in big:
            target = max(big, key=lambda b: float(centroid[g] @ centroid[b]))
            by_group[target] += by_group.pop(g)
    return list(by_group.values())


def label(passages: Sequence[tuple[float, float]], embs: dict[int, np.ndarray],
          threshold: float = THRESHOLD, tracks: Sequence[int] | None = None,
          interrupting: Sequence[bool] | None = None, glimpses: dict[int, np.ndarray] | None = None,
          ) -> tuple[list[int | None], dict[int, list[float]]]:
    """Speaker numbers 1..N per passage (None when nobody could be told apart) and centroids.

    `embs` maps passage index to embedding for passages long enough to have one; the others take
    the previous passage's speaker (or the next one's at the start). Speakers with very little
    speech join the nearest other speaker, and a recording with one speaker gets no labels.

    `tracks` gives, for a call recording, the track each passage is on (0 the microphone, 1 the
    computer audio). Voices are then clustered within each track, so a voice in the room and a
    voice in the call are never one speaker, the microphone's speakers are numbered first, and a
    short passage takes its speaker from its own track.

    `interrupting` marks passages that segmentation cut out of another voice's speech: they are
    someone other than the voice around them, so one that clustered with that voice, or was
    too short to embed, takes the nearest other speaker on its track, by its embedding or its
    `glimpses` embedding (of less than MIN_SECONDS of audio), or the only other one there is.
    """
    idx = sorted(embs)
    if not idx:
        return [None] * len(passages), {}
    side = list(tracks) if tracks is not None else [0] * len(passages)
    groups: list[list[int]] = []
    for t in sorted({side[i] for i in idx}):
        groups += _clusters(passages, embs, [i for i in idx if side[i] == t], threshold)
    if len(groups) < 2:
        return [None] * len(passages), {}
    of: dict[int, int] = {i: g for g, members in enumerate(groups) for i in members}
    # Number speakers by track, then in order of first appearance.
    numbers: dict[int, int] = {}
    for i in sorted(of, key=lambda i: (side[i], i)):
        numbers.setdefault(of[i], len(numbers) + 1)
    out: list[int | None] = [numbers[of[i]] if i in of else None for i in range(len(passages))]
    # Short passages: the previous speaker on the same track, or the next one's at its start; then,
    # on a track with no voice of its own, its neighbors' on any track.
    last: dict[int, int] = {}
    for i in range(len(out)):
        if out[i] is None:
            out[i] = last.get(side[i])
        if out[i] is not None:
            last[side[i]] = out[i]
    following: dict[int, int] = {}
    for i in range(len(out) - 1, -1, -1):
        if out[i] is None:
            out[i] = following.get(side[i])
        if out[i] is not None:
            following[side[i]] = out[i]
    for i in range(len(out)):
        if out[i] is None and i > 0:
            out[i] = out[i - 1]
    for i in range(len(out) - 1, -1, -1):
        if out[i] is None and i + 1 < len(out):
            out[i] = out[i + 1]
    centroid = {numbers[g]: _unit(np.mean([embs[i] for i in members], axis=0))
                for g, members in enumerate(groups)}
    if interrupting is not None:
        track_of = {numbers[g]: side[members[0]] for g, members in enumerate(groups)}
        glimpses = glimpses or {}
        for i in range(len(out)):
            if not interrupting[i]:
                continue
            # The voice it interrupts: the nearest passage before it that is not an interruption.
            around = [j for j in range(i - 1, -1, -1) if not interrupting[j]][:1] or \
                [j for j in range(i + 1, len(out)) if not interrupting[j]][:1]
            if not around:
                continue
            host = out[around[0]]
            others = [n for n in centroid if n != host and track_of[n] == side[i]]
            if not others or (i in embs and out[i] != host):
                continue
            v = embs.get(i, glimpses.get(i))
            if v is not None:
                out[i] = max(others, key=lambda n: float(v @ centroid[n]))
            elif len(others) == 1:
                out[i] = others[0]
    centroids = {n: [round(float(x), 5) for x in c] for n, c in centroid.items()}
    return out, centroids


def louder_track(stereo: np.ndarray, spans: Sequence[tuple[float, float]], rate: int = SAMPLE_RATE) -> list[int]:
    """For each span of a call's (N, 2) samples, the side that holds it: 0 the microphone, 1 the
    computer audio.

    With headphones the microphone hears only the room and the computer audio only the call, so
    the track that speaks says which side spoke. Frame by frame, the track louder against its own
    usual speech level wins the frame, and the side that wins more frames holds the span. Two
    things on a real 77-minute call made plain loudness over the span fail: the microphone's
    speech sat about 10 dB above the computer audio's, so a second of the user inside ten seconds
    of the call made the whole passage the microphone's; and while the user spoke, the call track
    carried their voice back from the other side's speakerphone 15-20 dB down, enough to outlast
    a short reply if only time speaking were counted. Judged by voiceprint (the microphone only
    ever has the user), loudness put 26 of 343 passages on the wrong side, this 10, where every
    one left was a clip of 1-2 s whose level said the user (a voiceprint of that little is weak).
    """
    n = max(1, int(TURN_FRAME * rate))
    f = len(stereo) // n
    if not f:
        return [0] * len(spans)
    rms = np.sqrt((stereo[:f * n].astype(np.float64).reshape(f, n, 2) ** 2).mean(axis=1))
    on = rms > TRACK_FLOOR
    level = np.log10(np.maximum(rms, 1.0))
    usual = np.array([np.median(level[on[:, k], k]) if on[:, k].any() else 0.0 for k in (0, 1)])
    rel = level - usual
    mic_wins = on[:, 0] & (rel[:, 0] > rel[:, 1])
    call_wins = on[:, 1] & ~(on[:, 0] & (rel[:, 0] > rel[:, 1]))
    out = []
    for start, end in spans:
        a = min(f, int(start / TURN_FRAME))
        b = min(f, max(a + 1, int(round(end / TURN_FRAME))))
        mic, call = int(mic_wins[a:b].sum()), int(call_wins[a:b].sum())
        if mic == call:  # nothing above the floor: the louder track, as before
            part = rms[a:b]
            out.append(0 if not len(part) or part[:, 0].mean() >= part[:, 1].mean() else 1)
        else:
            out.append(0 if mic > call else 1)
    return out


def _unit(v: np.ndarray) -> np.ndarray:
    return v / max(1e-9, float(np.linalg.norm(v)))


def similarity(a, b) -> float:
    return float(_unit(np.asarray(a, dtype=np.float64)) @ _unit(np.asarray(b, dtype=np.float64)))
