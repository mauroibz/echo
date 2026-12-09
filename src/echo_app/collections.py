"""Collections: recordings filed in folders apart from the day-to-day list (stdlib only).

A batch dropped in together (a round of interviews, a course, a client's archive) is filed under a
name and shown only when that collection is opened, so the list stays the day's work however much
is imported. A recording is in one collection or in none, and the name is a field of its
meta.json: there is no file for a collection, so one exists while a recording names it and
nothing can point at a collection that is not there. Names compare without case or accents, as
tags do; the spelling shown is the one most of its recordings carry.

The window calls them folders, and they nest: a name is a path, "Agency/Acme/Sales", so a client's
meetings sit under the company that works for it. A folder holds the recordings filed in it and in
the folders under it; a parent exists while something is filed below it. The one exception to
"exists while a recording names it" is a folder the user made before filing anything: its name is
kept in `collections.json` with the icons until it is removed, so the structure can come first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .fsutil import atomic_write_json, read_json
from .library import T_DONE, Library, Recording, fold_tag

SEP = "/"  # between a folder and the one inside it
NAME_MAX = 60  # each level of a path
PATH_MAX = 200
DEPTH_MAX = 6
LOOKS = "collections.json"  # in the data folder: {"icons": {folded name: icon}, "made": [name]}
# An icon is a symbol and optionally a color, "hospital" or "hospital:coral". The symbols are among
# the window's bundled ones and the colors are theme roles that read on the sidebar; both are
# offered in this order, eight to a row. Not emoji: the Qt that Echo ships with draws color emoji
# fonts as nothing (measured on Fedora 44 with Noto Color Emoji, Qt 6.12), and a symbol in the
# theme's colors needs no font at all.
ICONS = ("star", "heart", "flag", "bookmark", "target", "flame", "lightbulb", "rocket",
         "briefcase", "building-2", "landmark", "factory", "house", "school", "graduation-cap", "book-open",
         "hospital", "stethoscope", "ambulance", "brain", "flask-conical", "scale", "shield", "lock",
         "users", "handshake", "phone", "video", "mic", "headphones", "presentation", "message-square-text",
         "chart-column", "banknote", "wrench", "truck", "plane", "globe", "calendar", "coffee")
COLORS = ("", "foam", "coral", "amber", "lilac", "lime")  # "": the color of the text around it
_ICON = re.compile(r"^[a-z0-9-]{1,40}(:[a-z_]{1,20})?$")


def clean(name: str) -> str:
    """A name as stored: a path of up to DEPTH_MAX levels, each one line of up to NAME_MAX
    characters, joined by "/" without spaces around it; "" if nothing is left."""
    parts = [" ".join(p.split())[:NAME_MAX].strip() for p in str(name or "").split(SEP)]
    return SEP.join(p for p in parts if p)[:PATH_MAX].strip(SEP + " ")


def parts(name: str) -> list[str]:
    return [p for p in clean(name).split(SEP) if p]


def parent(name: str) -> str:
    """The folder a folder is in; "" for one at the top."""
    return SEP.join(parts(name)[:-1])


def leaf(name: str) -> str:
    """A folder's own name, without the folders it is in."""
    return (parts(name) or [""])[-1]


def join(folder: str, name: str) -> str:
    return clean(f"{folder}{SEP}{name}" if clean(folder) else name)


def same(a: str, b: str) -> bool:
    return fold_tag(clean(a)) == fold_tag(clean(b))


def within(name: str, folder: str) -> bool:
    """Whether `name` is the folder `folder` or one inside it."""
    n, f = fold_tag(clean(name)), fold_tag(clean(folder))
    return bool(n and f) and (n == f or n.startswith(f + SEP))


def clean_icon(icon: str) -> str:
    """An icon as stored, "symbol" or "symbol:color"; "" for none or for anything else."""
    icon = str(icon or "").strip().lower()
    return icon if _ICON.match(icon) else ""


def icon_parts(icon: str) -> tuple[str, str]:
    """("hospital", "coral") from "hospital:coral"; the color is "" when none or not one of COLORS."""
    name, _sep, color = clean_icon(icon).partition(":")
    return name, color if color in COLORS else ""


def _looks(lib: Library) -> dict:
    try:
        d = read_json(lib.data_dir / LOOKS)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save_looks(lib: Library, found: dict[str, str], made: list[str]) -> None:
    atomic_write_json(lib.data_dir / LOOKS, {"icons": found, **({"made": made} if made else {})}, mkdir=True)


def icons(lib: Library) -> dict[str, str]:
    """Each collection's icon, by folded name. The file holds only looks: which recordings a
    collection has is in the recordings, so losing this file loses icons and nothing else."""
    found = _looks(lib).get("icons")
    return {str(k): clean_icon(v) for k, v in found.items() if clean_icon(v)} if isinstance(found, dict) else {}


def made(lib: Library) -> list[str]:
    """Folders the user made that may have nothing filed in them yet."""
    found = _looks(lib).get("made")
    out: list[str] = []
    for name in found if isinstance(found, list) else []:
        name = clean(str(name))
        if name and not any(same(name, n) for n in out):
            out.append(name)
    return out


def set_icon(lib: Library, name: str, icon: str) -> None:
    """Give a collection an icon ("" removes it)."""
    found = icons(lib)
    key, icon = fold_tag(clean(name)), clean_icon(icon)
    if icon:
        found[key] = icon
    else:
        found.pop(key, None)
    _save_looks(lib, found, made(lib))


def make(lib: Library, name: str) -> str:
    """Make a folder with nothing in it yet (a place to drag recordings to); returns it as spelled."""
    name = spelling(lib, name)
    if name and get(lib, name) is None:
        _save_looks(lib, icons(lib), made(lib) + [name])
    return name


@dataclass
class Collection:
    name: str  # the whole path, "Agency/Acme"
    recordings: list[Recording]  # filed in it or in a folder inside it, newest first
    icon: str = ""
    own: int = 0  # how many are filed in it directly

    @property
    def transcribed(self) -> int:
        return sum(1 for r in self.recordings if r.transcript_status() == T_DONE)

    @property
    def depth(self) -> int:
        return len(parts(self.name)) - 1

    @property
    def leaf(self) -> str:
        return leaf(self.name)


def _key(name: str) -> tuple[str, ...]:
    """Sorts a folder right after the one it is in, before that folder's next sibling."""
    return tuple(fold_tag(p) for p in parts(name))


def group(recs, looks: dict[str, str] | None = None, empty=()) -> list[Collection]:
    """The folders among `recs`, as a tree in reading order: each folder, then the folders inside it.
    Folders that only hold other folders are there too, and `empty` adds folders with nothing filed
    yet. `looks` gives their icons (see `icons`)."""
    spellings: dict[str, list[str]] = {}  # folded path -> how each recording spells it
    filed: dict[str, list[Recording]] = {}
    for rec in recs:
        name = clean(rec.meta.collection)
        if not name:
            continue
        filed.setdefault(fold_tag(name), []).append(rec)
        ps = parts(name)
        for k in range(1, len(ps) + 1):
            spellings.setdefault(fold_tag(SEP.join(ps[:k])), []).append(SEP.join(ps[:k]))
    for name in empty:
        ps = parts(name)
        for k in range(1, len(ps) + 1):
            key = fold_tag(SEP.join(ps[:k]))
            if key not in spellings:
                spellings[key] = [SEP.join(ps[:k])]
    out = []
    for key, spelled in spellings.items():
        name = max(sorted(set(spelled)), key=spelled.count)
        # A parent spelled differently by different children is shown as most of them spell it.
        members = [r for k, rs in filed.items() if k == key or k.startswith(key + SEP) for r in rs]
        out.append(Collection(name, sorted(members, key=lambda r: r.meta.created, reverse=True),
                              (looks or {}).get(key, ""), len(filed.get(key, ()))))
    return sorted(out, key=lambda c: _key(c.name))


def all_of(lib: Library) -> list[Collection]:
    return group(lib.all(), icons(lib), made(lib))


def get(lib: Library, name: str) -> Collection | None:
    return next((c for c in all_of(lib) if same(c.name, name)), None)


def spelling(lib: Library, name: str) -> str:
    """`name` as the folders it means are already spelled, level by level, else cleaned."""
    ps = parts(name)
    known = {fold_tag(c.name): c.name for c in all_of(lib)}
    for k in range(len(ps), 0, -1):
        found = known.get(fold_tag(SEP.join(ps[:k])))
        if found:
            return join(found, SEP.join(ps[k:]))
    return clean(name)


def apart(rec: Recording) -> bool:
    """Whether a recording is a batch filed away from the day's work: in a collection, and brought
    in from files. One the user recorded is their day's work wherever they chose to file it, so
    what looks at the day to day (an extension's briefing, its calendar) still counts it."""
    return bool(clean(rec.meta.collection)) and rec.meta.origin != "recorded"


def for_new(lib: Library) -> str:
    """The collection a new recording goes to: the one chosen under Record, as it is spelled
    among the recordings; "" for the day-to-day list."""
    from . import settings

    name = clean(settings.load()[0].record_collection)
    return spelling(lib, name) if name else ""


def set_for_new(name: str) -> str:
    """Remember where new recordings go ("": the day-to-day list). Returns the name kept."""
    from . import settings

    cfg, _ = settings.load()
    cfg.record_collection = clean(name)
    settings.save(cfg)
    return cfg.record_collection


def file(recs, name: str) -> int:
    """Put the recordings in the collection `name` ("" takes them out). Returns how many changed."""
    name = clean(name)
    n = 0
    for rec in recs:
        if rec.meta.collection != name:
            rec.update(collection=name)
            n += 1
    return n


def _moved(name: str, old: str, new: str) -> str:
    """`name` after the folder `old` (with everything in it) became `new`."""
    rest = parts(name)[len(parts(old)):]
    return join(new, SEP.join(rest))


def _move_looks(lib: Library, old: str, new: str, drop: bool = False) -> None:
    """Icons and made folders follow a folder that moves; `drop` forgets the folder's own icon."""
    found, mine = {}, made(lib)
    for key, icon in icons(lib).items():
        if within(key, old):
            if drop and same(key, old):
                continue
            target = _moved(key, old, new)
            if target:
                found.setdefault(fold_tag(target), icon)
        else:
            found.setdefault(key, icon)
    kept = []
    for name in mine:
        target = _moved(name, old, new) if within(name, old) else name
        if target and not (drop and same(name, old)) and not any(same(target, k) for k in kept):
            kept.append(target)
    _save_looks(lib, found, kept)


def rename(lib: Library, old: str, new: str) -> int:
    """Rename a folder, with the folders inside it; renaming onto another one's name joins them, and
    a path moves it ("Acme" to "Agency/Acme"). Returns how many recordings changed folder."""
    c = get(lib, old)
    new = clean(new)
    if c is None or not new or (within(new, c.name) and not same(new, c.name)):
        return 0  # a folder cannot go inside itself
    target = new if same(old, new) else spelling(lib, new)
    n = 0
    for rec in c.recordings:
        n += file([rec], _moved(rec.meta.collection, c.name, target))
    if not same(old, new) and icons(lib).get(fold_tag(target)):
        icons_ = icons(lib)  # the folder it joins keeps its own icon
        icons_.pop(fold_tag(c.name), None)
        _save_looks(lib, icons_, made(lib))
    _move_looks(lib, c.name, target)
    return n


def move(lib: Library, name: str, into: str) -> int:
    """Move a folder, with what is in it, inside `into` ("" for the top)."""
    return rename(lib, name, join(into, leaf(name)))


def dissolve(lib: Library, name: str) -> int:
    """Remove a folder: what was in it, recordings and folders, goes up one level (to Recordings
    from the top); nothing is deleted. Returns how many recordings changed folder."""
    c = get(lib, name)
    if c is None:
        return 0
    up = parent(c.name)
    n = 0
    for rec in c.recordings:
        n += file([rec], _moved(rec.meta.collection, c.name, up))
    _move_looks(lib, c.name, up, drop=True)
    return n
