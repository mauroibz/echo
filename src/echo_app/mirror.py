"""Mirrors: recordings copied, in Echo's own layout, to folders other machines and systems read (stdlib only).

A mirror is a folder and what goes there: every recording (a backup), or the chosen ones (a work
server): those ticked with the mirror's checkbox, those in some collections, or those with some
tags. Each is copied there as Echo stores it, so the folder is itself an Echo data folder:

    <mirror>/
        echo-mirror.json             says this is a mirror (an Echo opening it is read-only)
        recordings/<id>/             the recording's own files: meta.json, audio, transcripts,
                                     an extension's files (Echo Studio: summary.json, actions.json)
                                     and, for readers that are not Echo:
            transcript.md            the transcript with speakers and passage times
            summary.md, actions.md   each part an extension offers for bundles
            metadata.json            what the recording is, and every file with its SHA-256 and size
        sets/<set id>.json           linked sets with a mirrored recording

Several Echos (a desktop and a laptop) can write to one mirror: ids are unique across machines and
each Echo writes only its own recordings, so a homelab gathers everything and a work server gathers
what each machine chose. Nothing is removed from a mirror because a recording was deleted or lost
its tag: a mirror is an archive. Within a recording that is still mirrored, a file it no longer has
(an edit reverted) does go, so the copy reads as the recording does. The other way round, a copy
someone removed from the mirror (an uploader that frees the local folder once the cloud has it) is
not written again until the recording changes; a mirror that lost its `echo-mirror.json` (a new
disk) is filled again whole.

A mirror can take a smaller audio file instead of the recording's own: lossless audio (Echo's FLAC)
is re-encoded to Opus at 48 kb/s, checked to decode to the same length, and `meta.json` in the
mirror names it, so an Echo reading the mirror plays and transcribes it. The original stays home.

Some files stay home: those that exist only while recording or transcribing, voiceprints
(`transcript.voices.json`), and what an extension marks private through
`mirror_private(rec) -> {name: bytes or None}` (a filtered copy, or None to leave the file out).

Each file is written under a hidden temporary name and renamed into place; `meta.json` goes after
the files it describes, so an Echo reading the mirror never lists half a recording, and
`metadata.json` last of all. What was written is kept in `<data>/mirror.json` per mirror, so an
unchanged recording costs a `stat`; it is a cache.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import collections, locks
from .fsutil import atomic_write_bytes, atomic_write_json, fsync_dir, read_json
from .library import META as META_FILE
from .library import MIRROR_MARKER, READY, T_DONE, Library, Recording, clean_tag, fold_tag, tag_category

log = logging.getLogger(__name__)

MARKER = MIRROR_MARKER
LEDGER = "mirror.json"
LOCK = "mirror.lock"
METADATA = "metadata.json"
SCHEMA = 2  # metadata.json's layout; keys are only ever added
ALL = "*"  # the rule that takes every recording
ORIGINAL, OPUS = "original", "opus"  # a mirror's audio: the recording's own file, or a smaller copy
# The smaller copy: Opus at 48 kb/s for the whole file (both tracks of a call), about 26 MB an hour
# of call against 135 MB of FLAC (measured on a 33-minute two-track call: 75 MB -> 14 MB). Only
# lossless audio is re-encoded; an imported file is already compressed and goes as it is.
OPUS_BITRATE = "48k"
LOSSLESS = {".flac", ".wav", ".wave"}
# Files that exist only while a recording is made or transcribed: a copy would make the reading
# Echo think work is pending.
TRANSIENT = {"session.json", "status.json", "transcribe.requested", "transcribe.progress.json",
             "transcript.partial.json", "transcribe.error"}
PRIVATE = {"transcript.voices.json"}  # voiceprints stay on the machine that learned them
_DERIVED_RESERVED = {"audio", "metadata", "transcript", "meta"}

# States of a recording in a mirror, as the window shows them.
OFF = ""  # no mirror takes it
WAITING = "waiting"  # a mirror takes it, but it has no finished transcript yet
PENDING = "pending"  # changed since it was last copied, or never was
SYNCED = "synced"
FAILED = "failed"
_WORST = (FAILED, PENDING, WAITING, SYNCED, OFF)  # what a list row shows for several mirrors

_THREAD_LOCK = threading.Lock()  # one pass at a time in this process; the file lock covers others


# ---- mirrors and their rules ---------------------------------------------------------------------

@dataclass(frozen=True)
class Mirror:
    """A folder and what goes there: every recording, or the chosen ones. A recording is chosen by
    its check (a tag the window sets from a checkbox, so it travels in meta.json and works from
    `echo-app tag`), by its collection, or by one of `tags` (`client:` takes the whole category)."""
    folder: str
    tags: tuple[str, ...] = ()
    name: str = ""
    everything: bool = False
    check: str = ""  # the tag the checkbox sets; "" = no checkbox
    collections: tuple[str, ...] = ()
    audio: str = ORIGINAL  # ORIGINAL or OPUS

    @property
    def path(self) -> Path:
        return Path(self.folder).expanduser()

    def label(self) -> str:
        return self.name or self.path.name or str(self.path)


def parse_rules(text: str) -> list[str]:
    """Tags typed in Settings ("exportar, client:Acme, #project:", or "*") as rules, each once."""
    out: list[str] = []
    for raw in re.split(r"[,\n]", text):
        t = " ".join(raw.replace("#", " ").split())
        if t and fold_tag(t) not in {fold_tag(r) for r in out}:
            out.append(t)
    return [ALL] if ALL in out else out


def check_tag(name: str) -> str:
    """The tag a mirror's checkbox sets by default: its name as a plain tag ("Trabajo" -> "trabajo")."""
    return clean_tag(name.lower().replace(":", " ")) if name else ""


def normalized(m: dict) -> dict:
    """A mirror as settings keep it: {name, folder, everything, check, collections, tags, audio}. Reads the
    first form too ({folder, tags}: "*" was everything and the first plain tag acted as the check)."""
    folder = str(m.get("folder") or "").strip()
    tags = [str(t) for t in m.get("tags") or () if str(t).strip()]
    name = str(m.get("name") or "").strip() or Path(folder).name
    if "everything" in m or "check" in m or "collections" in m:
        everything = bool(m.get("everything"))
        check = clean_tag(str(m.get("check") or ""))
        cols = [str(c) for c in m.get("collections") or () if str(c).strip()]
    else:
        everything = ALL in tags
        plain = [t for t in tags if t != ALL and tag_category(fold_tag(t) + "x") is None]
        check = clean_tag(plain[0]) if plain else ""
        tags = [t for t in tags if t != ALL and fold_tag(t) != fold_tag(check)]
        cols = []
    tags = [t for t in tags if t != ALL]
    audio = OPUS if str(m.get("audio") or "") == OPUS else ORIGINAL
    return {"name": name, "folder": folder, "everything": everything, "check": "" if everything else check,
            "collections": [] if everything else cols, "tags": [] if everything else tags, "audio": audio}


def configured(cfg) -> list[Mirror]:
    """The mirrors in the settings that have a folder and something to take."""
    out = []
    for raw in cfg.mirrors:
        m = normalized(raw)
        if m["folder"] and (m["everything"] or m["check"] or m["collections"] or m["tags"]):
            out.append(Mirror(m["folder"], tuple(m["tags"]), m["name"], m["everything"], m["check"],
                              tuple(m["collections"]), m["audio"]))
    return out


def matching_tag(rec: Recording, m: Mirror) -> str | None:
    """Why the mirror takes the recording, or None: `*` when it takes everything, its check tag, the
    recording's collection as `collection:<name>`, or the first of its own tags a rule selects (a
    rule `client:Acme` selects that tag, `client:` every tag of the category), compared without case
    or accents like search. Tags people carry do not count: a meeting leaves only when the recording
    itself says so."""
    if m.everything:
        return ALL
    if m.check and fold_tag(m.check) in {fold_tag(t) for t in rec.meta.tags}:
        return m.check
    col = rec.meta.collection
    if col and any(collections.within(col, c) for c in m.collections):
        return f"collection:{col}"  # a folder sends the folders inside it too
    for rule in m.tags:
        if rule.strip() == ALL:
            return ALL
        r = fold_tag(rule.strip())
        whole_category = r.endswith(":") and tag_category(r + "x") is not None
        for tag in rec.meta.tags:
            t = fold_tag(tag)
            if t == r or (whole_category and tag_category(t) and t.startswith(r)):
                return tag
    return None


def checked(rec: Recording, m: Mirror) -> bool:
    """Whether the recording carries the mirror's check."""
    return bool(m.check) and fold_tag(m.check) in {fold_tag(t) for t in rec.meta.tags}


def set_checked(rec: Recording, m: Mirror, on: bool) -> None:
    """Tick or untick the mirror's check on a recording. Unticking a copied recording leaves its copy:
    a mirror is an archive."""
    if not m.check or checked(rec, m) == on:
        return
    tags = list(rec.meta.tags)
    rec.set_tags(tags + [m.check] if on else [t for t in tags if fold_tag(t) != fold_tag(m.check)])


def reason(tag: str) -> str:
    """Why a recording goes, for a sentence: "" for everything, else "(#tag)" or "(collection X)"."""
    if tag == ALL:
        return ""
    if tag.startswith("collection:"):
        return f" (folder {tag.split(':', 1)[1]})"
    return f" (#{tag})"


def ready(rec: Recording) -> bool:
    """Copied once finished and transcribed: a meeting without its transcript is half a meeting for
    whoever reads the mirror. Only looks at which files exist, so the list can ask on every repaint."""
    return rec.meta.state == READY and rec.transcript_status() == T_DONE


def is_mirror(folder: Path) -> bool:
    return (Path(folder) / MARKER).is_file()


def device() -> str:
    """The machine a recording was copied from, as metadata.json names it."""
    return platform.node() or "unknown"


def sends_folder(m: Mirror, name: str) -> str:
    """The folder whose choice sends `name` to the mirror (itself or one it is in), or ""."""
    return next((c for c in m.collections if collections.within(name, c)), "")


def set_folder_sent(cfg, m: Mirror, name: str, on: bool) -> bool:
    """Choose a folder (and so the folders inside it) for a mirror in the settings `cfg`, or take it
    out; saved by the caller. False when the mirror is not in the settings."""
    for raw in cfg.mirrors:
        d = normalized(raw)
        if d["folder"] != m.folder:
            continue
        cols = [c for c in d["collections"] if not collections.same(c, name)]
        if on:
            cols.append(collections.clean(name))
        raw.update(d, collections=cols)
        return True
    return False


def rename_folder(cfg, old: str, new: str) -> bool:
    """A folder renamed or moved: the mirrors that chose it, or a folder inside it, follow. True when
    the settings changed (saved by the caller)."""
    changed = False
    for raw in cfg.mirrors:
        d = normalized(raw)
        cols = []
        for c in d["collections"]:
            if collections.within(c, old):
                rest = collections.parts(c)[len(collections.parts(old)):]
                c = collections.join(new, collections.SEP.join(rest))
                changed = True
            if c and not any(collections.same(c, k) for k in cols):
                cols.append(c)
        if cols != d["collections"]:
            raw.update(d, collections=cols)
    return changed


# ---- what goes in a recording's folder -----------------------------------------------------------

def _part_name(key: str) -> str:
    name = re.sub(r"[^a-z0-9_-]+", "-", key.lower()).strip("-") or "part"
    return f"{name}-part" if name in _DERIVED_RESERVED else name


def documents(rec: Recording) -> dict[str, bytes]:
    """The files for readers that are not Echo: the transcript as Markdown with times, and each part
    an extension offers for bundles (so a new kind of document reaches mirrors by itself)."""
    from . import bundle, export

    text = rec.text().strip()
    md = export.note_head(rec, text=text) + "\n\n" + export._markdown_body(rec, text, True).strip() + "\n"
    out = {"transcript.md": md.encode("utf-8")}
    for key, _label, heading, part in bundle._offered(rec):
        out.setdefault(_part_name(key) + ".md", f"# {rec.meta.title}\n\n## {heading}\n\n{part}\n".encode("utf-8"))
    return out


def own_files(rec: Recording) -> dict[str, Path | bytes]:
    """The recording's files that go to a mirror: a path to copy, or the bytes to write instead
    (an extension's filtered copy)."""
    from . import extensions

    out: dict[str, Path | bytes] = {}
    try:
        entries = list(os.scandir(rec.folder))
    except OSError:
        return out
    for e in entries:
        if (e.is_file() and not e.name.startswith(".") and e.name not in TRANSIENT | PRIVATE
                and not e.name.endswith((".lock", ".tmp"))):
            out[e.name] = Path(e.path)
    for replaced in extensions.call("mirror_private", rec):
        for name, data in (replaced or {}).items():
            if data is None:
                out.pop(name, None)
            elif name in out:
                out[name] = bytes(data)
    return out


def metadata(rec: Recording, tag: str, files: dict[str, dict], audio: str | None = None,
             compact_from: str | None = None) -> dict:
    """What a reader needs to file the meeting without Echo. Extensions add keys through
    `mirror_metadata(rec) -> dict` (Echo Studio: the calendar event and the action items); a key
    Echo uses is never replaced."""
    from . import __version__, extensions, transcription
    from .cli_json import speakers_of
    from .export import _people

    start, end = rec.effective_span()
    d = {
        "schema": SCHEMA,
        "id": rec.id,
        "title": rec.meta.title,
        "created": rec.meta.created,
        "duration": rec.meta.duration,
        "crop": [start or 0.0, end] if start or end is not None else None,
        "language": transcription.language_of(rec),
        "tags": list(rec.meta.tags),
        "mirrored_for": tag,
        "collection": rec.meta.collection or None,
        "notes": rec.meta.notes,
        "people": _people(rec, rec.text()),
        "speakers": speakers_of(rec),
        "tracks": rec.meta.tracks,
        "source": rec.meta.source,
        "audio": audio or rec.meta.audio or None,
        "transcript_edited": rec.is_edited(),
        "device": device(),
        "files": files,
        "echo_version": __version__,
    }
    if compact_from:
        d["audio_compact"] = {"from": compact_from, "codec": "opus", "bitrate": OPUS_BITRATE}
    for extra in extensions.call("mirror_metadata", rec):
        if isinstance(extra, dict):
            for k, v in extra.items():
                d.setdefault(str(k), v)
    return d


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha_file(path: Path) -> str | None:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _copy_file(src: Path, dest: Path) -> str:
    """Copy through a hidden temporary file renamed into place; returns the copy's SHA-256."""
    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    h = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return h.hexdigest()


# ---- the ledger ----------------------------------------------------------------------------------

def ledger_path(lib: Library) -> Path:
    return lib.data_dir / LEDGER


def load_ledger(lib: Library) -> dict:
    """{"mirrors": {folder: {"recordings": {id: entry}}}}."""
    try:
        data = read_json(ledger_path(lib))
        if not isinstance(data, dict) or not isinstance(data.get("mirrors"), dict):
            raise ValueError
    except (OSError, ValueError):
        data = {"mirrors": {}}
    return data


def _entries(ledger: dict, m: Mirror) -> dict:
    return ledger["mirrors"].setdefault(str(m.path), {"recordings": {}})["recordings"]


def _stamp(rec: Recording) -> float:
    """Changes whenever anything in the recording's folder does: Echo and its extensions write every
    file by renaming a temporary one into place, which touches the folder."""
    try:
        return rec.folder.stat().st_mtime
    except OSError:
        return 0.0


@dataclass
class Result:
    folder: str = ""
    written: list[str] = field(default_factory=list)  # ids whose files changed
    unchanged: int = 0
    waiting: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # id -> why
    error: str = ""  # the whole pass could not run (no folder, not a mirror)

    def summary(self) -> str:
        name = Path(self.folder).expanduser().name or self.folder
        if self.error:
            return f"Mirror {name}: {self.error}"
        bits = []
        if self.written:
            bits.append(f"{len(self.written)} copied")
        if self.failed:
            bits.append(f"{len(self.failed)} failed")
        if self.waiting:
            bits.append(f"{len(self.waiting)} waiting for a transcript")
        return f"Mirror {name}: " + (", ".join(bits) if bits else f"{self.unchanged} up to date")


# ---- a pass --------------------------------------------------------------------------------------

def check_folder(lib: Library, folder: Path) -> str:
    """Why `folder` cannot take a mirror, or "". Echo never creates it (an unmounted drive must not
    be filled underneath), and never writes into a library that is not a mirror, its own included."""
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        return f"the folder {folder} is not there"
    try:
        here, mine = folder.resolve(), lib.data_dir.resolve()
        if here == mine or here.is_relative_to(mine) or mine.is_relative_to(here):
            return "it is this Echo's own recordings folder"
    except OSError:
        pass
    if (folder / "recordings").is_dir() and not is_mirror(folder):
        return f"{folder} holds an Echo library that is not a mirror"
    return ""


def sync(lib: Library, mirrors: list[Mirror], ids=None, force: bool = False) -> list[Result]:
    """Bring every mirror up to date: with `ids` only those recordings, else the whole library."""
    if lib.read_only or not mirrors:
        return []
    with _THREAD_LOCK:
        lock = locks.acquire(lib.data_dir / LOCK, wait=30.0)
        if lock is None:
            return [Result(m.folder, error="another Echo is writing the mirrors") for m in mirrors]
        try:
            ledger = load_ledger(lib)
            recs = lib.all() if ids is None else [r for r in (lib.get(i) for i in ids) if r is not None]
            results = [_sync_one(lib, m, recs, _entries(ledger, m), force) for m in mirrors]
            _save(lib, ledger)
            return results
        finally:
            lock.close()


def _sync_one(lib: Library, m: Mirror, recs: list[Recording], entries: dict, force: bool) -> Result:
    res = Result(m.folder)
    res.error = check_folder(lib, m.path)
    taken = [(r, tag) for r in recs if (tag := matching_tag(r, m)) is not None]
    if res.error:
        for rec, tag in taken:
            if ready(rec):  # shown on each recording, also on those never copied
                entries.setdefault(rec.id, {"tag": tag})["error"] = res.error
        return res
    dest = m.path
    fresh = not is_mirror(dest)
    try:
        if fresh:
            atomic_write_json(dest / MARKER, {"format": 1, "layout": "an Echo data folder written by Echo's mirror",
                                              "read": "recordings/<id>/metadata.json lists each recording's files"})
        (dest / "recordings").mkdir(exist_ok=True)
    except OSError as e:
        res.error = str(e)
        return res
    copied: set[str] = set()
    for rec, tag in taken:
        if not ready(rec):
            res.waiting.append(rec.id)
            continue
        copied.add(rec.id)
        entry = entries.get(rec.id, {})
        folder = dest / "recordings" / rec.id
        if (not force and entry.get("stamp") == _stamp(rec) and entry.get("tag") == tag and not entry.get("error")
                and entry.get("audio", ORIGINAL) == m.audio):
            if (folder / METADATA).is_file():
                res.unchanged += 1
                continue
            if not fresh and not folder.exists():
                # Its copy was taken away whole after it was written, by the user or by an uploader
                # that empties the folder once the cloud has the recording; writing it back would
                # undo that every pass. A half-removed copy (folder there, metadata.json gone) is
                # repaired below.
                entry["away"] = True
                res.unchanged += 1
                continue
        try:
            changed = _write(rec, folder, tag, entry, m.audio)
        except Exception as e:  # noqa: BLE001 - one recording's failure must not stop the others
            log.warning("mirror %s: %s failed: %s", dest, rec.id, e)
            entry["error"] = str(e) or type(e).__name__
            entry.setdefault("tag", tag)
            entries[rec.id] = entry
            res.failed[rec.id] = entry["error"]
            continue
        entries[rec.id] = entry
        if changed:
            res.written.append(rec.id)
        else:
            res.unchanged += 1
    _copy_sets(lib, dest, copied)
    return res


def _copy_sets(lib: Library, dest: Path, copied: set[str]) -> None:
    """Linked sets with a copied recording, so an Echo reading the mirror shows them linked; members
    the mirror lacks are skipped there, as a missing member is anywhere."""
    from . import sets

    for st in sets.load_all(lib):
        if not copied & set(st.members):
            continue
        src = sets._path(lib, st.id)
        try:
            data = src.read_bytes()
            target = dest / sets.SETS / src.name
            if not target.is_file() or target.read_bytes() != data:
                atomic_write_bytes(target, data, mkdir=True)
        except OSError as e:
            log.warning("mirror %s: set %s: %s", dest, st.id, e)


def _save(lib: Library, ledger: dict) -> None:
    try:
        atomic_write_json(ledger_path(lib), ledger)
    except OSError as e:
        log.warning("mirror: could not save %s: %s", LEDGER, e)


def compact_name(rec: Recording, audio: str) -> str | None:
    """The smaller copy's name when the mirror re-encodes this recording's audio, else None."""
    src = rec.audio_path
    if audio != OPUS or src is None or src.suffix.lower() not in LOSSLESS:
        return None
    return "audio.opus" if src.name != "audio.opus" else None


def _encode_opus(src: Path, dest: Path) -> str:
    """Encode `src` to Opus through a hidden temporary file renamed into place, after checking it
    decodes to the same length; returns the copy's SHA-256."""
    from .audio import ffmpeg

    fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp)
    try:
        track = ffmpeg.probe(src).track
        ffmpeg.extract_audio(src, track, tmp_path, ["-c:a", "libopus", "-b:a", OPUS_BITRATE, "-f", "opus"])
        ffmpeg.verify_extraction(src, track, tmp_path, ffmpeg.ENCODE)
        with open(tmp_path, "rb") as f:
            os.fsync(f.fileno())
        sha = _sha_file(tmp_path)
        os.replace(tmp_path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return sha


def _write(rec: Recording, folder: Path, tag: str, entry: dict, audio: str = ORIGINAL) -> bool:
    """Write one recording's folder in a mirror; `entry` is updated in place. True when a file changed."""
    stamp = _stamp(rec)  # before reading, so a change made while copying shows as pending next time
    folder.mkdir(exist_ok=True)
    changed = False
    known: dict = entry.get("files") or {}  # name -> [size, mtime_ns, sha256] of what was copied
    files: dict[str, dict] = {}
    now: dict = {}
    own = own_files(rec)
    compact = compact_name(rec, audio)
    if compact is not None:
        # The lossless file stays home; its smaller copy goes, and meta.json points at it.
        src = own.pop(rec.meta.audio, None)
    if compact is not None and src is None:
        compact = None  # no audio file to encode: the rest goes as it is
    if compact is not None:
        own.pop(compact, None)
        st = src.stat()
        old, target = known.get(compact), folder / compact
        if old and old[:2] == [st.st_size, st.st_mtime_ns] and target.is_file():
            sha = old[2]
        else:
            sha = _encode_opus(src, target)
            changed = True
        files[compact] = {"sha256": sha, "bytes": target.stat().st_size}
        now[compact] = [st.st_size, st.st_mtime_ns, sha]
        if META_FILE in own:
            meta_src = own[META_FILE]
            d = json.loads(meta_src if isinstance(meta_src, bytes) else meta_src.read_bytes())
            d["audio"] = compact
            own[META_FILE] = (json.dumps(d, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    # meta.json after the rest: an Echo reading the mirror lists a recording once it has meta.json.
    for name in sorted(own, key=lambda n: n == META_FILE):
        src, target = own[name], folder / name
        if isinstance(src, bytes):
            sha = _sha_bytes(src)
            if _sha_file(target) != sha:
                atomic_write_bytes(target, src)
                changed = True
            files[name] = {"sha256": sha, "bytes": len(src)}
            now[name] = [len(src), 0, sha]
            continue
        st = src.stat()
        old = known.get(name)
        if old and old[:2] == [st.st_size, st.st_mtime_ns] and target.is_file() \
                and target.stat().st_size == st.st_size:
            sha = old[2]
        else:
            sha = _copy_file(src, target)
            changed = True
        files[name] = {"sha256": sha, "bytes": st.st_size}
        now[name] = [st.st_size, st.st_mtime_ns, sha]
    for name, data in documents(rec).items():
        if name in files:
            continue  # the recording's own file of that name wins
        sha = _sha_bytes(data)
        if _sha_file(folder / name) != sha:
            atomic_write_bytes(folder / name, data)
            changed = True
        files[name] = {"sha256": sha, "bytes": len(data)}
        now[name] = [len(data), 0, sha]
    for name in known:
        if name not in now:
            (folder / name).unlink(missing_ok=True)  # the recording no longer has it (an edit reverted)
            changed = True
    meta = metadata(rec, tag, files, audio=compact, compact_from=rec.meta.audio if compact else None)
    try:
        prev = read_json(folder / METADATA)
        prev_synced = prev.pop("synced", None)
    except (OSError, ValueError, AttributeError):
        prev, prev_synced = None, None
    if prev != meta or prev_synced is None:
        meta["synced"] = datetime.now().astimezone().isoformat(timespec="seconds")
        atomic_write_bytes(folder / METADATA, (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        changed = True
    else:
        meta["synced"] = prev_synced
    fsync_dir(folder)
    entry.update(files=now, tag=tag, stamp=stamp, synced=meta["synced"], error=None, audio=audio)
    entry.pop("away", None)
    return changed


# ---- what the window shows -----------------------------------------------------------------------

@dataclass(frozen=True)
class State:
    kind: str  # OFF, WAITING, PENDING, SYNCED or FAILED
    text: str = ""  # one line for the Details panel
    folder: Path | None = None  # the recording's folder in the mirror, once copied


class Status:
    """Each recording's state in each mirror, from the ledger and the recording; re-reads the ledger
    only when it changed, so a list can ask for every row on each repaint."""

    def __init__(self, lib: Library):
        self.lib = lib
        self._sig = None
        self._ledger: dict = {"mirrors": {}}

    def _entries(self, m: Mirror) -> dict:
        try:
            st = ledger_path(self.lib).stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        if sig != self._sig:
            self._sig = sig
            self._ledger = load_ledger(self.lib)
        return (self._ledger["mirrors"].get(str(m.path)) or {}).get("recordings") or {}

    def of(self, rec: Recording, m: Mirror) -> State:
        tag = matching_tag(rec, m)
        if tag is None:
            return State(OFF)
        why = reason(tag)
        if not ready(rec):
            return State(WAITING, f"{m.label()}: goes once it is transcribed{why}.")
        entry = self._entries(m).get(rec.id)
        if entry is None:
            return State(PENDING, f"{m.label()}: being copied{why}…")
        folder = m.path / "recordings" / rec.id
        if entry.get("error"):
            return State(FAILED, f"{m.label()}: could not be copied: {entry['error']}. Echo tries again.", folder)
        if entry.get("stamp") != _stamp(rec) or entry.get("tag") != tag:
            return State(PENDING, f"{m.label()}: changed since it was copied; copying again…", folder)
        if entry.get("away"):
            return State(SYNCED, f"{m.label()}: copied {_when(entry.get('synced'))}{why}; the copy has since "
                                 "been moved out of the folder, and goes again if the recording changes.")
        return State(SYNCED, f"{m.label()}: copied {_when(entry.get('synced'))}{why}.", folder)

    def all_of(self, rec: Recording, mirrors: list[Mirror]) -> list[State]:
        """Its state in each mirror that takes it."""
        return [s for s in (self.of(rec, m) for m in mirrors) if s.kind != OFF]


def worst(states: list[State]) -> State:
    """The state a list row shows for several mirrors: a failure first, then work left."""
    return min(states, key=lambda s: _WORST.index(s.kind), default=State(OFF))


def _when(iso: str | None) -> str:
    try:
        t = datetime.fromisoformat(iso or "")
    except ValueError:
        return "at an unknown time"
    now = datetime.now(t.tzinfo)
    return f"at {t.strftime('%H:%M')}" if t.date() == now.date() else f"on {t.strftime('%Y-%m-%d %H:%M')}"
