"""Read Claude Code transcripts and list what the agent did to the world outside the project."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

from . import classify as cl
from .mask import assigned, drop, mask, show_command, visible
from .shell import ShellError, parse

# What the ledger can only count: scripts and programs, screen control, unreadable lines.
SCRIPT, SCREEN, UNREAD = "script", "screen", "unread"
OK, FAILED, REFUSED, UNCLEAR, RUNNING, MISSING = "ok", "failed", "refused", "unclear", "in background", "no result"
WRITERS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
OTHER_TOOLS = {
    "CronCreate": ("schedule", "created a scheduled job", "Yes: delete the job."), "CronDelete": ("schedule", "deleted a scheduled job", ""),
    "RemoteTrigger": ("schedule", "changed or ran a remote trigger", ""),
    "Artifact": ("publish", "published a page", "Partly: delete it. It may have been shared."),
}


@dataclass
class Entry:
    time: str
    project: str
    session: str
    kind: str
    what: str
    target: str
    outcome: str
    allowed_by: str
    request: str
    undo: str
    command: str = ""
    by: str = "main agent"
    folder: str = ""


@dataclass
class Ledger:
    entries: list[Entry] = field(default_factory=list)
    files: int = 0
    skipped: int = 0  # not read because they are older than the period
    bytes: int = 0
    calls: int = 0
    gaps: Counter = field(default_factory=Counter)  # (folder, what the ledger could not see): calls
    broken: int = 0  # transcript lines that cannot be read
    errors: list[str] = field(default_factory=list)

    def gap(self, what: str) -> int:
        return sum(n for (_, w), n in self.gaps.items() if w == what)

    def only(self, project: str) -> Ledger:
        """The part of the ledger for projects whose folder contains a text."""
        p = project.lower()
        return replace(self, entries=[e for e in self.entries if p in e.folder.lower()], gaps=Counter({k: n for k, n in self.gaps.items() if p in k[0].lower()}))


def local(stamp: str) -> datetime | None:
    try:
        return datetime.fromisoformat(stamp).astimezone()
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def since(text: str, now: datetime | None = None) -> datetime | None:
    """today, all, 7d, 24h or a date."""
    if text == "all":
        return None
    if text == "today" and now is None:  # by way of the date, so that midnight is right on a day when the clock changes
        return datetime.combine(datetime.now().date(), datetime.min.time()).astimezone()
    now = now or datetime.now().astimezone()
    if text == "today":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        if m := re.fullmatch(r"(\d{1,5})([hdw])", text):
            return now - timedelta(hours=int(m[1]) * {"h": 1, "d": 24, "w": 168}[m[2]])
        return datetime.fromisoformat(text).astimezone()
    except (ValueError, OverflowError, OSError):
        raise ValueError(f"{text!r} is not a period. Use today, all, 24h, 7d or a date such as 2026-12-01.") from None


# --- one transcript


@dataclass
class _Call:
    entries: list[Entry]
    proofs: list[tuple[bool, bool]]  # what exit code zero, and any other, proves for each entry
    git: bool = True  # no other git command could have printed what looks like proof
    gh: bool = True


ID = re.compile(rb'"tool_use_id":\s*"([^"]+)"')
USER = re.compile(rb'"type":\s*"user"')
REFUSAL = re.compile(r"(?:<tool_use_error>)?(?:The user doesn't want to proceed|Permission to use|Permission for this action|Claude requested permissions|This command requires approval)")
STOPPED = re.compile(r"\AExit code (?:124|130|137|142|143)\b|^Command timed out after ", re.M)  # cut off: it may have done its work before
NOT_TYPED = re.compile(r"\s*<(?:task-notification|local-command|command-name|system-reminder|bash-|teammate-message)")


class _Reader:
    def __init__(self, book: Ledger, rules: cl.Rules, start: datetime | None, home: str, seen: dict[str, _Call | None]):
        self.book, self.rules, self.start, self.home, self.seen = book, rules, start, home, seen

    def read(self, path: Path) -> None:
        self.root, self.prompt, self.mode, self.waiting = "", None, "", {}
        with path.open("rb") as f:
            for line in f:
                self.book.bytes += len(line)
                called = b'"tool_use"' in line
                ids = ID.findall(line)
                queued = b'"queued_command"' in line
                if ids and not called:
                    if not any(i.decode("ascii", "replace") in self.waiting for i in ids):
                        continue
                elif not called and not queued and not USER.search(line):
                    continue
                try:
                    d = json.loads(line)
                    if isinstance(d, dict):
                        self.record(d)
                except (ValueError, TypeError, AttributeError, RecursionError):
                    self.book.broken += 1

    def record(self, d: dict) -> None:
        if not self.root and isinstance(d.get("cwd"), str):
            self.root = cl.slashes(d["cwd"]).rstrip("/") or "/"
        if isinstance(d.get("permissionMode"), str):
            self.mode = d["permissionMode"]
        content = d["message"].get("content") if isinstance(d.get("message"), dict) else None
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        if d.get("type") == "assistant":
            for b in blocks:
                if b.get("type") == "tool_use" and isinstance(b.get("input"), dict) and isinstance(b.get("id"), str):
                    self.call(d, str(b.get("name")), b["input"], b["id"])
        elif d.get("type") == "user":
            results = [b for b in blocks if b.get("type") == "tool_result"]
            for b in results:
                self.result(d, b)
            if not results:
                self.typed(d, content if isinstance(content, str) else "\n".join(str(b.get("text", "")) for b in blocks))

        elif d.get("type") == "attachment" and isinstance(a := d.get("attachment"), dict) and a.get("type") == "queued_command" and a.get("commandMode") == "prompt":
            text = a.get("prompt")  # typed while the agent was working
            self.typed({**d, "origin": a.get("origin"), "isMeta": a.get("isMeta")}, text if isinstance(text, str) else "\n".join(str(b.get("text", "")) for b in text or [] if isinstance(b, dict)))

    def typed(self, d: dict, text: str) -> None:
        """Remember the last message a person wrote."""
        origin = d.get("origin")
        machine = isinstance(origin, dict) and origin.get("kind") not in (None, "human")
        if not (d.get("isMeta") or d.get("isCompactSummary") or machine or NOT_TYPED.match(text)):
            self.prompt = text

    def call(self, d: dict, tool: str, data: dict, key: str) -> None:
        when = local(d.get("timestamp", ""))
        if key in self.seen:  # resumed and forked sessions repeat old calls. The result may be in the copy only
            if call := self.seen[key]:
                self.waiting[key] = call
            return
        if self.start and when and when < self.start:
            return
        self.seen[key] = None
        self.book.calls += 1
        cwd = cl.slashes(d["cwd"]) if isinstance(d.get("cwd"), str) else None
        found: list[tuple[cl.Action, str, tuple[bool, bool]]] = []
        if tool == "Bash" and isinstance(data.get("command"), str):
            found = self.shell(data["command"], cwd)
        elif tool in WRITERS:
            path = data.get("file_path") or data.get("notebook_path") or ""
            found = [(a, tool, (True, True)) for a in cl.written_file(str(path), cl.Place(self.home, self.root, cwd))]
        elif tool.startswith("mcp__"):
            a = cl.mcp(tool, data, self.rules)
            if a == "blind":
                self.miss(SCREEN)
            elif a is None:  # it may still turn out to be declared as writing
                a = cl.mcp(tool, data, self.rules, "declared")
                if isinstance(a, cl.Action) and a.kind == "unknown":
                    found = [(a, "?", (True, True))]
            else:
                found = [(a, tool, (True, True))]
        elif tool in OTHER_TOOLS:
            kind, what, undo = OTHER_TOOLS[tool]
            found = [(cl.Action(kind, what, cl._target(data), undo), tool, (True, True))]
        elif tool == "PowerShell":
            self.miss(SCRIPT)
        if not found:
            return
        agent = bool(d.get("agentId") or d.get("isSidechain"))
        entries = [
            Entry(
                time=when.isoformat(timespec="seconds") if when else "", project=visible(self.root.rsplit("/", 1)[-1] or self.root), session=visible(str(d.get("sessionId", ""))), kind=a.kind,
                what=mask(a.what), target=mask(a.target), outcome=MISSING,
                allowed_by=f"not recorded (mode: {self.mode})" if self.mode else "not recorded", request="made by a subagent" if agent else named(a, self.prompt), undo=mask(a.undo), command=text,
                by="subagent" if agent else "main agent", folder=self.folder(),
            )
            for a, text, _ in found
        ]
        self.waiting[key] = self.seen[key] = _Call(entries, [p for _, _, p in found], tool != "Bash" or self.git == 1, tool != "Bash" or self.gh == 1)
        self.book.entries += entries

    def folder(self) -> str:
        return visible(cl.Place(self.home, self.root, None).short(self.root))

    def miss(self, what: str) -> None:
        self.book.gaps[self.folder(), what] += 1

    def shell(self, text: str, cwd: str | None) -> list[tuple[cl.Action, str, tuple[bool, bool]]]:
        try:
            commands = parse(text)
        except (ShellError, RecursionError):
            self.miss(UNREAD)
            return []
        out, secrets = [], assigned(text)
        self.gh = sum(c.name in ("gh", "glab") for c in commands)
        self.git = sum(c.name == "git" and bool({"push", "pull", "fetch", "clone", "remote"} & set(c.words)) for c in commands)
        for c, a in cl.line(commands, cl.Place(self.home, self.root, cwd), self.rules):
            a.target = drop(a.target, secrets)
            shown = drop(show_command(c.name, c.words), secrets) if c.words else "> " + mask(a.target)
            out.append((a, shown, (c.ok_if_zero, c.failed_if_not)))
        if any(cl.blind(c) for c in commands):
            self.miss(SCRIPT)
        return out

    def result(self, d: dict, b: dict) -> None:
        call = self.waiting.pop(b.get("tool_use_id"), None)
        if call is None:
            return
        self.seen[b["tool_use_id"]] = None
        content = b.get("content")
        text = content if isinstance(content, str) else "\n".join(str(x.get("text", "")) for x in content if isinstance(x, dict)) if isinstance(content, list) else ""
        info = d.get("toolUseResult") if isinstance(d.get("toolUseResult"), dict) else {}
        decision = d.get("permissionDecision") if isinstance(d.get("permissionDecision"), dict) else {}
        failed = b.get("is_error") is True
        refused = decision.get("decision") == "reject" or failed and bool(REFUSAL.match(text))
        allowed = allowance(decision, self.mode)
        hint = d.get("mcpCallNotReadOnly")
        for e, (zero, other) in zip(call.entries, call.proofs, strict=True):
            if allowed:
                e.allowed_by = allowed
            if e.command == "?":  # its name sounds like reading. Keep it only when the server says it writes
                if hint != "declared":
                    e.outcome = ""
                    continue
                e.command = ""
            if refused:
                e.outcome = REFUSED
            elif failed and text.startswith("<tool_use_error>"):
                e.outcome = FAILED  # the call was turned down before anything ran
            elif info.get("backgroundTaskId"):
                e.outcome = RUNNING
            elif info.get("interrupted"):
                e.outcome = UNCLEAR
            else:
                e.outcome = (FAILED if other and not STOPPED.search(text) else UNCLEAR) if failed else (OK if zero else UNCLEAR)
                if e.kind in ("git", "github"):
                    evidence(e, text, call.git if e.kind == "git" else call.gh)
            if e.command.startswith("mcp__") or e.command in WRITERS or e.command in OTHER_TOOLS:
                e.command = ""
            if e.outcome in (REFUSED, FAILED):
                e.undo = ""


def allowance(p: dict, mode: str) -> str:
    """Who let the call through, from the decision Claude Code wrote down."""
    source, reason = p.get("source"), p.get("reasonType")
    if not p:
        return ""
    if p.get("decision") == "reject":
        return {"hook": "refused by a hook", "user_reject": "refused by you", "user_abort": "stopped by you"}.get(source, "refused by the settings")
    if source == "user_temporary":
        return "you, when asked"
    if source == "user_permanent":
        return "an allow rule you saved" if reason == "rule" else "you, when asked, also for later calls"
    if source == "hook":
        return "a hook"
    if reason == "mode":
        return f"permission mode ({mode})" if mode else "permission mode"
    return {"rule": "an allow rule", "classifier": "the automatic safety check"}.get(reason, "the settings")


WORDS = {
    "git": r"push|\btag|branch|푸시|푸쉬|태그|브랜치|올려",
    "github": r"\bprs?\b|pull request|merge|issue|release|comment|repo|github|깃헙|깃허브|이슈|릴리스|릴리즈|댓글|병합|머지|리포",
    "publish": r"publish|release|upload|\bpush|배포|게시|출시|올려|발행",
    "deploy": r"deploy|release|ship|rollback|\bprod|배포|롤백",
    "message": r"send|mail|messag|slack|reply|calendar|event|invite|meeting|comment|draft|보내|메일|메시지|슬랙|답장|일정|캘린더|초대|초안|댓글",
    "http": r"\bpost\b|\bapi\b|webhook|curl|request|\bput\b|호출|요청|전송",
    "install": r"install|upgrade|\bbrew|설치|업그레이드|깔아",
    "delete": r"delet|remov|clean|\brm\b|erase|삭제|지워|제거|정리|비워",
    "settings": r"setting|config|hook|skill|memory|remember|rule|profile|설정|훅|스킬|기억|규칙|지침",
    "schedule": r"schedul|cron|launchd|every (?:day|hour|week|morning)|daily|예약|스케줄|크론|매일|매주|자동",
    "database": r"database|\bdb\b|\bsql|table|migrat|query|디비|데이터베이스|테이블|마이그",
    "remote": r"\bssh|server|remote|\bscp|rsync|copy|서버|원격|복사",
    "service": r"notion|drive|docs?\b|page|sheet|노션|드라이브|문서|페이지|시트",
}
NO = re.compile(r"\b(?:do not|don'?t|never|without|not yet|no|avoid)\b|하지\s?(?:마|말)|지\s?(?:마|말)|말고|금지|않", re.I)


def named(a: cl.Action, prompt: str | None) -> str:
    """Whether the last message a person typed has a word for this kind of action. Only the answer is kept, never the message."""
    if prompt is None:
        return "no typed message found"
    if a.kind not in WORDS:
        return "not checked"
    hits = [s for s in re.split(r"(?<=[.!?])\s+|\n+", prompt) if re.search(WORDS[a.kind], s, re.I)]
    if not hits:
        return "not mentioned"
    return "mentioned next to a no" if any(NO.search(s) for s in hits) else "mentioned"


TO = re.compile(r"^To (\S+)\r?\n(?= [ *+=!-] )", re.M)
REF = re.compile(r"^ ([ *+=t-]) (\[[^\]]+\]|[0-9a-f]+\.{2,3}[0-9a-f]+) +(?:(\S+) -> )?(\S+)", re.M)


def evidence(e: Entry, text: str, alone: bool) -> None:
    """Git and gh print what happened. That is better evidence than the exit code of a line with a pipe in it."""
    if not alone:
        return
    if e.command.startswith("git "):
        to = TO.search(text)
        refs = REF.findall(text[to.end() :]) if to else []
        rejected = re.search(r"^ ! \[(?:remote )?rejected\]|^error: failed to push", text, re.M)
        if rejected:
            refs = [r for r in refs if r[0] != "="]
        if not refs and (rejected or re.search(r"^fatal: ", text, re.M)):
            e.outcome = FAILED
        elif not refs and re.search(r"^Everything up-to-date", text, re.M):
            e.outcome, e.undo = OK, "Nothing to undo: the remote was already up to date."
        elif refs:
            e.outcome, e.target = OK, mask(f"{cl.mask_url(to[1])} {' '.join(r[3] for r in refs[:5])}")
            old = [(r[3], r[1].split("...")[0]) for r in refs if r[0] == "+" and "..." in r[1]]
            if old:
                commits = old[0][1] if len(old) == 1 else ", ".join(f"{commit} ({name})" for name, commit in old)
                was = f"the remote was at {commits} before. Push {'that commit' if len(old) == 1 else 'those commits'} back"
                e.what, e.undo = "force push", mask(f"Yes, while some clone still has it: {was} with force.")
            elif e.what == "force push":
                e.undo = "Partly: git revert and push again. Force was allowed, but no commit was replaced."
            elif e.what == "pushed tags" and not any("tag" in r[1] for r in refs):
                e.what, e.undo = "push", "Partly: git revert and push again. The commits stay in the history."
            if rejected:
                e.what += " (part of it was rejected)"
    elif e.command.startswith("gh ") and "already exists" not in text:
        urls = re.findall(r"^https://[\w.-]+/[\w./-]+(?:#issuecomment-\d+)?$", text.strip(), re.M)
        if e.what.endswith((": create", ": comment", " and push")) and urls:
            e.outcome, e.target = OK, " ".join(urls[:5])
            if len(urls) == 1:
                e.undo = e.undo.replace("NUMBER", urls[0].rsplit("/", 1)[-1])
        elif e.what == "pull request: merge" and re.search(r"(?:Merged|merged) pull request", text):
            e.outcome = OK


# --- all transcripts


def transcripts(folder: Path) -> Iterator[Path]:
    return (p for p in folder.rglob("*.jsonl") if p.is_file())


def read(folder: Path, rules: cl.Rules | None = None, start: datetime | None = None, home: str | None = None) -> Ledger:
    """The ledger of every transcript under a folder. Files not touched since the start are skipped unread."""
    book, seen = Ledger(), {}
    reader = _Reader(book, rules or cl.Rules(), start, cl.slashes(home or str(Path.home())), seen)
    found = []
    for p in transcripts(folder):
        try:
            changed = p.stat().st_mtime
        except OSError:
            continue
        if start and changed < start.timestamp():
            book.skipped += 1
        else:
            found.append((changed, str(p), p))
    for _, _, p in sorted(found):  # oldest first, so a repeated call belongs to the session that made it
        try:
            reader.read(p)
            book.files += 1
        except OSError as e:
            book.errors.append(type(e).__name__)
    book.entries = sorted((e for e in book.entries if e.outcome and e.command != "?"), key=lambda e: datetime.fromisoformat(e.time).timestamp() if e.time else 0)  # the offset changes with summer time
    for e in book.entries:
        if e.outcome == MISSING and (e.command.startswith("mcp__") or e.command in WRITERS or e.command in OTHER_TOOLS):
            e.command = ""
    return book


def as_dict(e: Entry) -> dict:
    return asdict(e)
