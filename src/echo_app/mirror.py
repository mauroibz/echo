"""The mirror: recordings carrying chosen tags, copied to a folder another system reads (stdlib only).

The user names a folder (a synced cloud folder, a share another machine reads) and the tags whose
recordings go there: `exportar` for meetings they choose one by one, `client:Acme` for every
meeting of a client, `client:` for every client. Each mirrored recording is a folder of its own:

    2026-12-03 Weekly with Acme/
        audio.flac        the recording (its cropped span when it has a crop)
        transcript.md     the transcript with speakers and passage times
        transcript.json   the passages with start and end times
        summary.md        each part an extension offers for bundles (Echo Studio: summary, actions)
        metadata.json     what the recording is, and every file above with its SHA-256 and size

metadata.json is written last, so a reader that finds it can trust the files it lists, and every
file is written under a temporary name and renamed into place, so a sync client never uploads half
a file. A recording that stops matching (its tag removed, the rule removed, the recording deleted)
leaves the mirror: Echo removes the files it wrote there and the folder when nothing else is in it.

What was written is kept in `<data>/mirror.json`, so unchanged recordings are not written again and
the window can say whether each one is in sync. It is a cache: without it, the next pass rewrites
only the files whose bytes differ and copies the audio again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import locks
from .fsutil import atomic_write_bytes, atomic_write_json, fsync_dir, read_json
from .library import READY, T_DONE, Library, Recording, fold_tag, tag_category

log = logging.getLogger(__name__)

LEDGER = "mirror.json"
LOCK = "mirror.lock"
META = "metadata.json"
SCHEMA = 1  # metadata.json's layout; keys are only ever added
_RESERVED = {"audio", "metadata", "transcript"}  # names Echo's own files use

# States of a recording in the mirror, as the window shows them.
OFF = ""  # no mirror folder, or the recording carries none of the mirror tags
WAITING = "waiting"  # it matches, but has no finished transcript yet
PENDING = "pending"  # it matches and changed since it was last written (or never was)
SYNCED = "synced"
FAILED = "failed"

_THREAD_LOCK = threading.Lock()  # one pass at a time in this process; the file lock covers others


# ---- which recordings ----------------------------------------------------------------------------

def parse_rules(text: str) -> list[str]:
    """Tags typed in Settings ("exportar, client:Acme, #project:") as rules, in order, each once."""
    out: list[str] = []
    for raw in re.split(r"[,\n]", text):
        t = " ".join(raw.replace("#", " ").split())
        if t and fold_tag(t) not in {fold_tag(r) for r in out}:
            out.append(t)
    return out


def matching_tag(rec: Recording, rules: list[str]) -> str | None:
    """The first of the recording's own tags a rule selects, or None. A rule `client:Acme` selects
    that tag; `client:` selects every tag of the category; any other rule selects the tag itself.
    Compared without case or accents, like search. Tags people carry do not count: a meeting goes
    out only when the recording itself says so."""
    for rule in rules:
        r = fold_tag(rule.strip())
        whole_category = r.endswith(":") and tag_category(r + "x") is not None
        for tag in rec.meta.tags:
            t = fold_tag(tag)
            if t == r:
                return tag
            if whole_category and tag_category(t) and t.startswith(r):
                return tag
    return None


def ready(rec: Recording) -> bool:
    """A recording is mirrored once it is finished and transcribed: a meeting without its transcript
    is half a meeting for whoever reads the folder. Only looks at which files exist, so the list can
    ask on every repaint."""
    return rec.meta.state == READY and rec.transcript_status() == T_DONE


# ---- what goes in a recording's folder -----------------------------------------------------------

def folder_name(rec: Recording) -> str:
    from .export import suggested_name

    return f"{rec.meta.created[:10]} {suggested_name(rec, '')}".strip()


def _part_name(key: str) -> str:
    name = re.sub(r"[^a-z0-9_-]+", "-", key.lower()).strip("-") or "part"
    return f"{name}-part" if name in _RESERVED else name


def documents(rec: Recording) -> dict[str, bytes]:
    """The text files of a recording's folder, by name, metadata.json aside: the transcript twice
    (Markdown to read, JSON with times), then each part an extension offers for bundles."""
    from . import bundle, export

    text = rec.text().strip()
    md = export.note_head(rec, text=text) + "\n\n" + export._markdown_body(rec, text, True).strip() + "\n"
    out = {"transcript.md": md.encode("utf-8")}
    if rec.transcript():
        out["transcript.json"] = export.to_json(rec, export.cues(rec)).encode("utf-8")
    for key, _label, heading, part in bundle._offered(rec):
        name = _part_name(key) + ".md"
        if name not in out:
            out[name] = f"# {rec.meta.title}\n\n## {heading}\n\n{part}\n".encode("utf-8")
    return out


def metadata(rec: Recording, tag: str, files: dict[str, dict]) -> dict:
    """What a reader needs to file the meeting without opening Echo. Extensions add their own keys
    through `mirror_metadata(rec) -> dict` (Echo Studio: the calendar event and the action items);
    a key Echo uses is never replaced."""
    from . import __version__, extensions, transcription
    from .cli_json import speakers_of
    from .export import _people

    d = {
        "schema": SCHEMA,
        "id": rec.id,
        "title": rec.meta.title,
        "created": rec.meta.created,
        "duration": rec.meta.duration,
        "language": transcription.language_of(rec),
        "tags": list(rec.meta.tags),
        "mirrored_for": tag,
        "collection": rec.meta.collection or None,
        "notes": rec.meta.notes,
        "people": _people(rec, rec.text()),
        "speakers": speakers_of(rec),
        "tracks": rec.meta.tracks,
        "source": rec.meta.source,
        "transcript_edited": rec.is_edited(),
        "files": files,
        "echo_version": __version__,
    }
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


def _audio_key(rec: Recording) -> str:
    start, end = rec.effective_span()
    return f"{rec.meta.sha256}:{start or 0:.3f}:{'' if end is None else f'{end:.3f}'}"


def _copy_audio(rec: Recording, folder: Path) -> tuple[str, str, int]:
    """The recording's audio as `audio.<ext>` in `folder`, via a hidden temporary file renamed into
    place. Returns (name, sha256, size)."""
    from . import export

    src = rec.audio_path
    if src is None or not src.exists():
        raise FileNotFoundError("the recording has no audio file")
    start, end = rec.effective_span()
    suffix = src.suffix.lower() if not start and end is None else ".flac"
    tmp = folder / f".audio.partial{suffix}"
    try:
        written = export.export_audio(rec, tmp)
        with open(written, "rb") as f:
            os.fsync(f.fileno())
        name = f"audio{written.suffix.lower()}"
        os.replace(written, folder / name)
    finally:
        tmp.unlink(missing_ok=True)
    fsync_dir(folder)
    path = folder / name
    return name, _sha_file(path) or "", path.stat().st_size


# ---- the ledger ----------------------------------------------------------------------------------

def ledger_path(lib: Library) -> Path:
    return lib.data_dir / LEDGER


def load_ledger(lib: Library, dest: Path | None = None) -> dict:
    """{"dest": str, "recordings": {id: entry}}; an entry for another folder than `dest` is none."""
    try:
        data = read_json(ledger_path(lib))
        if not isinstance(data, dict) or not isinstance(data.get("recordings"), dict):
            raise ValueError
    except (OSError, ValueError):
        data = {"dest": "", "recordings": {}}
    if dest is not None and data.get("dest") != str(dest):
        return {"dest": str(dest), "recordings": {}}
    return data


def _stamp(rec: Recording) -> float:
    """Changes whenever anything in the recording's folder does: Echo and its extensions write every
    file by renaming a temporary one into place, which touches the folder."""
    try:
        return rec.folder.stat().st_mtime
    except OSError:
        return 0.0


@dataclass
class Result:
    written: list[str] = field(default_factory=list)  # ids whose files changed
    unchanged: int = 0
    removed: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # id -> why
    error: str = ""  # the whole pass could not run (no folder)

    def summary(self) -> str:
        if self.error:
            return f"Mirror: {self.error}"
        bits = []
        if self.written:
            bits.append(f"{len(self.written)} written")
        if self.removed:
            bits.append(f"{len(self.removed)} removed")
        if self.failed:
            bits.append(f"{len(self.failed)} failed")
        if self.waiting:
            bits.append(f"{len(self.waiting)} waiting for a transcript")
        return "Mirror: " + (", ".join(bits) if bits else f"{self.unchanged} up to date")


# ---- a pass --------------------------------------------------------------------------------------

def sync(lib: Library, dest: str | Path, rules: list[str], ids=None, force: bool = False) -> Result:
    """Bring the mirror folder in line with the library. With `ids`, only those recordings (a
    recording that stopped matching leaves); without, every recording, and recordings that are gone.
    The folder must exist: Echo never creates it, so an unmounted drive is reported, not refilled."""
    res = Result()
    if not str(dest).strip():
        res.error = "no folder chosen"
        return res
    dest = Path(dest).expanduser()
    with _THREAD_LOCK:
        lock = locks.acquire(lib.data_dir / LOCK, wait=30.0)
        if lock is None:
            res.error = "another Echo is writing the mirror"
            return res
        try:
            return _sync(lib, dest, rules, ids, force, res)
        finally:
            lock.close()


def _sync(lib: Library, dest: Path, rules: list[str], ids, force: bool, res: Result) -> Result:
    ledger = load_ledger(lib, dest)
    entries: dict = ledger["recordings"]
    if not dest.is_dir():
        res.error = f"the folder {dest} is not there"
        for rid in (ids if ids is not None else list(entries)):
            if rid in entries:
                entries[rid]["error"] = res.error
        _save(lib, ledger)
        return res
    recs = {r.id: r for r in (lib.all() if ids is None else filter(None, (lib.get(i) for i in ids)))}
    gone = [rid for rid in entries if rid not in recs and (ids is None or rid in ids)]
    for rid in gone:
        _remove(dest, entries, rid, res)
    taken = {e.get("folder") for e in entries.values()}
    for rid, rec in recs.items():
        tag = matching_tag(rec, rules)
        if tag is None:
            if rid in entries:
                _remove(dest, entries, rid, res)
            continue
        if not ready(rec):
            res.waiting.append(rid)
            continue
        entry = entries.get(rid, {})
        if (not force and entry.get("stamp") == _stamp(rec) and entry.get("tag") == tag
                and not entry.get("error") and (dest / entry.get("folder", "") / META).is_file()):
            res.unchanged += 1
            continue
        try:
            changed = _write(rec, dest, tag, entry, taken - {entry.get("folder")})
        except Exception as e:  # noqa: BLE001 - one recording's failure must not stop the others
            log.warning("mirror: %s failed: %s", rid, e)
            entry["error"] = str(e) or type(e).__name__
            entry.setdefault("tag", tag)
            entries[rid] = entry
            res.failed[rid] = entry["error"]
            continue
        entries[rid] = entry
        taken.add(entry["folder"])
        if changed:
            res.written.append(rid)
        else:
            res.unchanged += 1
    _save(lib, ledger)
    return res


def _save(lib: Library, ledger: dict) -> None:
    try:
        atomic_write_json(ledger_path(lib), ledger)
    except OSError as e:
        log.warning("mirror: could not save %s: %s", LEDGER, e)


def _write(rec: Recording, dest: Path, tag: str, entry: dict, taken: set) -> bool:
    """Write one recording's folder; `entry` is updated in place. True when a file changed."""
    stamp = _stamp(rec)  # before reading, so a change made while writing shows as pending next time
    name = folder_name(rec)
    if name in taken or (name != entry.get("folder") and (dest / name).exists()):
        name = f"{name} ({rec.id})"
    old = entry.get("folder")
    folder = dest / name
    changed = False
    if old and old != name and (dest / old).is_dir() and not folder.exists():
        os.rename(dest / old, folder)  # the title changed: the folder follows it
        fsync_dir(dest)
        changed = True
    folder.mkdir(exist_ok=True)
    entry["folder"] = name
    old_files: dict = dict(entry.get("files") or {})
    files: dict[str, dict] = {}
    for fname, data in documents(rec).items():
        sha = _sha_bytes(data)
        if _sha_file(folder / fname) != sha:
            atomic_write_bytes(folder / fname, data)
            changed = True
        files[fname] = {"sha256": sha, "bytes": len(data)}
    audio = entry.get("audio") or {}
    apath = folder / audio.get("name", "-")
    if (audio.get("key") == _audio_key(rec) and apath.is_file()
            and apath.stat().st_size == audio.get("bytes")):
        files[audio["name"]] = {"sha256": audio["sha256"], "bytes": audio["bytes"]}
    elif rec.audio_path is not None and rec.audio_path.exists():
        aname, asha, asize = _copy_audio(rec, folder)
        if audio.get("name") and audio["name"] != aname:
            (folder / audio["name"]).unlink(missing_ok=True)
        entry["audio"] = {"name": aname, "key": _audio_key(rec), "sha256": asha, "bytes": asize}
        files[aname] = {"sha256": asha, "bytes": asize}
        changed = True
    for fname in old_files:
        if fname not in files and fname != META:
            (folder / fname).unlink(missing_ok=True)  # a part the recording no longer has
            changed = True
    meta = metadata(rec, tag, files)
    try:
        prev = read_json(folder / META)
        prev_synced = prev.pop("synced", None)
    except (OSError, ValueError, AttributeError):
        prev, prev_synced = None, None
    if prev != meta or prev_synced is None:
        meta["synced"] = datetime.now().astimezone().isoformat(timespec="seconds")
        atomic_write_bytes(folder / META, (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        changed = True
    else:
        meta["synced"] = prev_synced
    entry["files"] = {**{k: v["sha256"] for k, v in files.items()}, META: ""}
    entry["tag"] = tag
    entry["stamp"] = stamp
    entry["synced"] = meta["synced"]
    entry["error"] = None
    return changed


def _remove(dest: Path, entries: dict, rid: str, res: Result) -> None:
    """Take a recording out of the mirror: the files Echo wrote, then its folder if that is empty.
    Anything else someone put in the folder stays, and so does the folder."""
    entry = entries.pop(rid, None) or {}
    folder = dest / entry.get("folder", "")
    if entry.get("folder") and folder.is_dir():
        for fname in entry.get("files") or {}:
            try:
                (folder / fname).unlink(missing_ok=True)
            except OSError as e:
                log.warning("mirror: could not remove %s: %s", folder / fname, e)
        try:
            folder.rmdir()
        except OSError:
            pass  # not empty: someone else's files are there
    res.removed.append(rid)


# ---- what the window shows -----------------------------------------------------------------------

@dataclass(frozen=True)
class State:
    kind: str  # OFF, WAITING, PENDING, SYNCED or FAILED
    text: str = ""  # one line for the Details panel
    folder: Path | None = None  # the recording's folder in the mirror, once written


class Status:
    """Each recording's state in the mirror, from the ledger and the recording; re-reads the ledger
    only when it changed, so a list can ask for every row on each repaint."""

    def __init__(self, lib: Library):
        self.lib = lib
        self._sig = None
        self._ledger: dict = {"dest": "", "recordings": {}}

    def _entries(self, dest: Path) -> dict:
        try:
            st = ledger_path(self.lib).stat()
            sig = (st.st_mtime_ns, st.st_size, str(dest))
        except OSError:
            sig = (None, None, str(dest))
        if sig != self._sig:
            self._sig = sig
            self._ledger = load_ledger(self.lib, dest)
        return self._ledger["recordings"]

    def of(self, rec: Recording, dest: str, rules: list[str]) -> State:
        if not dest.strip() or not rules:
            return State(OFF)
        tag = matching_tag(rec, rules)
        if tag is None:
            return State(OFF)
        d = Path(dest).expanduser()
        entry = self._entries(d).get(rec.id)
        if not ready(rec):
            return State(WAITING, f"Goes to the mirror (#{tag}) once it is transcribed.")
        if entry is None:
            return State(PENDING, f"Going to the mirror (#{tag})…")
        folder = d / entry["folder"] if entry.get("folder") else None
        if entry.get("error"):
            return State(FAILED, f"Could not be written to the mirror: {entry['error']}. Echo tries again.",
                         folder)
        if entry.get("stamp") != _stamp(rec) or entry.get("tag") != tag:
            return State(PENDING, "Changed since it was mirrored; writing it again…", folder)
        return State(SYNCED, f"In the mirror since {_when(entry.get('synced'))} (#{tag}).", folder)


def _when(iso: str | None) -> str:
    try:
        t = datetime.fromisoformat(iso or "")
    except ValueError:
        return "?"
    now = datetime.now(t.tzinfo)
    return t.strftime("%H:%M") if t.date() == now.date() else t.strftime("%Y-%m-%d %H:%M")
