"""Carrying recordings between computers by hand: a folder to take, and Echo taking it in (stdlib only).

For a meeting recorded on a computer that has no mirror set up: Echo writes the recording to a
folder the user chooses, `<id>/`, laid out exactly as a mirror holds it (the recording's own files,
`transcript.md` and the other documents, `metadata.json` with every file's SHA-256). The user carries
that folder however they like (a USB stick, a shared drive, a chat) and drops it, or a .zip of it,
on Echo on the other computer, which files it as its own: same id, same title and date, transcript,
edits, speakers, markers, tags and folder, as if it had been recorded there. Because the folder is a
mirror's entry, it can also be put straight into a mirror's `recordings/` folder.

Taking in is all or nothing: every file is copied to a hidden folder in `recordings/`, checked
against the SHA-256 that `metadata.json` lists (so a download cut short or a file left behind is
refused, not half imported), and the folder is renamed into place in one step. A recording already
here under the same id is left alone. The documents written for other readers are not taken in:
the recording makes them again when needed.

A recording folder copied straight out of an Echo data folder (no `metadata.json`) is taken in too;
then the audio is checked against the hash in its `meta.json`.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import shutil
import zipfile
from pathlib import Path

from .fsutil import fsync_dir, read_json
from .library import META, READY, Library, Meta, Recording

log = logging.getLogger(__name__)

TAG = "copied by hand"  # metadata.json's `mirrored_for` in a folder made by `copy_out`
_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z_.:-]{3,80}$")
_SKIP = {"metadata.json"}  # written for other readers; describes the copy, not the recording
UNPACK = ".carry"  # in the data folder: zips opened while they are taken in


# ---- out -----------------------------------------------------------------------------------------

def copy_out(rec: Recording, dest: Path) -> Path:
    """Write the recording to `dest/<id>/` as a mirror holds it, with its own audio (never re-encoded);
    returns that folder. Private files stay here, as they do for a mirror. Writing over an earlier
    copy brings it up to date."""
    from . import mirror

    if rec.meta.state != READY:
        raise ValueError("it is still being recorded")
    dest = Path(dest).expanduser()
    if not dest.is_dir():
        raise FileNotFoundError(f"the folder {dest} is not there")
    folder = dest / rec.id
    mirror._write(rec, folder, TAG, {}, mirror.ORIGINAL)
    return folder


# ---- in ------------------------------------------------------------------------------------------

def is_recording(folder: Path) -> bool:
    """A folder that holds one Echo recording: its meta.json names an id."""
    try:
        d = read_json(Path(folder) / META)
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and isinstance(d.get("id"), str) and bool(d.get("id"))


def looks_carried(paths) -> bool:
    """Whether what is dropped is recordings another Echo copied out (a recording folder, a folder of
    them, or a .zip): those keep their own folder, so the window does not ask where they go."""
    for p in (Path(x) for x in paths):
        if p.is_file() and p.suffix.lower() == ".zip":
            return True
        if p.is_dir() and (is_recording(p) or any(is_recording(d) for d in _children(p))
                           or any(is_recording(d) for c in _children(p) for d in _children(c))):
            return True
    return False


def _children(p: Path) -> list[Path]:
    try:
        return [d for d in p.iterdir() if d.is_dir() and not d.name.startswith(".")]
    except OSError:
        return []


def split(paths, lib: Library) -> tuple[list[Path], list[Path], list[Path]]:
    """Paths dropped or given as (recording folders, other files and folders to import as audio,
    zips unpacked to remove afterwards). Inside a folder, every recording folder is found (a mirror's
    `recordings/` works) and the audio files outside them are kept for the ordinary import."""
    from . import importer

    found: list[Path] = []
    rest: list[Path] = []
    unpacked: list[Path] = []
    for p in (Path(x) for x in paths):
        if p.is_file() and p.suffix.lower() == ".zip":
            try:
                p = _unpack(p, lib)
            except (OSError, zipfile.BadZipFile, ValueError) as e:
                log.warning("could not open %s: %s", p, e)
                rest.append(p)  # reported by the import as not readable
                continue
            unpacked.append(p)
        if not p.is_dir():
            rest.append(p)
            continue
        if is_recording(p):
            found.append(p)
            continue
        inside: list[Path] = []
        for root, dirs, _files in os.walk(p):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            r = Path(root)
            if r != p and is_recording(r):
                inside.append(r)
                dirs[:] = []
        if not inside:
            rest.append(p)
            continue
        found += inside
        rest += [f for f in importer.expand([p]) if not any(f.is_relative_to(d) for d in inside)]
    return found, rest, unpacked


def _unpack(zpath: Path, lib: Library) -> Path:
    """Open a .zip into a hidden folder of the data folder, refusing names that would land outside it."""
    target = lib.data_dir / UNPACK / secrets.token_hex(6)
    target.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                name = Path(info.filename)
                if name.is_absolute() or ".." in name.parts:
                    raise ValueError(f"unsafe name in the zip: {info.filename}")
            z.extractall(target)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return target


def clean_unpacked(lib: Library) -> None:
    shutil.rmtree(lib.data_dir / UNPACK, ignore_errors=True)


def _wanted(folder: Path, listed: dict) -> list[str]:
    """The files of a carried recording that are the recording's own."""
    from .mirror import TRANSIENT

    names = []
    for e in sorted(os.scandir(folder), key=lambda e: e.name):
        n = e.name
        if not e.is_file() or n.startswith(".") or n in _SKIP or n in TRANSIENT or n.endswith((".lock", ".tmp")):
            continue
        if listed and n.endswith(".md"):
            continue  # transcript.md and the other documents for readers that are not Echo
        names.append(n)
    return names


def take_in(lib: Library, folder: Path, collection: str = ""):
    """File a carried recording folder as this computer's own; an `importer.Result`. With
    `collection`, one that has no folder of its own goes there."""
    from . import importer

    folder = Path(folder)
    try:
        meta = Meta.from_dict(read_json(folder / META))
    except (OSError, ValueError, TypeError) as e:
        return importer.Result(folder, importer.REJECTED, f"not an Echo recording ({e})")
    rid = meta.id
    if not _ID.match(rid) or "/" in rid or "\\" in rid:
        return importer.Result(folder, importer.REJECTED, f"not an Echo recording (id {rid!r})")
    if meta.state != READY:
        return importer.Result(folder, importer.REJECTED,
                               "it was still being recorded or saved when it was copied; copy it again once it is done")
    here = lib.get(rid)
    if here is not None:
        return importer.Result(folder, importer.DUPLICATE, f"already in the library as \"{here.meta.title}\"", here)
    try:
        listed = (read_json(folder / "metadata.json") or {}).get("files") or {}
    except (OSError, ValueError, AttributeError):
        listed = {}
    names = _wanted(folder, listed)
    if meta.audio and meta.audio not in names:
        return importer.Result(folder, importer.REJECTED, f"its audio ({meta.audio}) is missing from the folder")
    staging = lib.recordings_dir / f".carry-{secrets.token_hex(6)}"
    staging.mkdir()
    try:
        for name in sorted(names, key=lambda n: n == META):  # meta.json last, as everywhere
            digest = importer._copy_verified(folder / name, staging / name)
            want = (listed.get(name) or {}).get("sha256") if listed else None
            if not listed and name == meta.audio and meta.sha256:
                want = meta.sha256  # a folder copied straight from a library: its audio's own hash
            if want and want != digest:
                raise ValueError(f"{name} is not the file that was copied out (incomplete or changed)")
        fsync_dir(staging)
        os.rename(staging, lib.recordings_dir / rid)
    except (OSError, ValueError) as e:
        shutil.rmtree(staging, ignore_errors=True)
        if (lib.recordings_dir / rid).is_dir() and lib.get(rid) is not None:
            return importer.Result(folder, importer.DUPLICATE, "already in the library", lib.get(rid))
        return importer.Result(folder, importer.REJECTED, f"could not take it in: {e}")
    fsync_dir(lib.recordings_dir)
    rec = lib.get(rid)
    if collection and rec is not None and not rec.meta.collection:
        rec.update(collection=collection)
    log.info("took in %s from %s", rid, folder)
    return importer.Result(folder, importer.IMPORTED, "brought in with its transcript and edits", rec)
