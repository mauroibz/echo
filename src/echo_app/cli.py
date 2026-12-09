"""`echo-app` command line. With no arguments it opens the window."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__


def _cmd_rescan(args) -> int:
    from .index import Index
    from .library import Library
    from .settings import load

    from . import sets

    cfg, _ = load()
    lib = Library(cfg.data_path)
    gone = sets.cleanup(lib)
    idx = Index(lib)
    n = idx.rebuild()
    print(f"Indexed {n} recording(s) in {cfg.data_path}")
    if gone:
        print(f"Removed {gone} empty linked set file(s)")
    return 0


def _fmt_dur(sec) -> str:
    if sec is None:
        return "--:--"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _cmd_people(args) -> int:
    """Everyone Echo knows: recordings they speak in, aliases, tags and notes."""
    from . import dictionary, people
    from .index import Index
    from .library import Library
    from .settings import load

    cfg, _ = load()
    lib = Library(cfg.data_path)
    idx = Index(lib)
    try:
        idx.sync()
        d = dictionary.current()
        out = []
        for p in people.everyone(lib, idx):
            entry = d.find(p.name)
            prof = p.profile or people.Profile(p.name)
            out.append({"name": p.name, "email": prof.email or None,
                        "aliases": list(entry.aliases) if entry else [], "tags": prof.tags,
                        "notes": prof.notes, "voice": p.has_voice,
                        "recordings": [{"id": r["id"], "title": r["title"], "seconds": r["seconds"]}
                                       for r in people.recordings_of(idx, p.name)]})
    finally:
        idx.close()
    if args.json:
        import json

        print(json.dumps({"people": out}, ensure_ascii=False, indent=2))
        return 0
    for p in out:
        spoken = sum(r["seconds"] for r in p["recordings"])
        extra = "  " + " ".join(f"#{t}" for t in p["tags"]) if p["tags"] else ""
        print(f"{p['name']}  ({len(p['recordings'])} recordings, {_fmt_dur(spoken).strip()} spoken){extra}")
        if p["notes"]:
            print("    " + " ".join(p["notes"].split()))
    return 0


def _cmd_list(args) -> int:
    from .index import Index
    from .library import Library
    from .settings import load

    cfg, _ = load()
    lib = Library(cfg.data_path)
    idx = Index(lib)
    idx.sync()
    rows = idx.list(args.query or "", tags=args.tag or ())
    if args.collection is not None:
        from . import collections

        # A folder lists what is in the folders inside it too; "" lists the recordings in none.
        rows = [r for r in rows if (rec := lib.get(r["id"])) is not None
                and (collections.within(rec.meta.collection, args.collection) if collections.clean(args.collection)
                     else not collections.clean(rec.meta.collection))]
    if args.json:
        import json

        from . import cli_json

        recs = [rec for rec in (lib.get(r["id"]) for r in rows) if rec is not None]
        ids = {rec.id for rec in recs}
        sets = [{"id": st["id"], "title": st["title"], "members": list(st["members"])}
                for st in idx.sets() if ids & set(st["members"])]
        print(json.dumps({"recordings": [cli_json.record(rec) for rec in recs], "sets": sets},
                         ensure_ascii=False, indent=2))
        return 0
    by_id = {r["id"]: r for r in rows}
    linked = {m: st for st in idx.sets() for m in st["members"]}

    def line(r, indent=""):
        rec = lib.get(r["id"])
        n = len(rec.meta.markers) if rec else 0
        marks = f"  [{n} marker{'s' if n != 1 else ''}]" if n else ""
        tags = "  " + " ".join(f"#{t}" for t in rec.meta.tags) if rec and rec.meta.tags else ""
        where = f"  [{rec.meta.collection}]" if rec and rec.meta.collection and args.collection is None else ""
        print(f"{indent}{r['id']}  {_fmt_dur(r['duration']):>8}  {r['transcript_status']:<8}  {r['title']}"
              f"{marks}{tags}{where}")

    shown = set()
    for r in rows:
        st = linked.get(r["id"])
        if st is None:
            line(r)
        elif st["id"] not in shown:
            # A set prints once, where its first matching part would be, with its matching parts.
            shown.add(st["id"])
            total = sum(by_id[m]["duration"] or 0 for m in st["members"] if m in by_id)
            print(f"{st['id']}  {_fmt_dur(total):>8}  {len(st['members'])} parts  {st['title']}")
            for m in st["members"]:
                if m in by_id:
                    line(by_id[m], "  ")
    if not rows:
        print("No recordings." if not (args.query or args.tag or args.collection) else "No matches.")
    return 0


def _cmd_tag(args) -> int:
    from .library import Library, fold_tag
    from .settings import load

    cfg, _ = load()
    rec = Library(cfg.data_path).get(args.id)
    if rec is None:
        print(f"No recording {args.id}", file=sys.stderr)
        return 1
    tags = list(rec.meta.tags)
    for change in args.changes:
        if change.startswith("-") and len(change) > 1:
            tags = [t for t in tags if fold_tag(t) != fold_tag(change[1:])]
        elif change.strip("+"):
            tags.append(change.lstrip("+"))
    tags = rec.set_tags(tags)
    print(" ".join(f"#{t}" for t in tags) or "No tags.")
    return 0


def _cmd_copy_out(args) -> int:
    """Each recording to `--to`/<id>/, the way a mirror holds it, to carry to another computer's Echo."""
    from . import carry
    from .library import Library
    from .settings import load

    cfg, _ = load()
    lib = Library(cfg.data_path)
    failed = 0
    for rid in args.ids:
        rec = lib.get(rid)
        if rec is None:
            print(f"No recording {rid}", file=sys.stderr)
            failed += 1
            continue
        try:
            print(carry.copy_out(rec, Path(args.to)))
        except (OSError, ValueError) as e:
            print(f"{rid}: {e}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


def _cmd_mirror(args) -> int:
    from . import mirror
    from .library import Library
    from .settings import load

    cfg, _ = load()
    mirrors = mirror.configured(cfg)
    lib = Library(cfg.data_path)
    if lib.read_only:
        print("This recordings folder is a mirror: the computers that write it copy into it.", file=sys.stderr)
        return 2
    if args.add or args.remove:
        return _mirror_setup(args, cfg, lib)
    if not mirrors:
        print("No mirror is set up: add one in Settings, Mirrors, or with echo-app mirror --add.", file=sys.stderr)
        return 2
    results = [] if args.status else mirror.sync(lib, mirrors, force=args.force)
    if args.json:
        status = mirror.Status(lib)
        out = []
        for k, m in enumerate(mirrors):
            rows = []
            for rec in lib.all():
                st = status.of(rec, m)
                if st.kind != mirror.OFF:
                    rows.append({"id": rec.id, "title": rec.meta.title, "state": st.kind, "detail": st.text,
                                 "folder": str(st.folder) if st.folder else None})
            item = {"name": m.label(), "folder": str(m.path), "everything": m.everything, "check": m.check or None,
                    "collections": list(m.collections), "tags": list(m.tags), "audio": m.audio, "recordings": rows}
            if results:
                r = results[k]
                item["pass"] = {"copied": r.written, "unchanged": r.unchanged, "waiting": r.waiting,
                                "failed": r.failed, "error": r.error or None}
            out.append(item)
        print(json.dumps({"mirrors": out}, ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(r.summary())
            for rid, why in r.failed.items():
                print(f"  {rid}: {why}", file=sys.stderr)
    return 1 if any(r.error or r.failed for r in results) else 0


def _mirror_setup(args, cfg, lib) -> int:
    """Add (or retag) and remove mirrors in settings.toml, as Settings, Mirrors does; no pass."""
    from pathlib import Path

    from . import mirror
    from .settings import save

    def same(a: str, b: Path) -> bool:
        return Path(a).expanduser().absolute() == b

    if args.add:
        folder = Path(args.add).expanduser().absolute()
        tags = mirror.parse_rules(args.tags or "")
        everything = args.all or tags == [mirror.ALL]
        cols = [c.strip() for c in (args.collections or "").split(",") if c.strip()]
        check = mirror.check_tag(args.check) if args.check else ""
        if not (everything or check or cols or tags):
            print("say what goes there: --all, or any of --check TAG (a checkbox in the window), "
                  "--collections \"A, B\" and --tags \"client:, exportar\"", file=sys.stderr)
            return 2
        why = mirror.check_folder(lib, folder)
        if why:
            print(f"{folder}: {why}", file=sys.stderr)
            return 2
        entry = mirror.normalized({"name": args.name or "", "folder": str(folder), "everything": everything,
                                   "check": check, "collections": cols, "tags": tags, "audio": args.audio})
        cfg.mirrors = [m for m in cfg.mirrors if not same(str(m.get("folder") or ""), folder)] + [entry]
        m = mirror.configured(type(cfg)(mirrors=[entry]))[0]
        audio = f"; audio as Opus {mirror.OPUS_BITRATE}b/s" if m.audio == mirror.OPUS else ""
        print(f"Mirror {m.label()} ({folder}): {_mirror_takes(m)}{audio}")
    else:
        folder = Path(args.remove).expanduser().absolute()
        kept = [m for m in cfg.mirrors if not same(str(m.get("folder") or ""), folder)]
        if len(kept) == len(cfg.mirrors):
            print(f"No mirror is set up at {folder}.", file=sys.stderr)
            return 2
        cfg.mirrors = kept
        print(f"Mirror {folder} removed; what it holds stays.")
    save(cfg)
    return 0


def _mirror_takes(m) -> str:
    if m.everything:
        return "every recording"
    bits = ([f"ticked (#{m.check})"] if m.check else []) + [f"collection {c}" for c in m.collections] + \
        [f"#{t}" for t in m.tags]
    return "the chosen recordings: " + ", ".join(bits)


def _cmd_export(args) -> int:
    from . import export
    from .library import READY, Library
    from .settings import load

    cfg, _ = load()
    if args.all:
        lib = Library(cfg.data_path)
        recs = [r for r in lib.all() if r.meta.state == READY]
        counts = export.export_folder(recs, Path(args.all).expanduser(), timestamps=args.timestamps,
                                      audio=args.audio)
        print(f"{counts['written']} written, {counts['unchanged']} up to date in {args.all}")
        return 0
    if not args.id:
        print("Give a recording id, or --all FOLDER.", file=sys.stderr)
        return 2
    from . import sets

    lib = Library(cfg.data_path)
    fmt = "." + args.format if args.format else (Path(args.out).suffix.lower() if args.out else ".txt")
    if fmt not in export.TEXT_FORMATS:
        print(f"Unknown format {fmt}; use one of: {', '.join(f[1:] for f in export.TEXT_FORMATS)}", file=sys.stderr)
        return 2
    if sets.is_set_id(args.id):
        st = sets.get(lib, args.id)
        if st is None:
            print(f"No linked set {args.id}", file=sys.stderr)
            return 1
        parts = sets.present(lib, st)
        if not any(r.text().strip() for r in parts):
            print("No part of that set has a transcript yet.", file=sys.stderr)
            return 1
        text = export.render_set(st.title, parts, fmt, st.id)
    else:
        rec = lib.get(args.id)
        if rec is None:
            print(f"No recording {args.id}", file=sys.stderr)
            return 1
        if not rec.text().strip():
            print("That recording has no transcript yet.", file=sys.stderr)
            return 1
        text = export.render_transcript(rec, fmt)
    if not args.out:
        sys.stdout.write(text)
        return 0
    out = Path(args.out)
    if out.suffix.lower() != fmt:
        out = out.with_suffix(fmt)
    out.write_text(text, encoding="utf-8")
    print(f"Saved {out}")
    return 0


def _cmd_collections(args) -> int:
    """The collections with how many recordings each holds; --add and --remove file recordings."""
    from . import bundle, collections
    from .library import Library
    from .settings import load

    lib = Library(load()[0].data_path)
    if args.add is not None or args.remove:
        name = collections.spelling(lib, args.add or "")
        if not args.ids or (args.add is not None and args.remove) or (args.add is not None and not name):
            print("Give recordings, and either --add NAME or --remove.", file=sys.stderr)
            return 2
        try:
            recs = bundle.expand(lib, args.ids)
        except KeyError as e:
            print(f"No recording or linked set {e.args[0]}", file=sys.stderr)
            return 1
        n = collections.file(recs, name)
        print(f"{n} recording(s) moved to {name}" if name else f"{n} recording(s) taken out of their collection")
        return 0
    if args.ids:
        print("Give --add NAME or --remove with recordings.", file=sys.stderr)
        return 2
    found = collections.all_of(lib)
    if args.json:
        import json

        print(json.dumps({"collections": [{"name": c.name, "icon": c.icon or None,
                                           "recordings": [r.id for r in c.recordings],
                                           "transcribed": c.transcribed} for c in found]},
                         ensure_ascii=False, indent=2))
        return 0
    for c in found:
        n = len(c.recordings)
        done = "" if c.transcribed == n else f", {c.transcribed} transcribed"
        print(f"{c.name}  ({n} recording{'s' if n != 1 else ''}{done})")
    if not found:
        print("No collections.")
    return 0


def _cmd_bundle(args) -> int:
    """Chosen parts of recordings as Markdown, to hand to an assistant: printed, or a zip of notes."""
    from . import bundle
    from .library import Library
    from .settings import load

    lib = Library(load()[0].data_path)
    ids = list(args.ids)
    if args.collection:
        from . import collections

        c = collections.get(lib, args.collection)
        if c is None:
            print(f"No collection {args.collection}", file=sys.stderr)
            return 1
        ids += [r.id for r in sorted(c.recordings, key=lambda r: r.meta.created)]
    if not ids:
        print("Give recordings, or --collection NAME.", file=sys.stderr)
        return 2
    try:
        recs = bundle.expand(lib, ids)
    except KeyError as e:
        print(f"No recording or linked set {e.args[0]}", file=sys.stderr)
        return 1
    known = dict(bundle.available(recs))
    keys = None
    if args.parts:
        keys = [k.strip() for k in args.parts.split(",") if k.strip()]
        unknown = [k for k in keys if k not in known]
        if unknown:
            print(f"No part {', '.join(unknown)} in these recordings; they have: {', '.join(known) or 'nothing yet'}",
                  file=sys.stderr)
            return 2
    if args.out and args.out.lower().endswith(".zip"):
        n = bundle.write_zip(recs, Path(args.out).expanduser(), keys, args.timestamps)
        if n:
            print(f"Saved {args.out}: {n} note(s)")
    else:
        text = bundle.text(recs, keys, args.timestamps)
        n = len(text)
        if n and args.out:
            Path(args.out).expanduser().write_text(text, encoding="utf-8")
            print(f"Saved {args.out}")
        elif n:
            sys.stdout.write(text)
    if not n:
        print("Nothing to bundle: no transcript or other part yet.", file=sys.stderr)
        return 1
    return 0


def _cmd_link(args) -> int:
    from . import sets
    from .library import Library
    from .settings import load

    cfg, _ = load()
    try:
        st = sets.link(Library(cfg.data_path), args.ids, title=args.title)
    except KeyError as e:
        print(f"No recording or set {e.args[0]}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    print(f"{st.id}  {len(st.members)} parts  {st.title}")
    return 0


def _cmd_unlink(args) -> int:
    from . import sets
    from .library import Library
    from .settings import load

    cfg, _ = load()
    lib = Library(cfg.data_path)
    if sets.is_set_id(args.id):
        if sets.get(lib, args.id) is None:
            print(f"No linked set {args.id}", file=sys.stderr)
            return 1
        sets.dissolve(lib, args.id)
        print("Unlinked.")
    elif sets.set_of(lib, args.id) is None:
        print(f"{args.id} is not in a linked set", file=sys.stderr)
        return 1
    else:
        sets.unlink(lib, args.id)
        print("Removed from its set.")
    return 0


def _cmd_doctor(args) -> int:
    from . import doctor

    return doctor.main(args)


def _cmd_gui(args) -> int:
    from .ui.app import run

    return run(sys.argv[:1] + list(getattr(args, "files", []) or [])
               + (["--background"] if getattr(args, "background", False) else []))


COMMANDS: dict[str, tuple[str, object]] = {}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="echo-app", description="Record and transcribe audio locally.")
    p.add_argument("--version", action="version", version=f"Echo {__version__}")
    p.add_argument("-v", "--verbose", action="store_true", help="log to stderr")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")

    s = sub.add_parser("gui", help="open the window (default); files given are imported")
    s.add_argument("files", nargs="*")
    s.add_argument("--background", action="store_true", help="start in the tray, without the window (at login)")
    s.set_defaults(func=_cmd_gui)

    s = sub.add_parser("people", help="everyone Echo knows: their recordings, aliases, tags and notes")
    s.add_argument("--json", action="store_true", help="print one JSON document")
    s.set_defaults(func=_cmd_people)
    s = sub.add_parser("list", help="list recordings")
    s.add_argument("query", nargs="?", help="search titles, notes and transcripts; #word is a tag, @name a speaker "
                                                   "(@name words: only what they said)")
    s.add_argument("--tag", action="append", metavar="TAG", help="only recordings with this tag (repeatable)")
    s.add_argument("--collection", metavar="NAME", help="only that collection's recordings ('' for those in none)")
    s.add_argument("--json", action="store_true", help="print recordings and linked sets as JSON")
    s.set_defaults(func=_cmd_list)

    s = sub.add_parser("collections", help="list the collections, or with --add / --remove file recordings in one")
    s.add_argument("ids", nargs="*", metavar="ID", help="recordings or linked sets to file (with --add or --remove)")
    s.add_argument("--add", metavar="NAME", help="put the recordings in this collection (made if new)")
    s.add_argument("--remove", action="store_true", help="take the recordings out of their collection")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=_cmd_collections)

    s = sub.add_parser("rescan", help="rebuild the library index from the recording folders")
    s.set_defaults(func=_cmd_rescan)

    s = sub.add_parser("tag", help="show, add (+tag) or remove (-tag) a recording's tags")
    s.add_argument("id")
    s.add_argument("changes", nargs=argparse.REMAINDER, metavar="+TAG|-TAG")
    s.set_defaults(func=_cmd_tag)

    s = sub.add_parser("copy-out", help="copy recordings to a folder, whole (audio, transcript, edits, "
                                        "metadata), to bring into Echo on another computer: drop the folder "
                                        "or a .zip of it on the window, or run echo-app import on it")
    s.add_argument("ids", nargs="+", metavar="ID")
    s.add_argument("--to", required=True, metavar="FOLDER", help="where each recording's folder is written")
    s.set_defaults(func=_cmd_copy_out)

    s = sub.add_parser("export", help="write a transcript or linked set as text, Markdown, subtitles or JSON, "
                                      "or every recording as Markdown notes into a folder")
    s.add_argument("id", nargs="?")
    s.add_argument("--all", metavar="FOLDER", help="one Markdown note per recording into FOLDER (a vault)")
    s.add_argument("--audio", choices=["link", "copy", "none"], default="link",
                   help="with --all: link to Echo's audio file, copy it next to the notes, or neither")
    s.add_argument("--timestamps", action="store_true", help="with --all: start paragraphs with their time")
    s.add_argument("--format", choices=["txt", "md", "srt", "vtt", "json"],
                   help="default: from the --out suffix, else txt")
    s.add_argument("--out", metavar="PATH", help="file to write; default: standard output")
    s.set_defaults(func=_cmd_export)

    s = sub.add_parser("mirror", help="copy recordings to the mirror folders (Settings, Mirrors) whose tags they "
                                      "carry, in Echo's own layout with transcript, minutes and metadata",
                       formatter_class=argparse.RawDescriptionHelpFormatter,
                       epilog="""The window keeps the mirror up to date while it runs; this does one pass, for a
timer or when the window is closed. Nothing is removed from a mirror. Exit status: 0 done, 1 a recording
or a folder failed, 2 no mirror set up (or a mirror that cannot be added). A running window takes an added
or removed mirror at its next pass over the library (within ten minutes).

  echo-app mirror                  one pass
  echo-app mirror --status --json  each mirror and the state of every recording it takes, writing nothing
  echo-app mirror --add ~/Mirrors/homelab --all                      a backup: every recording
  echo-app mirror --add ~/Mirrors/work --name Trabajo --check trabajo --tags "client:"
                                   the ticked ones (a checkbox in the list) and every client's meetings
  echo-app mirror --remove ~/Mirrors/work                            stop copying there""")
    s.add_argument("--status", action="store_true", help="only report, write nothing")
    s.add_argument("--force", action="store_true", help="read every recording again, even unchanged ones")
    s.add_argument("--json", action="store_true", help="each mirror, the pass and every recording it takes as JSON")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--add", metavar="FOLDER", help="set up a mirror in that folder (it must exist), or change one")
    g.add_argument("--remove", metavar="FOLDER", help="stop copying to that folder; its contents stay")
    s.add_argument("--name", help="with --add: the name the window shows (default: the folder's)")
    s.add_argument("--all", action="store_true", help="with --add: every recording goes")
    s.add_argument("--check", metavar="TAG", help="with --add: a checkbox in the list ticks the recordings that "
                                                  "go; ticking sets this tag")
    s.add_argument("--collections", metavar="A,B", help="with --add: every recording in these collections goes")
    s.add_argument("--tags", metavar="RULES", help='with --add: recordings with these tags go ("client:" = the '
                                                   'whole category)')
    s.add_argument("--audio", choices=["original", "opus"], default="original",
                   help="with --add: the recording's own audio, or a smaller Opus copy (48 kb/s) of lossless audio")
    s.set_defaults(func=_cmd_mirror)

    s = sub.add_parser("bundle", help="recordings as Markdown for an assistant: the transcript and, with Echo "
                                      "Studio, the summary and action items; printed, or a zip of notes")
    s.add_argument("ids", nargs="*", metavar="ID", help="recordings or linked sets")
    s.add_argument("--collection", metavar="NAME", help="every recording of a collection, oldest first")
    s.add_argument("--parts", metavar="A,B", help="only these parts (transcript, and with Echo Studio summary "
                                                  "and actions); default: all there are")
    s.add_argument("--timestamps", action="store_true", help="start each passage of the transcript with its time")
    s.add_argument("--out", metavar="PATH", help="a .zip (one note per recording) or a Markdown file; default: "
                                                 "standard output")
    s.set_defaults(func=_cmd_bundle)

    s = sub.add_parser("link", help="link recordings into one set, read and played in order "
                                    "(a set id among them: add to that set)")
    s.add_argument("ids", nargs="+", metavar="ID")
    s.add_argument("--title", help="the set's title (default: from its first part)")
    s.set_defaults(func=_cmd_link)

    s = sub.add_parser("unlink", help="dissolve a linked set, or take one recording out of its set")
    s.add_argument("id")
    s.set_defaults(func=_cmd_unlink)

    s = sub.add_parser("doctor", help="check prerequisites and install health")
    s.add_argument("--no-gpu", action="store_true", help="skip the GPU probe")
    s.set_defaults(func=_cmd_doctor)

    for register in _extensions():
        register(sub)
    return p


def _extensions():
    """Subcommands contributed by other modules (recorder, import, worker)."""
    from . import cli_ext, cli_rec, cli_tr, extensions  # noqa: F401 - registers subcommands

    # After Echo's own, and contained: an extension's clashing name or error leaves the rest working.
    return [*cli_ext.REGISTRARS, lambda sub: extensions.call("register_cli", sub)]


def main(argv: list[str] | None = None) -> int:
    from . import logs

    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    # "echo-app file.opus" (desktop "Open with") means: open the window and import the file.
    if argv and not argv[0].startswith("-") and argv[0] not in _command_names(parser):
        argv = ["gui", *argv]
    args = parser.parse_args(argv)
    name = getattr(args, "command", None) or "gui"
    logs.setup({"gui": "gui", "_recorder": "recorder", "_worker": "worker"}.get(name, "cli"), verbose=args.verbose)
    if not args.command:
        return _cmd_gui(args)
    return args.func(args) or 0


def _command_names(parser) -> set[str]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def gui_main() -> int:
    return main([])
