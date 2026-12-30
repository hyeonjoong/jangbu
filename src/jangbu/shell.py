"""Read a shell line the way a shell would: which commands does it run, with which words, and what does the exit code say about each."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import count

SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
# Words that run the command after them, with the options of theirs that take a value.
WRAPPERS: dict[str, set[str]] = {
    "sudo": {"-u", "-g", "-C", "-p", "-h"}, "doas": {"-u"}, "env": {"-u", "-C"}, "command": set(), "builtin": set(), "exec": {"-a"}, "nohup": set(),
    "time": {"-f", "-o"}, "nice": {"-n"}, "xargs": {"-n", "-P", "-I", "-L", "-d", "-s", "-a", "-E"}, "timeout": {"-s", "-k"}, "gtimeout": {"-s", "-k"},
    "stdbuf": {"-i", "-o", "-e"}, "setsid": set(), "caffeinate": {"-t", "-w"}, "watch": {"-n"}, "arch": set(), "npx": {"-p", "--package"}, "bunx": set(),
    "sshpass": {"-p", "-f", "-P"}, "uvx": {"--from", "--with", "-p", "--python"},
}
OPENERS = {"if", "while", "until", "for", "select", "case"}
SCOPES = count(1)
CLOSERS = {"fi", "done", "esac"}
FILLERS = {"then", "else", "elif", "do"}
ASSIGN = re.compile(r"([A-Za-z_]\w*)\+?=")
NAME = re.compile(r"[A-Za-z_]\w*")
OPERATORS = ("&&", "||", "|&", ";;", ";", "|", "&", "\n")
REDIRECT = re.compile(r"(?:\d*|&)(<<<|<<-|<<|>>|>\||>&|<&|&>>|&>|<>|>|<)")


class ShellError(ValueError):
    """The line cannot be read as shell."""


@dataclass
class Command:
    words: list[str]
    writes: list[str] = field(default_factory=list)  # files the command redirects into
    reads: list[str] = field(default_factory=list)  # files it is fed with <
    stdin: str = ""  # here-document or here-string
    before: str = ""  # operator in front of it
    after: str = ""  # operator behind it
    loose: bool = False  # inside if, for, a function and so on: it may not have run
    sudo: bool = False
    scope: tuple[int, ...] = ()  # the ( ), $( ) and bash -c around it: a cd in there ends with it
    piped_from: Command | None = None
    ok_if_zero: bool = False  # exit code 0 of the line proves this command worked
    failed_if_not: bool = False  # any other exit code proves it failed

    @property
    def name(self) -> str:
        return re.split(r"[/\\]", self.words[0])[-1].removesuffix(".exe") if self.words else ""


class _Reader:
    def __init__(self, text: str, env: dict[str, str], depth: int):
        self.t, self.i, self.env, self.depth = text, 0, env, depth
        self.nested: list[Command] = []  # commands from $( ), backticks and <( )
        self.docs: list[tuple[Command, str, bool, bool]] = []

    def commands(self, close: str = "") -> list[Command]:
        t, out, stack, subs = self.t, [], [], []
        now, before, pattern = Command([]), "", []  # pattern: for each open case, whether a pattern comes next

        def finish() -> None:
            nonlocal now, before
            if now.words or now.writes:
                now.before, before = before, ""
                now.scope = tuple(subs)
                now.loose = any(s not in ("{", "(") for s in stack) or now.loose
                if now.before in ("|", "|&") and out:
                    now.piped_from = out[-1]
                out.append(now)
            now = Command([])

        while True:
            while self.i < len(t) and (t[self.i] in " \t\r" or t.startswith("\\\n", self.i)):
                self.i += 2 if t[self.i] == "\\" else 1
            if self.i >= len(t):
                if close:
                    raise ShellError("a $( or ( is not closed")
                break
            c = t[self.i]
            if c == "#":
                while self.i < len(t) and t[self.i] != "\n":
                    self.i += 1
                continue
            if c == ")":
                self.i += 1
                if pattern and pattern[-1]:
                    now, pattern[-1] = Command([]), False
                    continue
                if "(" in stack:
                    finish()
                    while stack.pop() != "(":
                        pass
                    subs.pop()
                    continue
                if close == ")":
                    finish()
                    return out
                if stack and stack[-1] == "f(":
                    stack.pop()
                    continue
                raise ShellError("a ) without its (")
            if c == "(":
                if t.startswith("((", self.i) and not now.words:
                    end = t.find("))", self.i)
                    if end < 0:
                        raise ShellError("a (( is not closed")
                    self.i = end + 2
                    continue
                self.i += 1
                if len(now.words) == 1:  # name() is a function definition
                    now = Command([])
                    stack += ["function", "f("]
                elif not (pattern and pattern[-1]):
                    stack.append("(")
                    subs.append(next(SCOPES))
                continue
            m = REDIRECT.match(t, self.i)
            if m and t[self.i : self.i + 2] not in ("<(", ">(") and not (m[1] in ("<", ">") and t[m.end() : m.end() + 1] == "("):
                self.redirect(m, now)
                continue
            op = next((o for o in OPERATORS if t.startswith(o, self.i)), None)
            if op:
                self.i += len(op)
                finish()
                if out and not out[-1].after:
                    out[-1].after = ";" if op in ("\n", ";;") else op
                if op not in ("\n", ";;", ";"):
                    before = op
                elif not before:
                    before = ";" if out else ""
                if op == ";;" and pattern:
                    pattern[-1] = True
                if op == "\n":
                    self.here_docs()
                continue
            plain = self.i
            pieces = self.word()
            raw = t[plain : self.i]
            if not now.words and raw in OPENERS:
                stack.append(raw)
                if raw == "case":
                    pattern.append(True)
                if raw in ("for", "select", "case"):
                    self.skip_header(raw)
                continue
            if not now.words and (raw in FILLERS or raw in ("!", "{", "}", "function") or raw in CLOSERS):
                if raw == "!":
                    now.loose = True
                elif raw == "{":
                    stack.append("{")
                elif raw == "}":
                    while stack and stack.pop() != "{":
                        pass
                    if stack and stack[-1] == "function":
                        stack.pop()
                elif raw == "function":
                    self.word_after_blank()
                    stack.append("function")
                    if re.match(r"\s*\(\s*\)", t[self.i :]):
                        self.i = t.index(")", self.i) + 1
                elif raw in CLOSERS:
                    if raw == "esac" and pattern:
                        pattern.pop()
                    while stack and stack.pop() not in OPENERS:
                        pass
                continue
            now.words += pieces
            first = len(now.words) == len(pieces) or now.words[0] in ("export", "local", "readonly", "declare", "typeset")
            if first and pieces and (a := ASSIGN.match(raw)):
                self.env[a[1]] = pieces[0][a.end() :]
        finish()
        self.here_docs()
        return out

    def skip_header(self, kind: str) -> None:
        """Pass over `x in a b c` of a for loop, or `word in` of a case."""
        while self.i < len(self.t) and self.t[self.i] not in ";\n":
            if self.t[self.i] in " \t\r":
                self.i += 1
                continue
            if self.t[self.i] in "()&|<>":
                self.i += 1
                continue
            start = self.i
            self.word()
            if kind == "case" and self.t[start : self.i] == "in":
                return
            if self.i == start:
                raise ShellError(f"a {kind} cannot be read")

    def word_after_blank(self) -> list[str]:
        while self.i < len(self.t) and self.t[self.i] in " \t":
            self.i += 1
        return self.word()

    def redirect(self, m: re.Match, now: Command) -> None:
        self.i = m.end()
        op = m[1]
        start = self.i
        while start < len(self.t) and self.t[start] in " \t":
            start += 1
        target = " ".join(self.word_after_blank())
        if op in ("<<", "<<-"):
            raw = self.t[start : self.i]
            self.docs.append((now, re.sub(r"['\"\\]", "", raw), raw != re.sub(r"['\"\\]", "", raw), op == "<<-"))
        elif op == "<<<":
            now.stdin += target
        elif op == "<":
            now.reads.append(target)
        elif ">" in op and not re.fullmatch(r"\d+|-|/dev/(null|stdout|stderr|tty)", target):
            now.writes.append(target)

    def here_docs(self) -> None:
        for cmd, end, quoted, dash in self.docs:
            body = []
            while self.i < len(self.t):
                stop = self.t.find("\n", self.i)
                stop = len(self.t) if stop < 0 else stop
                line = self.t[self.i : stop]
                # Inside $( ) people close the bracket on the last line: EOF)
                if (line.lstrip("\t") if dash else line) == end:
                    self.i = stop + 1
                    break
                if line.startswith(end + ")"):
                    self.i += len(end)
                    break
                body.append(line)
                self.i = stop + 1
            self.i = min(self.i, len(self.t))
            text = "\n".join(body)
            cmd.stdin += text
            if not quoted:
                r = _Reader(text, self.env, self.depth + 1)
                while r.i < len(r.t):
                    r.quoted_piece('"', stop_at_quote=False)
                self.nested += r.nested
        self.docs = []

    def inner(self, close: str) -> str:
        """Read $( ) or <( ), remember its commands, and return the text in place of the output."""
        if self.depth > 8:
            raise ShellError("nested too deeply")
        start = self.i
        sub = _Reader(self.t, dict(self.env), self.depth + 1)
        sub.i = self.i
        found = sub.commands(close)
        self.i = sub.i
        inside = next(SCOPES)
        for c in found:
            c.loose, c.scope = True, (inside, *c.scope)
        self.nested += found + sub.nested
        if len(found) == 1 and found[0].name == "mktemp":
            return "/tmp/from-mktemp"
        return "$(" + re.sub(r"\s+", " ", self.t[start : self.i - 1])[:40] + ")"

    def dollar(self) -> tuple[str, bool]:
        """What follows a $ sign. Returns text and whether it came from a known variable."""
        t = self.t
        if t.startswith("$((", self.i):
            end = t.find("))", self.i)
            if end < 0:
                raise ShellError("a $(( is not closed")
            self.i = end + 2
            return "0", False
        if t.startswith("$(", self.i):
            self.i += 2
            return self.inner(")"), False
        if t.startswith("${", self.i):
            depth, j = 1, self.i + 2
            while j < len(t) and depth:
                depth += {"{": 1, "}": -1}.get(t[j], 0)
                j += 1
            text, self.i = t[self.i : j], j
            key = text[2:-1]
            return (self.env[key], True) if key in self.env else (text, False)
        m = NAME.match(t, self.i + 1)
        if m:
            self.i = m.end()
            return (self.env[m[0]], True) if m[0] in self.env else ("$" + m[0], False)
        self.i += 1
        return "$", False

    def backtick(self) -> str:
        end = self.t.find("`", self.i + 1)
        if end < 0:
            raise ShellError("a backtick is not closed")
        text = self.t[self.i + 1 : end]
        if self.depth > 7:
            raise ShellError("nested too deeply")
        r = _Reader(text, dict(self.env), self.depth + 1)
        found = [*r.commands(), *r.nested]  # parse() looks into bash -c for all of them later, once
        inside = next(SCOPES)
        for c in found:
            c.loose, c.scope = True, (inside, *c.scope)
        self.nested += found
        self.i = end + 1
        return "$(" + text[:40] + ")"

    def quoted_piece(self, quote: str, stop_at_quote: bool = True) -> str:
        """Text inside double quotes, or a here-document body when stop_at_quote is off."""
        t, out = self.t, []
        while self.i < len(t):
            c = t[self.i]
            if c == quote and stop_at_quote:
                self.i += 1
                return "".join(out)
            if c == "\\" and self.i + 1 < len(t):
                n = t[self.i + 1]
                out.append("" if n == "\n" else n if n in '$`"\\' else "\\" + n)
                self.i += 2
            elif c == "$":
                out.append(self.dollar()[0])
            elif c == "`":
                out.append(self.backtick())
            else:
                out.append(c)
                self.i += 1
        if stop_at_quote:
            raise ShellError("a quote is not closed")
        return "".join(out)

    def word(self) -> list[str]:
        """One word. An unquoted variable that holds several words gives several."""
        t, parts, now, start = self.t, [], "", self.i
        while self.i < len(t):
            c = t[self.i]
            if c in " \t\r\n;&|":
                break
            if c in "<>":
                if t[self.i + 1 : self.i + 2] == "(" and self.i == start:
                    self.i += 2
                    now += self.inner(")")
                    continue
                break
            if c in "()":
                # arrays such as a=(b c) and patterns such as @(a|b)
                if c == "(" and now and now[-1] in "=@+?*!":
                    end = t.find(")", self.i)
                    if end < 0:
                        raise ShellError("a ( is not closed")
                    now += t[self.i : end + 1]
                    self.i = end + 1
                    continue
                break
            if c == "\\":
                now += "" if t.startswith("\\\n", self.i) else t[self.i + 1 : self.i + 2]
                self.i += 2
            elif c == "'":
                end = t.find("'", self.i + 1)
                if end < 0:
                    raise ShellError("a quote is not closed")
                now += t[self.i + 1 : end]
                self.i = end + 1
            elif c == '"':
                self.i += 1
                now += self.quoted_piece('"')
            elif t.startswith("$'", self.i):
                m = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.S).match(t, self.i)
                if not m:
                    raise ShellError("a quote is not closed")
                now += re.sub(r"\\(.)", lambda x: {"n": "\n", "t": "\t"}.get(x[1], x[1]), m[1])
                self.i = m.end()
            elif c == "$":
                value, known = self.dollar()
                if known and " " in value.strip() and not ASSIGN.match(t, start):
                    first, *rest = (now + value).split()
                    parts += [first, *rest[:-1]]
                    now = rest[-1] if rest else ""
                else:
                    now += value
            elif c == "`":
                now += self.backtick()
            else:
                now += c
                self.i += 1
        return [*parts, now]


def unwrap(c: Command) -> Command | None:
    """Drop VAR=x, sudo, env, timeout and the like from the front."""
    w, fetched = c.words, False
    while w:
        if ASSIGN.match(w[0]):
            w = w[1:]
            continue
        name = re.split(r"[/\\]", w[0])[-1]
        pair = (name, w[1] if len(w) > 1 else "")
        if pair in (("uv", "run"), ("poetry", "run"), ("pnpm", "dlx"), ("pnpm", "exec"), ("npm", "exec"), ("pipx", "run"), ("bundle", "exec"), ("yarn", "dlx")):
            values, i = {"--with", "--from", "--python", "-p", "--package", "--extra", "--group", "--project", "--directory"}, 2
        elif name in WRAPPERS and len(w) > 1:
            if name == "command" and w[1] in ("-v", "-V"):
                return None
            values, i = WRAPPERS[name], 1
        else:
            break
        c.sudo |= name in ("sudo", "doas")
        fetched |= name in ("npx", "bunx", "uvx", "pnpm", "pipx", "yarn", "npm")
        while i < len(w) and (w[i].startswith("-") or (name == "env" and ASSIGN.match(w[i]))):
            i += 2 if w[i] in values else 1
        if name in ("timeout", "gtimeout"):
            i += 1
        w = w[i:]
    c.words = w
    if w and fetched:  # npx tool@latest
        c.words = [re.sub(r"(?<=.)@[\w.^~-]+$", "", w[0]), *w[1:]]
    return c if w or c.writes else None


def parse(text: str, env: dict[str, str] | None = None, depth: int = 0) -> list[Command]:
    """Every simple command in the text, including those inside bash -c, eval, $( ) and find -exec. Raises ShellError when it cannot be read."""
    if depth > 8:
        raise ShellError("nested too deeply")
    env = {"HOME": "~"} if env is None else env
    r = _Reader(text.replace("\r\n", "\n"), env, depth)
    top = r.commands()
    _stop_at_errors(top)
    _judge(top)
    for c in r.nested:
        c.ok_if_zero = c.failed_if_not = False
    out: list[Command] = []
    for c in [*top, *r.nested]:
        u = unwrap(c)
        if u is None:
            continue
        out.append(u)
        script = _script(u)
        if script is not None:
            inside = () if u.name == "eval" else (next(SCOPES),)
            for x in parse(script, dict(env), depth + 1):
                x.scope = (*u.scope, *inside, *x.scope)
                x.ok_if_zero &= u.ok_if_zero
                x.failed_if_not &= u.failed_if_not
                x.sudo |= u.sudo
                out.append(x)
        if u.name == "find":
            for i, w in enumerate(u.words):
                if w in ("-exec", "-execdir", "-ok"):
                    end = next((j for j in range(i, len(u.words)) if u.words[j] in (";", "+")), len(u.words))
                    x = unwrap(Command(u.words[i + 1 : end], loose=True, scope=u.scope))
                    if x:
                        out.append(x)
    return out


def _script(c: Command) -> str | None:
    """The shell text a command runs, when it is on the line itself."""
    if c.name == "eval":
        return " ".join(c.words[1:])
    if c.name in SHELLS:
        for i, w in enumerate(c.words[1:], 1):
            if re.fullmatch(r"-[a-z]*c", w):
                return c.words[i + 1] if i + 1 < len(c.words) else None
            if not w.startswith("-"):
                return None
        return c.stdin or None
    return None


def _stop_at_errors(line: list[Command]) -> None:
    """Between set -e and set +e a line only goes on after success, so ; means the same as &&. Not after a && b: there a may fail."""
    on = listed = False
    before = [c.before for c in line]
    for i, c in enumerate(line):
        listed = before[i] in ("&&", "||") or listed and before[i] in ("|", "|&")
        if c.words[:1] == ["set"]:
            on = any(re.fullmatch(r"-[a-z]*e[a-z]*", w) for w in c.words[1:]) or on and not any(re.fullmatch(r"\+[a-z]*e[a-z]*", w) for w in c.words[1:])
        if on and not listed and c.after == ";":
            c.after = "&&"
            if i + 1 < len(line) and before[i + 1] == ";":
                line[i + 1].before = "&&"


def _judge(line: list[Command]) -> None:
    """Work out for each command what a zero or non-zero exit code of the whole line proves about it."""
    good, chained = True, [True] * len(line)  # chained: from here on only && and pipes
    for i in range(len(line) - 2, -1, -1):
        good = chained[i] = good and line[i].after in ("&&", "|", "|&")
    for i, c in enumerate(line):
        head, last = i, i == len(line) - 1
        while head and line[head].before in ("|", "|&"):
            head -= 1
        if c.loose or line[head].before == "||" or line[-1].after == "&":
            continue
        c.ok_if_zero = last or c.after == "&&" and chained[i]
        c.failed_if_not = last and line[head].before in ("", ";")
