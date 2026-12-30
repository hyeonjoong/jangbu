"""Show the ledger as text, CSV, JSON or one HTML page."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from html import escape

from . import __version__
from .ledger import OK, SCREEN, SCRIPT, UNREAD, Entry, Ledger, as_dict

COLUMNS = ["time", "project", "session", "kind", "what", "target", "outcome", "allowed_by", "request", "undo", "command", "by", "folder"]


def cannot_see(book: Ledger) -> str:
    parts = [f"{count(book.gap(SCRIPT), 'shell call', 'shell calls')} ran a script or program whose inner actions are not visible here"]
    if n := book.gap(SCREEN):
        parts.append(f"{count(n, 'call', 'calls')} drove a browser, a screen or a terminal")
    if n := book.gap(UNREAD):
        parts.append(f"{count(n, 'shell line', 'shell lines')} could not be read")
    if book.broken or book.errors:
        parts.append(f"{count(book.broken, 'transcript line', 'transcript lines')} and {count(len(book.errors), 'file', 'files')} could not be read")
    return "Not in this ledger: " + "; ".join(parts) + "."


def summary(entries: list[Entry]) -> str:
    n = Counter(e.kind for e in entries)
    return ", ".join(f"{k} {v}" for k, v in n.most_common())


def count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def heading(entries: list[Entry], period: str) -> str:
    projects, sessions = len({e.folder for e in entries}), len({e.session for e in entries})
    return f"{period}: {count(len(entries), 'entry', 'entries')} from {count(sessions, 'session', 'sessions')} in {count(projects, 'project', 'projects')}"


def text(book: Ledger, entries: list[Entry], period: str) -> str:
    out = [heading(entries, period)]
    if entries:
        out += [summary(entries)]
    day = ""
    for e in entries:
        if e.time[:10] != day:
            day = e.time[:10]
            out += ["", day or "no time recorded"]
        out.append(f"  {e.time[11:16] or '--:--'}  {e.kind:<9} {e.what}{': ' + e.target if e.target else ''}  [{e.outcome}]")
        out.append(f"         {e.project}, session {e.session[:8]}{', subagent' if e.by == 'subagent' else ''}. Allowed by: {e.allowed_by}. Your last message: {e.request}.")
        if e.undo:
            out.append(f"         Undo: {e.undo}")
    return "\n".join([*out, "", cannot_see(book)])


def counts(book: Ledger, entries: list[Entry], seconds: float) -> str:
    """Numbers only, for sharing or measuring without showing any content."""
    out = [
        f"{len(entries)} entries. {book.files} files read ({book.bytes / 1e6:.0f} MB) in {seconds:.1f} s, {book.skipped} older files skipped, {book.calls} tool calls.",
        "kind: " + summary(entries),
        "outcome: " + ", ".join(f"{k} {v}" for k, v in Counter(e.outcome for e in entries).most_common()),
        cannot_see(book),
    ]
    return "\n".join(out)


def to_json(book: Ledger, entries: list[Entry], period: str) -> str:
    unseen = {"scripts": book.gap(SCRIPT), "screen_or_browser": book.gap(SCREEN), "unreadable_lines": book.gap(UNREAD), "broken_transcript_lines": book.broken, "unreadable_files": len(book.errors)}
    head = {"tool": f"jangbu {__version__}", "period": period, "not_visible": unseen}
    return json.dumps({**head, "entries": [as_dict(e) for e in entries]}, ensure_ascii=False, indent=1)


def to_csv(entries: list[Entry]) -> str:
    f = io.StringIO(newline="")
    w = csv.writer(f, lineterminator="\n")
    w.writerow(COLUMNS)
    for e in entries:
        d = as_dict(e)
        # A cell that starts like a formula would be run by a spreadsheet.
        w.writerow(["'" + d[c] if d[c][:1] in ("=", "+", "-", "@", "\t", "\r", "\n") else d[c] for c in COLUMNS])
    return f.getvalue()


STYLE = """
:root{color-scheme:light dark;--bg:#fbfaf7;--fg:#22211e;--dim:#6b6860;--line:#dedbd2;--card:#fff;--bad:#a3341f;--good:#2c6a45}
@media(prefers-color-scheme:dark){:root{--bg:#191a1b;--fg:#e6e4df;--dim:#a19e96;--line:#37383a;--card:#212224;--bad:#ef8a72;--good:#83c79c}}
*{box-sizing:border-box}body{margin:0 auto;max-width:62rem;padding:1.2rem;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
h1{font-size:1.4rem;margin:.2rem 0}h2{font-size:1rem;margin:1.6rem 0 .4rem;color:var(--dim)}p{margin:.3rem 0}.dim{color:var(--dim);font-size:.9rem}
input,select{font:inherit;color:inherit;background:var(--card);border:1px solid var(--line);border-radius:.4rem;padding:.4rem .6rem}
form{display:flex;flex-wrap:wrap;gap:.5rem;margin:1rem 0}input{flex:1 1 14rem;min-width:0}
details{background:var(--card);border:1px solid var(--line);border-radius:.4rem;margin:.35rem 0;padding:.5rem .7rem}summary{cursor:pointer;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.2rem .9rem;margin:.6rem 0 .2rem}dt{color:var(--dim)}dd{margin:0;overflow-wrap:anywhere}code{font:.88em ui-monospace,monospace}
.k{display:inline-block;min-width:5.2rem;font-weight:600}.ok{color:var(--good)}.bad{color:var(--bad)}time{color:var(--dim);margin-right:.5rem;font-variant-numeric:tabular-nums}
@media(max-width:32rem){dl{grid-template-columns:1fr}dt{margin-top:.3rem}}
"""
PAGE_CODE = """
const q=document.getElementById('q'),k=document.getElementById('k'),n=document.getElementById('n'),all=[...document.querySelectorAll('details')];
function f(){const s=q.value.toLowerCase();let c=0;for(const d of all){const h=!((!k.value||d.dataset.k===k.value)&&d.textContent.toLowerCase().includes(s));d.hidden=h;c+=!h}
n.textContent=c+' shown';for(const s of document.querySelectorAll('section'))s.hidden=![...s.querySelectorAll('details')].some(d=>!d.hidden)}
q.oninput=k.oninput=f;f();
"""


def to_html(book: Ledger, entries: list[Entry], period: str) -> str:
    def row(name: str, value: str, code: bool = False) -> str:
        return f"<dt>{name}</dt><dd>{'<code>' if code else ''}{escape(value)}{'</code>' if code else ''}</dd>" if value else ""

    body, day = [], None
    for e in entries:
        if e.time[:10] != day:
            body.append(("</section>" if day is not None else "") + f"<section><h2>{escape(e.time[:10] or 'no time recorded')}</h2>")
            day = e.time[:10]
        tone = "ok" if e.outcome == OK else "bad" if e.outcome in ("failed", "refused") else "dim"
        body.append(
            f'<details data-k="{escape(e.kind)}"><summary><time>{escape(e.time[11:16])}</time><span class="k">{escape(e.kind)}</span> {escape(e.what)}'
            f'{": " + escape(e.target) if e.target else ""} <span class="{tone}">[{escape(e.outcome)}]</span></summary><dl>'
            + row("Project", e.folder) + row("Session", f"{e.session}{' (subagent)' if e.by == 'subagent' else ''}") + row("Allowed by", e.allowed_by) + row("Your last message", e.request)
            + row("Undo", e.undo or "not known") + row("Command", e.command, True) + "</dl></details>"
        )
    kinds = "".join(f'<option value="{escape(k)}">{escape(k)} ({v})</option>' for k, v in Counter(e.kind for e in entries).most_common())
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
        f"<title>jangbu: {escape(period)}</title><style>{STYLE}</style></head><body><h1>What the agents did outside</h1><p>{escape(heading(entries, period))}</p>"
        f'<p class="dim">{escape(cannot_see(book))} Undo notes are advice in words. Nothing is run.</p>'
        f'<form onsubmit="return false"><input id="q" type="search" placeholder="Filter" aria-label="Filter">'
        f'<select id="k" aria-label="Kind"><option value="">all kinds</option>{kinds}</select><span id="n" class="dim"></span></form>'
        + "".join(body) + ("</section>" if entries else "") + f"<script>{PAGE_CODE}</script></body></html>\n"
    )
