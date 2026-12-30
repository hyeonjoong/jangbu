from __future__ import annotations

import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

from . import __version__, views
from . import classify as cl
from .ledger import read, since
from .mask import assigned, drop, mask, show_command
from .shell import ShellError, parse


def config() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def rules_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "jangbu" / "rules.toml"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="jangbu", description="What your Claude Code sessions did outside the conversation, read from the transcripts on this computer. Nothing is run and nothing is sent.",
        epilog="kinds: " + "; ".join(f"{k} ({v})" for k, v in cl.KINDS.items()),
    )
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", metavar="COMMAND", required=True)
    views_ = {
        "today": "show what happened today",
        "list": "show the last 7 days, or another period with --since",
        "unknown": "list MCP tools the ledger cannot place, as a start for your rules file",
    }
    for name, text in views_.items():
        p = sub.add_parser(name, help=text, description=text)
        if name != "today":
            p.add_argument("--since", default="7d", metavar="WHEN", help="24h, 7d, a date such as 2026-12-01, today or all (default: 7d)")
        p.add_argument("--project", metavar="TEXT", help="only projects whose folder contains this text")
        p.add_argument("--from", dest="folder", type=Path, metavar="FOLDER", help="where the transcripts are (default: ~/.claude/projects)")
        p.add_argument("--rules", type=Path, metavar="FILE", help="your rules (default: ~/.config/jangbu/rules.toml, if there is one)")
        if name != "unknown":
            p.add_argument("--kind", action="append", choices=list(cl.KINDS), metavar="KIND", help="only this kind. Can be repeated")
            p.add_argument("--html", type=Path, metavar="FILE", help="write one HTML page")
            p.add_argument("--csv", type=Path, metavar="FILE", help="write CSV")
            p.add_argument("--json", type=Path, metavar="FILE", help="write JSON (- for the screen)")
            p.add_argument("--counts", action="store_true", help="print numbers only, no names or targets")
    p = sub.add_parser("explain", help="show how a shell line would be entered, without running it")
    p.add_argument("command", help='for example "cd app && git push"')
    p.add_argument("--rules", type=Path, metavar="FILE")
    a = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    try:
        code = run(a)
        sys.stdout.flush()  # a closed pipe shows here, not after the end
        return code
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def load_rules(path: Path | None) -> cl.Rules:
    if path is None and not rules_file().exists():
        return cl.Rules()
    return cl.Rules.load(path or rules_file())


def explain(text: str, rules: cl.Rules) -> int:
    here = cl.slashes(str(Path.cwd()))
    at = cl.Place(cl.slashes(str(Path.home())), here, here)
    try:
        line = parse(text)
    except ShellError as e:
        raise ValueError(f"This line cannot be read as shell: {e}.") from e
    n, secrets = 0, assigned(text)
    for c, x in cl.line(line, at, rules):
        n += 1
        print(f"{x.kind}: {x.what}{': ' + drop(mask(x.target), secrets) if x.target else ''}\n    {drop(show_command(c.name, c.words), secrets)}" + (f"\n    Undo: {x.undo}" if x.undo else ""))
    if not n:
        print("Nothing the ledger would enter.")
    if any(cl.blind(c) for c in line):
        print("It runs a script or program. What that does inside is not visible.")
    return 0


def check_free(path: Path) -> None:
    """Only a file that jangbu wrote is replaced."""
    if not path.is_file() or not path.stat().st_size:
        return
    with path.open("rb") as f:
        start = f.read(2000).decode("utf-8", "replace")
    if not ("<title>jangbu: " in start or start.startswith(",".join(views.COLUMNS)) or start.startswith('{\n "tool": "jangbu ')):
        raise ValueError(f"{path} is already there and was not written by jangbu. Give another name.")


def run(a: argparse.Namespace) -> int:
    rules = load_rules(a.rules)
    if a.cmd == "explain":
        return explain(a.command, rules)
    folder = a.folder or config()
    if not folder.is_dir():
        raise ValueError(f"There is no folder {folder}. Give the place of your transcripts with --from.")
    for path in (a.html, a.csv, a.json) if a.cmd != "unknown" else ():
        if path is not None and str(path) != "-":
            check_free(path)
    period = "today" if a.cmd == "today" else a.since
    began = time.perf_counter()
    book = read(folder, rules, since(period))
    seconds = time.perf_counter() - began
    if a.project:
        book = book.only(a.project)
    entries = book.entries
    label = {"all": "All sessions", "today": "Today"}.get(period, f"Since {period}" if "-" in period else f"Last {period}")
    if a.cmd == "unknown":
        found = Counter(e.what for e in entries if e.kind == "unknown")
        print(f"# {len(found)} MCP tools without a place. Copy what you need into {rules_file()}, and set kind to ignore or to one of:\n# {', '.join(cl.KINDS)}")
        for what, n in found.most_common():
            print(f'\n# {n} calls\n[[rule]]\ntool = "mcp__*__{what.split(" (")[0]}"\nkind = "unknown"')
        return 0
    entries = [e for e in entries if not a.kind or e.kind in a.kind]
    wrote = False
    for path, make in ((a.html, lambda: views.to_html(book, entries, label)), (a.csv, lambda: views.to_csv(entries)), (a.json, lambda: views.to_json(book, entries, label))):
        if path is None:
            continue
        wrote = True
        if str(path) == "-":
            print(make())
        else:
            path.write_text(make(), encoding="utf-8", newline="\n")
            print(f"Wrote {len(entries)} entries to {path}")
    if a.counts:
        print(views.counts(book, entries, seconds))
    elif not wrote:
        print(views.text(book, entries, label))
    return 0
