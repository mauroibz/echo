"""Known people and terms (stdlib only): the store, the names a job is given, learning, correction.

The dictionary is ``glossary.toml`` in the config folder, plain enough to edit by hand::

    muted = ["Cosa"]

    [[people]]
    name = "Lucía Fernández"
    aliases = ["Lucia Fernandez"]
    used = "2026-10-24T10:00:00+02:00"

    [[terms]]
    name = "Surus"
    aliases = ["surus", "Zurus"]
    used = ""

It is used in two layers. While transcribing, the decoder is pushed toward the spelling of the most
recently used entries and of the names in the recording's own line (worker/asr.py). After
transcribing, the corrector works on a copy of the model output (``transcript.corrected.json``): it
replaces the recorded aliases, and any capitalized word that is no known word or name but sounds
like one of those names (sounds.py), so a name entered once is fixed however the model spells it.
Every replacement is logged so the editor can underline it and undo it; undoing one made by sound
is remembered in the entry's ``never`` list and holds in every recording. The model output itself is
never changed.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any

from . import paths, sounds
from .fsutil import atomic_write_json, atomic_write_text, read_json
from .library import CORRECTED, EDITED, TRANSCRIPT
from .worker.planning import join_text

log = logging.getLogger(__name__)

PEOPLE = "people"
TERMS = "terms"
KINDS = (PEOPLE, TERMS)
NAMES_MAX = 60  # names given to a job, most recently used first
FUZZY_RATIO = 0.9  # multi-token names matched this closely are corrected
# A word this close in sound to a known name is that name misspelled. Measured 2026-12-24 on 56
# recordings: the spellings of one name the model did not know lay at 0 to 0.16 (it wrote 17), and
# the nearest words that were something else at 0.2.
SOUND_LIMIT = 0.175
SOUND_MIN = 5  # shorter names sound like too many other words
CORRECTOR = 2  # goes up when the corrector's rules change, so finished transcripts are corrected again

_WORD = re.compile(r"\w+(?:['’-]\w+)*")


def fold(text: str) -> str:
    """Lower case without accents (ñ stays distinct from n only by case folding rules of NFD)."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).casefold()


def tokens(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group()) for m in _WORD.finditer(text)]


@cache
def common_words() -> frozenset[str]:
    """Folded forms of the 5,000 most frequent Spanish words (see data/es_common.LICENSE.txt)."""
    return _word_list("es_common.txt")


@cache
def given_names() -> frozenset[str]:
    """Folded first names common in Spanish: a Renata heard next to a known Renato is a Renata."""
    return _word_list("es_names.txt")


def _word_list(name: str) -> frozenset[str]:
    try:
        text = (Path(__file__).with_name("data") / name).read_text(encoding="utf-8")
    except OSError:
        return frozenset()
    return frozenset(fold(w) for w in text.split())


# ---- the store ----------------------------------------------------------------------------------

@dataclass
class Entry:
    kind: str
    name: str
    aliases: list[str] = field(default_factory=list)
    used: str = ""  # ISO time of the last transcription request that included it
    never: list[str] = field(default_factory=list)  # words that sound like it and are not it

    def spellings(self) -> list[str]:
        return [self.name, *self.aliases]


class Unreadable(OSError):
    """The dictionary file does not parse; it is not saved over until it does."""


@dataclass
class Dictionary:
    entries: list[Entry] = field(default_factory=list)
    muted: list[str] = field(default_factory=list)
    path: Path | None = None
    broken: str = ""  # why the file could not be read; such a dictionary is never saved

    # ---- lookup ----
    def find(self, name: str) -> Entry | None:
        f = fold(name)
        return next((e for e in self.entries if fold(e.name) == f), None)

    def knows(self, word: str) -> bool:
        """True if the word is an entry, one of its aliases or muted."""
        f = fold(word)
        if any(fold(m) == f for m in self.muted):
            return True
        return any(fold(s) == f for e in self.entries for s in e.spellings())

    def is_muted(self, word: str) -> bool:
        f = fold(word)
        return any(fold(m) == f for m in self.muted)

    # ---- changes ----
    def add(self, kind: str, name: str, aliases=()) -> Entry:
        """Add an entry, or merge the aliases into the existing one with that name."""
        if kind not in KINDS:
            raise ValueError(kind)
        name = " ".join(name.split())
        if not name:
            raise ValueError("empty name")
        e = self.find(name)
        if e is None:
            e = Entry(kind, name)
            self.entries.append(e)
        for a in aliases:
            a = " ".join(a.split())
            if a and a != e.name and a not in e.aliases:
                e.aliases.append(a)
        return e

    def remove(self, name: str) -> bool:
        e = self.find(name)
        if e is None:
            return False
        self.entries.remove(e)
        _rename_voice(e.name, None)
        return True

    def merge(self, source: str, target: str) -> Entry:
        """Fold `source` into `target`: one entry remains with the aliases of both."""
        src, dst = self.find(source), self.find(target)
        if src is None or dst is None or src is dst:
            raise KeyError(source if src is None else target)
        for s in src.spellings():
            if s != dst.name and s not in dst.aliases:
                dst.aliases.append(s)
        dst.never += [w for w in src.never if w not in dst.never]
        dst.used = max(dst.used, src.used)
        self.entries.remove(src)
        _rename_voice(src.name, dst.name)
        return dst

    def mute(self, word: str) -> None:
        if not self.is_muted(word):
            self.muted.append(word)

    def reject(self, name: str, word: str) -> bool:
        """`word` is not a misspelling of `name`, in any recording. False when no entry has it."""
        found = [e for e in self.entries if any(fold(t) == fold(name) for *_x, t in tokens(e.name))]
        for e in found:
            if fold(word) not in map(fold, e.never):
                e.never.append(word)
        return bool(found)

    def touch(self, names, when: str | None = None) -> None:
        when = when or datetime.now().astimezone().isoformat(timespec="seconds")
        for n in names:
            e = self.find(n)
            if e is not None:
                e.used = when

    # ---- persistence ----
    def save(self, path: Path | None = None) -> None:
        if self.broken:
            raise Unreadable(f"The dictionary file could not be read ({self.broken}); fix it or remove it first.")
        path = path or self.path or dictionary_path()
        lines = ["# Echo dictionary: people and terms, learned from your corrections. Hand edits are fine.\n"]
        lines.append(f"muted = {_toml_list(self.muted)}\n")
        for kind in KINDS:
            for e in sorted((e for e in self.entries if e.kind == kind), key=lambda e: fold(e.name)):
                lines.append(f"\n[[{kind}]]\nname = {_toml_str(e.name)}\naliases = {_toml_list(e.aliases)}\n"
                             f"used = {_toml_str(e.used)}\n"
                             + (f"never = {_toml_list(e.never)}\n" if e.never else ""))
        atomic_write_text(path, "".join(lines), mkdir=True)
        self.path = path

    def version(self) -> str:
        """Changes whenever anything the corrector uses changes."""
        data = sorted((e.kind, e.name, tuple(e.aliases), tuple(e.never)) for e in self.entries)
        return hashlib.sha256(json.dumps([CORRECTOR, data, sorted(self.muted)], ensure_ascii=False).encode()).hexdigest()[:16]


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _toml_list(items) -> str:
    return "[" + ", ".join(_toml_str(i) for i in items) + "]"


def dictionary_path() -> Path:
    return paths.config_dir() / "glossary.toml"


def load(path: Path | None = None) -> Dictionary:
    """Read the dictionary. A missing file is an empty dictionary. A file that does not parse
    (a hand edit with a typo, or an editor half-way through saving) is left exactly as it is: the
    result is marked broken and refuses to be saved, so nothing written over it can lose entries."""
    path = path or dictionary_path()
    d = Dictionary(path=path)
    if not path.exists():
        return d
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError) as e:
        log.warning("dictionary unreadable: %s", e)
        d.broken = str(e)
        return d
    d.muted = [m for m in raw.get("muted", []) if isinstance(m, str)]
    for kind in KINDS:
        for item in raw.get(kind, []):
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
                continue
            aliases = [a for a in item.get("aliases", []) if isinstance(a, str)]
            used = item.get("used", "")
            never = [w for w in item.get("never", []) if isinstance(w, str)]
            d.entries.append(Entry(kind, item["name"].strip(), aliases, used if isinstance(used, str) else str(used),
                                   never))
    return d


_cached: tuple[tuple[int, int] | None, Dictionary] | None = None


def current() -> Dictionary:
    """The dictionary, re-read only when the file changed (the window asks every second)."""
    global _cached
    path = dictionary_path()
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    if _cached is None or _cached[0] != stamp or _cached[1].path != path:
        fresh = load(path)
        if fresh.broken and _cached is not None and _cached[1].path == path and not _cached[1].broken:
            # Keep using the last good copy until the file parses again (also read-only: a
            # change goes through update(), which reads the file and refuses while it is broken).
            _cached = (stamp, _cached[1])
        else:
            _cached = (stamp, fresh)
    return _cached[1]


def update(change) -> Dictionary:
    """Load, apply `change(d)`, save, and return the saved dictionary."""
    d = load()
    change(d)
    d.save()
    return current()


# ---- voices ----------------------------------------------------------------------------------
# A person named as a speaker keeps a voice signature (the average of their speaker centroids),
# so later recordings can suggest them. Kept next to the dictionary rather than in it: 256
# numbers per person would bury the names in a file meant for reading.

def voices_path() -> Path:
    return paths.config_dir() / "voices.json"


def voices() -> dict[str, dict]:
    try:
        data = read_json(voices_path())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remember_voice(name: str, centroid: list[float], recording: str | None = None) -> None:
    """Fold a speaker's centroid into the person's voice: the mean of one centroid per recording.

    Naming them again in `recording` (after a rename, a merge or a new transcription) replaces that
    recording's part instead of adding it once more: a recording named five times used to weigh
    five, and one wrong name, repeated, became the voice.
    """
    data = voices()
    rest, rest_n, parts = _voice_parts(data.get(name), len(centroid))
    c = [round(float(x), 5) for x in centroid]
    if recording:
        parts[recording] = c
    else:
        rest = [a + b for a, b in zip(rest, c)] if rest else c
        rest_n += 1
    _save_voice(data, name, rest, rest_n, parts)


def forget_voice_part(name: str, recording: str) -> None:
    """Take what `recording` taught about `name`'s voice back out (the speaker was named wrong)."""
    data = voices()
    if name not in data:
        return
    rest, rest_n, parts = _voice_parts(data[name], len(data[name].get("voice") or []))
    if parts.pop(recording, None) is not None:
        _save_voice(data, name, rest, rest_n, parts)


def _voice_parts(entry: dict | None, size: int) -> tuple[list[float] | None, int, dict[str, list[float]]]:
    """(sum of the parts not kept by recording, their count, the parts by recording) of a voice.
    A voice learned before parts were kept is all "rest": its mean times its count."""
    if not entry or len(entry.get("voice") or []) != size:
        return None, 0, {}
    parts = {k: v for k, v in (entry.get("parts") or {}).items() if len(v) == size}
    n = int(entry.get("recordings", 1))
    rest_n = max(0, n - len(parts))
    if not rest_n:
        return None, 0, parts
    rest = [x * n - sum(p[i] for p in parts.values()) for i, x in enumerate(entry["voice"])]
    return rest, rest_n, parts


def _save_voice(data: dict, name: str, rest, rest_n: int, parts: dict) -> None:
    n = rest_n + len(parts)
    if not n:
        data.pop(name, None)
    else:
        total = list(rest) if rest else [0.0] * len(next(iter(parts.values())))
        for v in parts.values():
            total = [a + b for a, b in zip(total, v)]
        entry: dict[str, Any] = {"voice": [round(x / n, 5) for x in total], "recordings": n}
        if parts:
            entry["parts"] = parts
        data[name] = entry
    atomic_write_json(voices_path(), data, mkdir=True)


def recognize(centroid, similarity, threshold: float) -> str | None:
    """The person whose voice is closest to `centroid`, if at least `threshold` similar."""
    best, score = None, threshold
    for name, v in voices().items():
        if len(v.get("voice", [])) == len(centroid):
            s = similarity(centroid, v["voice"])
            if s >= score:
                best, score = name, s
    return best


def forget_voice(name: str) -> None:
    """Drop a person's voice (learned wrong); naming them again teaches it anew."""
    _rename_voice(name, None)


def rename_voice(old: str, new: str) -> None:
    """Keep a voice under a new name (the user changed their own name in Settings)."""
    _rename_voice(old, new)


def _rename_voice(old: str, new: str | None) -> None:
    data = voices()
    if old in data:
        v = data.pop(old)
        if new and new not in data:
            data[new] = v
        atomic_write_json(voices_path(), data, mkdir=True)


# ---- the names a job is given ------------------------------------------------------------------

def line_names(line: str) -> list[str]:
    """The names in a recording's own line ("Budget, with Lucía Fernández, Bruno"): its runs of
    capitalized words that are not common words."""
    out: list[str] = []
    end = None
    for a, b, word in tokens(line):
        if not word[:1].isupper() or (fold(word) in common_words() and fold(word) not in given_names()):
            end = None
            continue
        if end is not None and not line[end:a].strip():
            out[-1] = f"{out[-1]} {word}"
        else:
            out.append(word)
        end = b
    return list(dict.fromkeys(out))


def job_names(d: Dictionary, line: str = "") -> tuple[list[str], list[str]]:
    """(names a transcription is given, the entries among them): those in the recording's line, then
    the entries, most recently used first."""
    own = line_names(line)
    entries = [e.name for e in sorted(d.entries, key=lambda e: e.used, reverse=True)]
    names = list(dict.fromkeys([*own, *entries]))[:NAMES_MAX]
    return names, [n for n in names if n in entries]


def name_words(names) -> list[str]:
    """The single words of `names` worth listening for: capitalized, of four letters or more, and not
    common words."""
    words = [t for n in names for *_x, t in tokens(n)]
    return list(dict.fromkeys(w for w in words if len(w) >= 4 and w[0].isupper() and fold(w) not in common_words()))


def push_words(names) -> list[str]:
    """Those of `name_words` the decoder is pushed to spell. Not the common first names: the model
    writes them unaided, and pushed toward a full name it wrote that where the nickname was said."""
    return [w for w in name_words(names) if fold(w) not in given_names()]


# ---- learning from corrections ----------------------------------------------------------------

@dataclass(frozen=True)
class Candidate:
    kind: str
    name: str
    alias: str = ""  # the model's spelling, recorded as an alias when accepted


def _seen_path() -> Path:
    return paths.state_dir() / "candidates.json"


def _load_seen() -> dict[str, list[str]]:
    try:
        data = read_json(_seen_path())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def kind_of(name: str) -> str:
    """Two or more capitalized words look like a person's name; anything else is a term."""
    caps = [t for _a, _b, t in tokens(name) if t[:1].isupper()]
    return PEOPLE if len(caps) >= 2 else TERMS


def _sentence_start(text: str, pos: int) -> bool:
    i = pos - 1
    while i >= 0 and text[i] in " \t\"'«“(":
        i -= 1
    return i < 0 or text[i] in ".!?¿¡…\n:"


def replacements(model_text: str, edited_text: str) -> list[tuple[str, str, int]]:
    """(model words, edited words, position in the edited text) for every replacement of one to
    three words, found by aligning the folded words of both texts."""
    mt, et = tokens(model_text), tokens(edited_text)
    sm = difflib.SequenceMatcher(None, [fold(t) for *_x, t in mt], [fold(t) for *_x, t in et], autojunk=False)
    changes: list[list[int]] = []  # [model start, model end, edited start, edited end] in tokens
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        # An "equal" folded run can still hide case or accent changes ("surus" -> "Surus").
        if op == "equal":
            parts = [[i1 + k, i1 + k + 1, j1 + k, j1 + k + 1] for k in range(i2 - i1) if mt[i1 + k][2] != et[j1 + k][2]]
        elif op == "replace":
            parts = [[i1, i2, j1, j2]]
        else:
            parts = []
        for part in parts:
            # Adjacent changes are one replacement: "lucia fernandes" -> "Lucía Fernández".
            if changes and changes[-1][1] == part[0] and changes[-1][3] == part[2] and part[2] > 0 \
                    and not edited_text[et[part[2] - 1][1]:et[part[2]][0]].strip():
                changes[-1][1], changes[-1][3] = part[1], part[3]
            else:
                changes.append(part)
    out = []
    for a1, a2, b1, b2 in changes:
        if 1 <= b2 - b1 <= 3:
            before = model_text[mt[a1][0]:mt[a2 - 1][1]]
            after = edited_text[et[b1][0]:et[b2 - 1][1]]
            if before != after:
                out.append((before, after, et[b1][0]))
    return out


def edit_candidates(model_text: str, edited_text: str, d: Dictionary, rec_id: str = "",
                    remember: bool = True) -> list[Candidate]:
    """Words the user replaced that look like names or terms worth learning.

    A replacement of one to three words qualifies when its new spelling starts with a capital
    letter away from a sentence start, or when the same replacement was made in another
    recording. Known and muted words are skipped, and so are pure case or accent changes of
    common words ("como" → "cómo"). With `remember`, replacements are counted per recording in
    the state folder so a second recording can confirm a lower-case term.
    """
    seen = _load_seen()
    changed_seen = False
    out: list[Candidate] = []
    common = common_words()
    for before, after, pos in replacements(model_text, edited_text):
        if d.knows(after):
            continue
        words = [fold(t) for *_x, t in tokens(after)]
        if fold(before) == fold(after) and all(w in common for w in words):
            continue  # case or accent fix of ordinary words
        key = f"{fold(before)}\t{after}"
        recs = seen.setdefault(key, [])
        if rec_id and rec_id not in recs:
            recs.append(rec_id)
            changed_seen = True
        capital = after[:1].isupper() and not _sentence_start(edited_text, pos)
        twice = len(recs) >= 2
        if not (capital or twice):
            continue
        if len(words) == 1 and words[0] in common and not capital:
            continue
        cand = Candidate(kind_of(after), after, before)
        if cand not in out:
            out.append(cand)
    if remember and changed_seen:
        try:
            atomic_write_json(_seen_path(), seen, mkdir=True)
        except OSError:
            pass
    return out


def new_aliases(model_text: str, edited_text: str, d: Dictionary) -> list[tuple[str, str]]:
    """(entry name, model spelling) where the user corrected a known name from a spelling the
    dictionary did not have yet: that spelling becomes another alias, so it is fixed everywhere."""
    out = []
    common = common_words()
    for before, after, _pos in replacements(model_text, edited_text):
        e = d.find(after)
        words = [fold(t) for *_x, t in tokens(before)]
        if e is None or d.knows(before) or (len(words) == 1 and words[0] in common):
            continue
        if (e.name, before) not in out:
            out.append((e.name, before))
    return out


def title_candidates(title: str, first_sentence: str, d: Dictionary) -> list[Candidate]:
    """Capitalized words in a title the user typed, other than its first word and common words."""
    out = []
    first_folded = {fold(t) for *_x, t in tokens(first_sentence)}
    toks = tokens(title)
    common = common_words()
    run: list[tuple[int, int, str]] = []

    def flush():
        # Titles start with a capital anyway: a common first word is not part of a name
        # ("Charla Surus"), and any first word counts only as part of a longer one.
        if run and run[0] is toks[0] and (len(run) == 1 or fold(run[0][2]) in common):
            run.pop(0)
        if run:
            name = title[run[0][0]:run[-1][1]]
            if not d.knows(name) and not (len(run) == 1 and fold(name) in common) \
                    and not all(fold(t) in first_folded for *_x, t in run):
                out.append(Candidate(kind_of(name), name))
        run.clear()

    for tok in toks:
        word = tok[2]
        if word[:1].isupper() and not word.isdigit():
            if run and title[run[-1][1]:tok[0]].strip():
                flush()
            run.append(tok)
        else:
            flush()
    flush()
    return out[:3]


# ---- the corrector ---------------------------------------------------------------------------

def _replacements(d: Dictionary) -> list[tuple[list[str], str]]:
    """(folded tokens, canonical name) for every spelling to replace, longest first.

    The canonical name is included so the model's case variants ("surus") are fixed too. A
    single common word is never a spelling to replace: "luz" stays "luz" even with a Luz in the
    dictionary.
    """
    out = []
    common = common_words()
    for e in d.entries:
        for spelling in e.spellings():
            words = [fold(t) for *_x, t in tokens(spelling)]
            if words and not (len(words) == 1 and words[0] in common):
                out.append((words, e.name))
    out.sort(key=lambda r: -len(r[0]))
    return out


class _BySound:
    """The names a word may be a misspelling of, and the answers already worked out."""

    def __init__(self, d: Dictionary, names=()):
        words = name_words([*(e.name for e in d.entries), *names])
        self.names = [w for w in words if len(sounds.key(w)) >= SOUND_MIN and not w.isupper()]
        # A word of any entry, alias or name of this recording is right as it is.
        self.known = {fold(t) for s in [*(s for e in d.entries for s in e.spellings()), *d.muted, *names]
                      for *_x, t in tokens(s)}
        self.never = {(fold(w), fold(t)) for e in d.entries for w in e.never for *_x, t in tokens(e.name)}
        self._answers: dict[str, str | None] = {}

    def name(self, word: str) -> str | None:
        if word not in self._answers:
            self._answers[word] = self._find(word)
        return self._answers[word]

    def _find(self, word: str) -> str | None:
        f = fold(word)
        if len(word) < 4 or not word[0].isupper() or word.isupper() or f in self.known \
                or f in common_words() or f in given_names():
            return None
        k = sounds.key(word)
        near = []
        for n in self.names:
            target = sounds.key(n)
            if len(k) < 2 or k[0] != target[0] or (k[1] != target[1] and not {k[1], target[1]} <= set("aeiou")):
                continue  # what starts differently is another word
            dist = sounds.distance(word, n)
            if dist <= SOUND_LIMIT and (f, fold(n)) not in self.never:
                near.append((dist, n))
        near.sort()
        if not near or (len(near) > 1 and near[0][0] == near[1][0]):
            return None  # nothing, or two names it could be
        return near[0][1]


def correct_segment(text: str, d: Dictionary, rejected: set[tuple[int, str]] = frozenset(),
                    by_sound: _BySound | None = None) -> tuple[str, list[dict[str, Any]]]:
    """Apply the dictionary to one passage. Returns (text, edits); positions refer to `text` as
    returned, `pos` to the original, and `sound` marks a word recognized by its sound. Rejected
    (pos, before) pairs are left alone."""
    by_sound = by_sound or _BySound(d)
    toks = tokens(text)
    folded = [fold(t) for *_x, t in toks]
    reps = _replacements(d)
    multi = [(e.name, [fold(t) for *_x, t in tokens(e.name)]) for e in d.entries
             if len(tokens(e.name)) >= 2]
    found: list[tuple[int, int, str]] = []  # token start, token end (exclusive), replacement
    taken = [False] * len(toks)
    for words, name in reps:
        n = len(words)
        for i in range(len(toks) - n + 1):
            if folded[i:i + n] == words and not any(taken[i:i + n]):
                found.append((i, i + n, name))
                for k in range(i, i + n):
                    taken[k] = True
    for name, words in multi:
        n = len(words)
        target = " ".join(words)
        for i in range(len(toks) - n + 1):
            if any(taken[i:i + n]):
                continue
            window = " ".join(folded[i:i + n])
            if window != target and difflib.SequenceMatcher(None, window, target).ratio() >= FUZZY_RATIO:
                found.append((i, i + n, name))
                for k in range(i, i + n):
                    taken[k] = True
    heard = set()
    for i, (_a, _b, word) in enumerate(toks):
        name = None if taken[i] else by_sound.name(word)
        if name:
            found.append((i, i + 1, name))
            heard.add(i)
    found.sort()
    out, edits, last, shift = [], [], 0, 0
    for i, j, name in found:
        a, b = toks[i][0], toks[j - 1][1]
        before = text[a:b]
        if before == name or (a, before) in rejected:
            continue
        out.append(text[last:a])
        start = a + shift
        out.append(name)
        edits.append({"pos": a, "start": start, "end": start + len(name), "before": before, "after": name,
                      **({"sound": True} if i in heard else {})})
        shift += len(name) - len(before)
        last = b
    out.append(text[last:])
    return "".join(out), edits


def correct(segments: list[dict], d: Dictionary, rejected: list[dict] = (), names=()) -> tuple[list[str], list[dict]]:
    """Corrected text of every segment and the edits, each tagged with its segment index. `names`
    are the recording's own, next to the dictionary's."""
    by_sound = _BySound(d, names)
    rej: dict[int, set[tuple[int, str]]] = {}
    for r in rejected:
        rej.setdefault(r.get("segment", -1), set()).add((r.get("pos", -1), r.get("before", "")))
    texts, edits = [], []
    for k, seg in enumerate(segments):
        text, es = correct_segment(seg.get("text") or "", d, rej.get(k, set()), by_sound)
        texts.append(text)
        for e in es:
            edits.append({"segment": k, **e})
    return texts, edits


def apply(rec, d: Dictionary | None = None) -> bool:
    """Bring a recording's corrected copy up to date with the dictionary. Returns True if the
    file changed. Nothing is written for a recording the user has edited (their text wins) or
    whose transcript needs no correction."""
    t = rec.transcript()
    path = rec.path(CORRECTED)
    if t is None or not rec.path(TRANSCRIPT).exists():
        return False
    d = d if d is not None else load()
    old = read_corrected(rec)
    created = t.get("created", "")
    rejected = old.get("rejected", []) if old and old.get("transcript_created") == created else []
    if old and old.get("transcript_created") == created and old.get("dictionary") == d.version():
        return False
    if rec.path(EDITED).exists():
        return False  # the user's text is what they see; it is never corrected
    texts, edits = correct(t.get("segments", []), d, rejected, t.get("names") or ())
    if not edits and not rejected:
        if path.exists():
            path.unlink()
            return True
        return False
    segs = [{**s, "text": tx} for s, tx in zip(t.get("segments", []), texts)]
    atomic_write_json(path, {"version": 1, "transcript_created": created, "dictionary": d.version(),
                             "segments": texts, "text": join_text(segs, t.get("language", "es")), "edits": edits, "rejected": rejected})
    return True


def read_corrected(rec) -> dict | None:
    try:
        data = read_json(rec.path(CORRECTED))
    except (FileNotFoundError, ValueError):
        return None
    t = rec.transcript() or {}
    if data.get("transcript_created") != t.get("created"):
        return None  # left over from an earlier model run
    return data


def undo(rec, edit: dict) -> bool:
    """Restore the model's spelling at one corrected spot and remember not to correct it again: there,
    or in every recording when the word was only recognized by its sound (True is returned then)."""
    everywhere = False
    if edit.get("sound"):
        def reject(d: Dictionary) -> None:
            nonlocal everywhere
            everywhere = d.reject(edit["after"], edit["before"])

        try:
            update(reject)
        except OSError as e:
            log.warning("not remembered in the dictionary: %s", e)
            everywhere = False
    if everywhere:
        apply(rec)
        return True
    data = read_corrected(rec)
    if data is None:
        return False
    data.setdefault("rejected", []).append({"segment": edit["segment"], "pos": edit["pos"], "before": edit["before"]})
    data["dictionary"] = ""  # force a recompute with the new rejection
    atomic_write_json(rec.path(CORRECTED), data)
    apply(rec)
    return False
