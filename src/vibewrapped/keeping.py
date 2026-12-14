"""`vibewrapped keep`, `forget` and `exclude`: what stays in your history, and what never does.

Each one says what it will do before it does it, and asks. None of them touches a tool's own logs.

Two rules hold for every change here:
- What is said before something is deleted is read from your tools at that moment, not from an index built
  earlier, and it says so when something cannot be told. After the yes it is checked once more; if it stopped
  being true while the question was on screen, nothing is deleted.
- A change is made with the lock held, on what was decided as it is then: read again after the yes, never the
  reading from before the question. So a second command that finished in the meantime is added to, not undone.
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

from . import insights, kept, render, typed
from .config import Config
from .core import iso
from .doctor import _ago, short
from .history import History, lock
from .history import path as history_path
from .index import build
from .render import Style
from .sources import all_sources

NOT_COVERED = ("Not covered: backups, copies you exported or pasted elsewhere, and what was already saved as a file "
               "(a wrapped, a card, profile.md and voice.md hold counts that included it). The space it took on disk "
               "is freed, not wiped.")


def _mb(n: int) -> str:
    return f"{n / 1e6:.1f} MB" if n >= 1e5 else f"{max(1, round(n / 1e3))} kB" if n else "0 MB"


def _s(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _yes(args, question: str) -> bool:
    if getattr(args, "yes", False):
        return True
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit("This changes what vibewrapped holds, so it asks first. Run it in a terminal, or add --yes "
                         "once you have read what it does (--dry-run shows it and changes nothing).")
    try:
        return input(f"  {question} [y/N] ").strip().lower() in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def _counts(db: Path) -> dict:
    """How many conversations are in the index from a kept copy, by why: as of when that index was built."""
    out = {"only-copy": 0, "not-found": 0}
    if not db.exists():
        return out
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for k, n in con.execute("SELECT kept, count(*) FROM sessions WHERE kept IS NOT NULL GROUP BY 1"):
            out[k] = n
        con.close()
    except sqlite3.Error:
        pass
    return out


def status(db: Path) -> dict:
    hist = History.load()
    n, size = kept.size(kept.folder())
    counts = _counts(db)
    return {"keep": hist.keep, "keep_since": hist.keep_since, "kept": n, "bytes": size, "path": str(kept.folder()),
            "only_copy": counts["only-copy"], "not_found": counts["not-found"],
            "index_built": iso(db.stat().st_mtime) if db.exists() else None,
            "forgotten": len(hist.forgotten), "excluded": sorted(hist.excluded), "history_file": str(history_path())}


def _rebuild(db: Path, cfg: Config, quiet: bool, note: str = "indexing your AI history…") -> dict:
    if sys.stderr.isatty() and not quiet:
        sys.stderr.write(f"  {note}\n")
    return build(db, cfg, quiet=quiet)


def _read_now(db: Path, cfg: Config, quiet: bool) -> None:
    """Before saying what a deletion would cost, read the tools as they are: an index from earlier may count a
    conversation as still in its tool when its log has gone since. Whatever the refresh settings say. If the tools
    cannot be read, this fails and nothing is asked or deleted."""
    _rebuild(db, cfg, quiet, "reading your tools as they are now…")


def _facts(db: Path, where: str = "1", params: list | tuple = ()) -> dict[str, tuple[str | None, str | None]]:
    """For each conversation in the index: whether it is there from a kept copy (and why), and the log it was read
    from if that file is there."""
    con = insights.open_db(db)
    try:
        return {r["id"]: (r["kept"], r["source_path"] if r["source_path"] and Path(r["source_path"]).exists() else None)
                for r in con.execute(f"SELECT id, kept, source_path FROM sessions WHERE {where}", list(params))}
    finally:
        con.close()


def _still_true(db: Path, shown: dict, where: str = "1", params: list | tuple = ()) -> None:
    """Called with the lock held, after the yes and before anything is deleted. `shown` is `_facts` as it was when
    the question was put. A conversation that was in its tool's own log then and is not now would be deleted for
    good without that having been said, so nothing is deleted and the command is to be run again."""
    if not db.exists():
        raise SystemExit("Nothing was deleted. The index was removed while the question was on screen, so what you "
                         "were shown can no longer be checked. Run the command again.")
    now = _facts(db, where, params)
    lost = {i for i, (why, _) in now.items() if why is not None and shown.get(i, (None, None))[0] is None}
    lost |= {i for i, (why, log) in shown.items() if why is None and log and not Path(log).exists()}
    if lost:
        n = len(lost)
        raise SystemExit(render.fit(
            f"Nothing was deleted. While the question was on screen, {_s(n, 'conversation')} stopped being in "
            f"{'its' if n == 1 else 'their'} tool's own logs, so what you were shown is no longer true: going on "
            f"would have removed {'it' if n == 1 else 'them'} for good. Run the command again to see what is true now."))


def _unsure(n: int, first: bool) -> str:
    """The sentence for conversations that are here from a kept copy while their tool could not be asked."""
    return (f"  For {_s(n, 'more' if not first else 'of them')} it cannot be told whether the tool still has "
            f"{'it' if n == 1 else 'them'}: {'its' if n == 1 else 'their'} log was not found or could not be read just "
            f"now. If the tool no longer has {'it' if n == 1 else 'them'}, this removes {'it' if n == 1 else 'them'} "
            "for good.")


# ---------------------------------------------------------------- keep

def keep(args, cfg: Config, st: Style, db: Path, emit) -> None:
    if args.demo:
        raise SystemExit("The demo runs on made-up conversations: there is nothing of yours to keep.")
    action = args.action or "status"
    where = kept.folder()
    if action == "on":
        if History.load().keep:
            print(f"  Keeping is already on. Kept conversations are in {short(where)}.")
            return
        print(render.fit("\n".join([
            "", "  " + st.bold("Keep your conversations?"), "",
            f"  vibewrapped will write a copy of every conversation it reads to {short(where)}: one file each, "
            "readable only by you. They stay there, and stay searchable, after the tool they came from deletes its "
            "own log. It starts with what your tools still have today; what they already deleted cannot be brought "
            "back.",
            "  That also holds for a conversation you delete in its tool yourself: its copy stays here, on this "
            "computer, until you remove it with `vibewrapped forget`.",
            "  Nothing leaves this computer. `vibewrapped keep off` stops adding to the copies, "
            "`vibewrapped keep clear` deletes them all.", ""])))
        if not _yes(args, "Keep them?"):
            print("  Nothing changed.")
            return
        with lock():
            hist = History.load()  # as it is now: what was forgotten while the question was on screen stays forgotten
            hist.keep, hist.keep_since = True, hist.keep_since or iso(time.time())
            hist.save()
            info = _rebuild(db, cfg, args.json)  # now, while the logs are there: not at some later report
        n, size = kept.size(where)
        emit({"keep": True, "kept": n, "bytes": size, "path": str(where), "written": int(info.get("kept_written", 0))},
             f"  Keeping is on. {_s(n, 'conversation')} kept · {_mb(size)} · {short(where)}")
    elif action == "off":
        with lock():
            hist = History.load()
            if not hist.keep:
                print("  Keeping is already off.")
                return
            hist.keep = False
            hist.save()
        n, size = kept.size(where)
        emit({"keep": False, "kept": n, "bytes": size, "path": str(where)}, render.fit(
            f"  Keeping is off. Nothing was deleted: the {_s(n, 'conversation')} already kept ({_mb(size)}) stay in "
            f"{short(where)} and stay searchable. New conversations, and what is added to old ones, are no longer "
            "copied. `vibewrapped keep clear` deletes the kept copies."))
    elif action == "clear":
        if not kept.size(where)[0]:
            print("  Nothing is kept.")
            return
        _read_now(db, cfg, args.json)
        n, size = kept.size(where)
        shown = _facts(db)
        only = sum(1 for why, _ in shown.values() if why == "only-copy")
        unsure = sum(1 for why, _ in shown.values() if why == "not-found")
        bad = len(kept.headers(where)[1])
        lines = ["", "  " + st.bold(f"Delete all {n:,} kept conversations ({_mb(size)})?"), "",
                 "  Your tools were read just now."]
        if only:
            lines.append(f"  {_s(only, 'of them is', 'of them are')} in your index only because of the kept copy: the "
                         f"tool no longer has {'it' if only == 1 else 'them'}. This removes "
                         f"{'it' if only == 1 else 'them'} for good.")
        if unsure:
            lines.append(_unsure(unsure, first=not only))
        if bad:
            lines.append(f"  {_s(bad, 'kept file')} cannot be read, so what {'it holds' if bad == 1 else 'they hold'} "
                         "cannot be told either. " + ("It is" if bad == 1 else "They are") + " deleted too.")
        if not (only or unsure or bad):
            lines.append("  Your tools still have every one of them, so nothing leaves your index.")
        lines += ["  Conversations your tools still have stay searchable. Keeping is turned off, so nothing is copied "
                  "again until you turn it on.", ""]
        print(render.fit("\n".join(lines)))
        if not _yes(args, "Delete the kept copies?"):
            print("  Nothing changed.")
            return
        with lock():
            _still_true(db, shown)
            hist = History.load()
            hist.keep = False
            hist.save()  # first: the build below must not write them again
            n = kept.size(where)[0]
            for f in where.glob("*.json.gz"):
                f.unlink(missing_ok=True)
            kept.sweep(where, lambda pid: False)
            _rebuild(db, cfg, args.json)
        emit({"keep": False, "kept": kept.size(where)[0], "deleted": n, "only_copies": only, "not_found": unsure},
             f"  Deleted {_s(n, 'kept conversation')}. Keeping is off.")
    else:
        d = status(db)
        if args.json:
            emit(d, "")
            return
        out = render.header(st, "keep", "what stays after a tool deletes its log")
        if d["keep"]:
            out.append(f"  Keeping is {st.bold('on')}" + (f" since {d['keep_since'][:10]}." if d["keep_since"] else "."))
        else:
            out.append(f"  Keeping is {st.bold('off')}. Your index holds what your tools still have: when a tool deletes "
                       "a conversation's log, the conversation leaves the index too.")
        if d["kept"]:
            out.append(f"  {_s(d['kept'], 'conversation')} kept · {_mb(d['bytes'])} · {short(d['path'])}")
            if d["only_copy"] or d["not_found"]:
                out.append(f"  When the index was last built ({_ago(db.stat().st_mtime)}):")
            if d["only_copy"]:
                out.append(f"    {_s(d['only_copy'], 'was', 'were')} the only copy: the tool no longer had "
                           f"{'it' if d['only_copy'] == 1 else 'them'}.")
            if d["not_found"]:
                out.append(f"    {_s(d['not_found'], 'was', 'were')} here from the kept copy because the log was not "
                           "found or could not be read.")
        if d["forgotten"] or d["excluded"]:
            out.append("  Left out: " + " · ".join(x for x in (
                f"{_s(d['forgotten'], 'forgotten conversation')}" if d["forgotten"] else "",
                "projects " + ", ".join(d["excluded"]) if d["excluded"] else "") if x))
        out.append("")
        cmds = ([("vibewrapped keep off", "stop adding to them; nothing is deleted"),
                 ("vibewrapped keep clear", "delete every kept copy")] if d["keep"] else
                [("vibewrapped keep on", "keep a copy of every conversation")]
                + ([("vibewrapped keep clear", "delete every kept copy")] if d["kept"] else []))
        cmds += [("vibewrapped forget ID", "remove one conversation for good"),
                 ("vibewrapped exclude PROJECT", "leave a whole project out")]
        w = max(len(typed(c)) for c, _ in cmds) + 3
        out += [f"    {typed(c).ljust(w)}{st.dim(what)}" for c, what in cmds]
        print(render.done(out))


# ---------------------------------------------------------------- forget

def _line(r) -> str:
    what = " · ".join(x for x in (r["source"], r["project"], f"“{' '.join(r['title'].split())[:32]}”" if r["title"] else "",
                                  _s(r["n_messages"] or 0, "message")) if x)
    return f"    {(r['started_at'] or '')[:10] or '          '}  {what}"


def forget(args, cfg: Config, st: Style, db: Path, emit) -> None:
    if args.demo:
        raise SystemExit("The demo runs on made-up conversations: there is nothing of yours to forget.")
    if args.undo:
        names = [m.NAME for m in all_sources()]
        if db.exists():
            con = insights.open_db(db)
            names += [r[0] for r in con.execute("SELECT DISTINCT source FROM sessions")]
            con.close()
        with lock():
            hist = History.load()
            hit = [s for s in dict.fromkeys(names) if hist.unforget(s, args.undo)]
            if not hit:
                raise SystemExit(f"{args.undo} is not among the forgotten conversations. It takes the whole id, exactly "
                                 "as it was (the name of its log file, for most tools).")
            hist.save()
            _rebuild(db, cfg, args.json)
        emit({"restored": args.undo}, render.fit(
            f"  {args.undo} is no longer forgotten. It is back in the index if its tool still has its log; "
            "the kept copy that was deleted is not."))
        return
    if not args.sessions and not args.project:
        n = len(History.load().forgotten)
        emit({"forgotten": n}, render.fit(
            f"  {_s(n, 'conversation')} forgotten." + (" Only a fingerprint of each is held, to keep it from being "
                                                       "read again: no title, no words." if n else "")
            + "\n    vibewrapped forget ID               one conversation (ids are in `vibewrapped search`)"
              "\n    vibewrapped forget --project NAME   every conversation of one project"
              "\n    vibewrapped forget ID --dry-run     what would go, changing nothing"))
        return
    _read_now(db, cfg, args.json)
    con = insights.open_db(db)
    try:
        ids: list[str] = []
        for s in args.sessions:
            sid = insights.find_session(con, s)
            if not sid:
                raise SystemExit(f"No conversation {s} in your index. Copy the id from `vibewrapped search`: the whole "
                                 "id, or enough of its start to match only one.")
            ids.append(sid)
        if args.project:
            name, near = insights.resolve_project(con, args.project)
            if name is None:
                raise SystemExit(f"No project named {args.project!r} in your history. "
                                 + (f"Did you mean: {', '.join(near)}?" if near else ""))
            ids += [r[0] for r in con.execute("SELECT id FROM sessions WHERE project = ? ORDER BY started_at", (name,))]
        ids = list(dict.fromkeys(ids))
        marks = ",".join("?" * len(ids))
        cols = "id, source, parent_id, project, title, started_at, n_messages, source_path, kept"
        main = [dict(r) for r in con.execute(f"SELECT {cols} FROM sessions WHERE id IN ({marks}) ORDER BY started_at", ids)]
        subs = [dict(r) for r in con.execute(
            f"SELECT {cols} FROM sessions WHERE parent_id IN ({marks}) AND id NOT IN ({marks})", ids + ids)]
    finally:
        con.close()
    mine = f"id IN ({marks}) OR parent_id IN ({marks})"
    shown = _facts(db, mine, ids + ids)
    logs = sorted({r["source_path"] for r in main + subs if r["kept"] is None and r["source_path"]})
    only = [r for r in main + subs if r["kept"] == "only-copy"]
    unsure = [r for r in main + subs if r["kept"] == "not-found"]
    plan = {"conversations": [{k: r[k] for k in ("id", "source", "project", "title", "started_at", "n_messages", "kept")}
                              for r in main], "run_by_agents_for_them": len(subs), "logs_left_in_place": logs,
            "only_copies": len(only), "not_found": len(unsure)}
    if args.json and args.dry_run:
        emit({"dry_run": True, **plan}, "")
        return
    what = _s(len(main), "conversation") + (f" (and {len(subs):,} that agents ran for {'it' if len(main) == 1 else 'them'})"
                                           if subs else "")
    lines = ["", "  " + st.bold(f"Forget {what}?"), ""] + [_line(r) for r in main[:12]]
    if len(main) > 12:
        lines.append(f"    … and {len(main) - 12:,} more")
    lines += ["", "  It leaves vibewrapped's index, search and reports, vibewrapped's kept copy is deleted, and it is not "
                  "read again. Only a fingerprint stays, to recognise it: no title, no words."]
    if only:
        lines.append(f"  {_s(len(only), 'of these exists', 'of these exist')} only as a kept copy: after this "
                     f"{'it is' if len(only) == 1 else 'they are'} gone for good.")
    if unsure:
        lines.append(_unsure(len(unsure), first=not only))
    if logs:
        lines += ["  The tool's own " + ("log stays" if len(logs) == 1 else "logs stay") + " where "
                  + ("it is" if len(logs) == 1 else "they are") + ": vibewrapped never changes a tool's files. Delete "
                  + ("it" if len(logs) == 1 else "them") + " there if you want "
                  + ("it" if len(logs) == 1 else "them") + " off this computer:"]
        lines += [f"    {short(p)}" for p in logs[:5]] + ([f"    … and {len(logs) - 5:,} more"] if len(logs) > 5 else [])
    print(render.fit("\n".join(lines + [""])))
    if args.dry_run:
        print("  Nothing changed (--dry-run).")
        return
    if not _yes(args, "Forget " + ("it" if len(main) == 1 and not subs else "them") + "?"):
        print("  Nothing changed.")
        return
    with lock():
        _still_true(db, shown, mine, ids + ids)
        # 1. The fingerprints, added to what is decided now and written whole: from here on no build lets these in,
        #    and any index built before is rebuilt before it is read (its stamp no longer matches).
        hist = History.load()
        for r in main:
            hist.forget(r["source"], r["id"])
        hist.save()
        # 2. vibewrapped's own copies: the kept files, and the index that still holds the words.
        where = kept.folder()
        for r in main + subs:
            kept.remove(where, r["source"], r["id"])
        db.unlink(missing_ok=True)
        # 3. An index without them. If this is cut short there is no index, and the next command builds one.
        _rebuild(db, cfg, args.json)
    con = insights.open_db(db)
    try:
        left = con.execute(f"SELECT count(*) FROM sessions WHERE id IN ({marks}) OR parent_id IN ({marks})",
                           ids + ids).fetchone()[0]
    finally:
        con.close()
    if left:
        raise SystemExit(f"{left} of them are still in the index. That should not happen: please open an issue.")
    emit({"forgotten": [r["id"] for r in main], "run_by_agents_for_them": len(subs), "logs_left_in_place": logs},
         render.fit(f"  Forgotten: {what}. Checked: none of it is in the index.\n"
                    + ("  Still on this computer, in the tool's own files: " + ", ".join(short(p) for p in logs[:3])
                       + (f" and {len(logs) - 3:,} more" if len(logs) > 3 else "") + ".\n" if logs else "")
                    + "  " + NOT_COVERED
                    + f"\n  To take it back while the tool still has its log: vibewrapped forget --undo {main[0]['id']}"))


# ---------------------------------------------------------------- exclude

def exclude(args, cfg: Config, st: Style, db: Path, emit) -> None:
    if args.demo:
        raise SystemExit("The demo runs on made-up conversations: there is nothing of yours to leave out.")
    hist = History.load()
    if not args.project_name:
        emit({"excluded": sorted(hist.excluded)}, render.fit(
            ("  Left out: " + ", ".join(sorted(hist.excluded)) + "." if hist.excluded else "  No project is left out.")
            + "\n    vibewrapped exclude NAME            index and keep nothing from that project"
              "\n    vibewrapped exclude NAME --remove   read it again"))
        return
    if args.remove:
        with lock():
            hist = History.load()
            name = next((p for p in hist.excluded if p.lower() == args.project_name.lower()), None)
            if name is None:
                raise SystemExit(f"{args.project_name} is not left out." + (
                    f" Left out: {', '.join(sorted(hist.excluded))}." if hist.excluded else ""))
            hist.excluded.remove(name)
            hist.save()
            _rebuild(db, cfg, args.json)
        emit({"excluded": sorted(hist.excluded), "restored": name}, render.fit(
            f"  {name} is read again. What its tools still have is back in the index; kept copies that were deleted "
            "are not."))
        return
    _read_now(db, cfg, args.json)
    con = insights.open_db(db)
    try:
        name, near = insights.resolve_project(con, args.project_name)
        if name is None:
            raise SystemExit(f"No project named {args.project_name!r} in your history. "
                             + (f"Did you mean: {', '.join(near)}?" if near else ""))
    finally:
        con.close()
    shown = _facts(db, "project = ?", [name])
    n = len(shown)
    only = sum(1 for why, _ in shown.values() if why == "only-copy")
    unsure = sum(1 for why, _ in shown.values() if why == "not-found")
    where = kept.folder()

    def copies() -> list[str]:
        return [k for k, h in kept.headers(where)[0].items() if h.get("project") == name]

    files = copies()
    plan = {"project": name, "conversations": n, "kept_copies_deleted": len(files), "only_copies": only,
            "not_found": unsure}
    if args.json and args.dry_run:
        emit({"dry_run": True, **plan}, "")
        return
    print(render.fit("\n".join([
        "", "  " + st.bold(f"Leave {name} out?"), "",
        f"  {_s(n, 'conversation')} of {name} {'leaves' if n == 1 else 'leave'} vibewrapped's index, search and "
        "reports, and nothing from that project is indexed or kept from now on. vibewrapped still has to open a log "
        "to see which project it belongs to; it stores nothing from it.",
        (f"  {_s(len(files), 'kept copy', 'kept copies')} of it {'is' if len(files) == 1 else 'are'} deleted"
         + (f", {only:,} of them the only copy: gone for good." if only else ".") if files else ""),
        _unsure(unsure, first=True) if unsure else "",
        "  The tools' own logs stay where they are. `vibewrapped exclude " + name + " --remove` reads the project "
        "again.", ""])))
    if args.dry_run:
        print("  Nothing changed (--dry-run).")
        return
    if not _yes(args, f"Leave {name} out?"):
        print("  Nothing changed.")
        return
    with lock():
        _still_true(db, shown, "project = ?", [name])
        hist = History.load()
        hist.excluded = sorted({*hist.excluded, name})
        hist.save()
        files = copies()  # as they are now
        plan["kept_copies_deleted"] = len(files)
        for k in files:
            (where / f"{k}.json.gz").unlink(missing_ok=True)
        db.unlink(missing_ok=True)
        _rebuild(db, cfg, args.json)
    emit({"excluded": hist.excluded, **plan}, render.fit(
        f"  {name} is left out: {_s(n, 'conversation')} removed from the index"
        + (f", {_s(len(files), 'kept copy', 'kept copies')} deleted" if files else "") + ".\n  " + NOT_COVERED))
