"""Hide secrets before anything is shown or saved."""

from __future__ import annotations

import re
import shlex

HIDDEN = "[hidden]"
SECRET_WORD = r"[\w.-]{0,80}(?:token|secret|passw(?:or)?d|passwd|(?<![a-z])pass(?![a-z])|pwd|passphrase|api[_-]?key|access[_-]?key|private[_-]?key|auth|credential|cookie|session[_-]?key|signature)[\w.-]{0,80}"  # the lengths are bounded, or a long word takes forever
# Options whose value is a secret, whatever the program.
ALWAYS_HIDDEN = {"--from-literal", "--build-arg", "--value", "--set", "--header", "--secret-string", "--string-value", "--otp"}
SECRET_OPTION = re.compile(rf"(?i)--?{SECRET_WORD}")
SQL_PROGRAMS = {"psql", "mysql", "mariadb", "sqlite3", "duckdb", "bq", "sqlcmd", "clickhouse-client"}
HTTP_PROGRAMS = {"curl", "wget", "http", "https", "xh"}
# Programs that take paths, branches and package names. For all others an option value is shown only when the option is known to be harmless.
PLAIN = {
    "git", "rm", "rmdir", "unlink", "shred", "trash", "del", "find", "cp", "mv", "ln", "install", "touch", "chmod", "chown", "tee", "truncate", "vim", "nano", "ed", "brew", "crontab", "launchctl", "systemctl",
    "scp", "rsync", "ssh", "sftp", "pip", "pip3", "apt", "apt-get", "dnf", "yum", "apk", "go", "code", "mas", "pmset", "spctl", "chsh", "cd", "pushd",
}
FLAGS = {
    "-f", "--force", "-y", "--yes", "-g", "--global", "-q", "--quiet", "-v", "--verbose", "--prod", "--push", "--fill", "--draft", "--web", "--squash", "--merge", "--rebase", "--auto", "--admin", "--delete-branch",
    "--public", "--private", "--internal", "--clone", "--latest", "--prerelease", "--generate-notes", "--install", "--wait", "--atomic", "--all", "--recursive", "--delete", "--upgrade", "--no-verify",
    "--provenance", "--skip-existing", "--allow-dirty", "--remote", "--linked", "--save-dev", "-auto-approve", "--auto-approve", "-bool", "-int", "-float", "--silent", "--location", "--fail",
}
HTTP_FLAGS = {"-s", "-S", "-L", "-k", "-i", "-sS", "-fsSL", "-sSL", "-sL", "-fsS"}
SHOWN = {  # options with a value that is a name, a place or a method
    "-R", "--repo", "-B", "--base", "--head", "--title", "--tag", "--access", "--registry", "-n", "--namespace", "--context", "--kubeconfig", "-X", "--request", "--method", "-o", "--output", "--project", "--region", "--profile",
    "--cwd", "--scope", "--target", "--label", "--add-label", "--reviewer", "--assignee", "--milestone", "--ref", "--name", "--function-name", "--bucket", "--key", "--table-name", "--stack-name", "--source", "--prefix", "--transport",
    "--index-url", "--repository", "--site", "--dir", "--visibility", "--url", "--host", "--dbname", "--username", "--file", "--filename", "--repo-type", "--max-time", "--retry", "-m", "--from", "--timeout", "--platform", "--version",
}
SHOWN_FOR = {
    "gh": {"-t", "-l", "-r", "-a"}, "glab": {"-t", "-l", "-a"}, "docker": {"-t", "-f"}, "podman": {"-t"}, "kubectl": {"-f", "-l"}, "helm": {"-f"}, "aws": {"--secret-id"},
    **dict.fromkeys(SQL_PROGRAMS, {"-c", "-e", "-q", "-Q", "-h", "-d", "-U", "-u", "-f", "-s", "--command", "--execute", "--query"}),
}
HIDDEN_FOR = {"gh": {"-n", "-m"}, "glab": {"-m", "-v"}, "mail": {"-s"}, "mutt": {"-s"}, "wget": {"-o"}, "netlify": {"-s"}, "gem": {"-k"}}
# Letters that are a plain switch for these gh commands, and take a value elsewhere.
GH_SWITCHES = {
    ("pr", "create"): {"-d"}, ("pr", "merge"): {"-d", "-m", "-r"}, ("pr", "review"): {"-a", "-c", "-r", "--comment"}, ("release", "create"): {"-d", "-p"}, ("repo", "create"): {"-c"},
}
# Subcommands that take a name and then a value: only the name is shown.
SETS_VALUE = re.compile(r"(?:config|variable|variables|secret|secrets|env|key) (?:set|put)|env:set|config:set|mcp add-json|bq insert")
PASSWORD_P = {"mysql", "mysqldump", "mariadb", "docker", "podman", "helm", "twine", "poetry", "uv", "vsce", "supabase"}
PATTERNS = [
    (re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----.*?(?:-----END [^-]*-----|\Z)", re.S), HIDDEN),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_|glpat-|sk-|sk_live_|sk_test_|rk_live_|pk_live_|whsec_|xox[a-z]-|xapp-|npm_|hf_|pypi-|dop_v1_|shpat_|SG\.|AIza|ya29\.|AKIA|ASIA)[\w./+=-]{6,}"), HIDDEN),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+(?:\.[\w-]*)?"), HIDDEN),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{6,}"), r"\1 " + HIDDEN),
    (re.compile(r"(?<=://)[^/\s@'\"]+@"), HIDDEN + "@"),
    (re.compile(r"(?<![\w/@:])[^\s/@:'\"=]{1,99}:[^\s/@'\"]{1,999}@(?!sha256:)(?=[\w\[])"), HIDDEN + "@"),  # name:password@host without a scheme
    (re.compile(r"(hooks\.slack\.com/(?:services|workflows|triggers)|discord(?:app)?\.com/api/webhooks)/[^\s'\"]+"), r"\1/" + HIDDEN),
    (re.compile(r"(api\.telegram\.org/(?:file/)?bot)[^/\s'\"]+"), r"\1" + HIDDEN),
    (re.compile(rf"(?i)([\"']?\b{SECRET_WORD}[\"']?\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s&,;}}\"']+)"), r"\1" + HIDDEN),
    (re.compile(rf"(?i)(--{SECRET_WORD}\s+)(\"[^\"]*\"|'[^']*'|[^\s\"']+)"), r"\1" + HIDDEN),
    (re.compile(r"\b(?=[A-Za-z0-9_-]{32})(?=[A-Za-z0-9_-]{0,99}[a-z])(?=[A-Za-z0-9_-]{0,99}[A-Z])(?=[A-Za-z0-9_-]{0,99}\d)[A-Za-z0-9_-]{32,}\b"), HIDDEN),
]


HOOK = re.compile(r"(?i)(://[^/]+/(?:[^/]+/){0,6}?(?:\w{0,12}webhooks?\w{0,3}|hooks|trigger)/).+")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]+")


def visible(text: str) -> str:
    """Without control characters, which could change what a terminal shows."""
    return CONTROL.sub(" ", text)


def mask(text: str) -> str:
    for pattern, new in PATTERNS:
        text = pattern.sub(new, text)
    return visible(text)


def mask_url(url: str) -> str:
    """Scheme, host and path only. The address of a web hook is a secret itself."""
    return HOOK.sub(rf"\1{HIDDEN}", mask(re.split(r"[?#]", url, maxsplit=1)[0]))


def assigned(text: str) -> list[str]:
    """Values given to variables with a secret name. They may be used again on the same line under no name at all."""
    found = re.findall(rf"(?i)\b{SECRET_WORD}=(\"[^\"$]{{4,}}\"|'[^']{{4,}}'|[^\s;&|\"'$]{{4,}})", text)
    return sorted({v.strip("\"'") for v in found}, key=len, reverse=True)


def drop(text: str, values: list[str]) -> str:
    for v in values:
        text = text.replace(v, HIDDEN)
    return text


def _long(w: str) -> str:
    return f"[{len(w)} characters]"


def hide(name: str, words: list[str]) -> list[str]:
    """The words of a command, with everything that may be a secret, a message or a request body replaced. What is not known to be harmless is hidden."""
    if name in ("echo", "printf"):
        return [words[0], *([_long(" ".join(words[1:]))] if words[1:] else [])]
    if name in ("sed", "gsed", "perl"):
        return [w if i in (0, len(words) - 1) or w.startswith("-") and len(w) < 5 else HIDDEN for i, w in enumerate(words)]
    if name == "ssh":  # what runs over there may hold anything
        host = next((i for i, w in enumerate(words) if i and not w.startswith("-") and not re.fullmatch(r"-[piolFJLRDWbcEmSw]", words[i - 1])), len(words))
        rest = " ".join(words[host + 1 :])
        return [*(HIDDEN if re.search(r"\s", w) else w for w in words[: host + 1]), *([_long(rest)] if rest else [])]
    strict = name not in PLAIN
    module = name == "py" or name.startswith("python")
    shown = (SHOWN | SHOWN_FOR.get(name, set())) - HIDDEN_FOR.get(name, set())
    flags = (FLAGS | (HTTP_FLAGS if name in HTTP_PROGRAMS else set())) - HIDDEN_FOR.get(name, set())
    if name == "gh":
        flags |= GH_SWITCHES.get(tuple(words[1:3]), set())
    out, before, plain, value_at = [words[0]] if words else [], "", 0, None
    for i, w in enumerate(words[1:], 1):
        option, eq, value = w.partition("=")
        after, before = before, ""  # the option in front of this word, when it may own it
        if w == "--":
            out.append(w)
            continue
        if w.startswith("-") and len(w) > 1 and not re.fullmatch(r"-[\d.]+", w):
            secret = option in ALWAYS_HIDDEN or bool(SECRET_OPTION.fullmatch(option)) or name == "git" and option == "-c"
            if eq:
                keep = not secret and (not strict or option in shown)
                out.append(f"{option}={mask_url(value) if '://' in value else value}" if keep else f"{option}={HIDDEN}")
            elif strict and (name in PASSWORD_P and re.match(r"-p.", w) or name in ("curl", "wget") and re.match(r"-[a-zA-Z]*[dFuHbUEx].", w) and not w.startswith("--") and w not in flags):
                m = re.match(r"-[a-zA-Z]*?[dFuHbUExp]", w)
                out.append(m[0] + HIDDEN)
            elif strict and not w.startswith("--") and len(w) > 4 and not re.fullmatch(r"-(?:set|get)?[a-z]+(?:-[a-z]+)*", w) or strict and re.match(r"-[tp][^-]{4,}", w):
                out.append(w[:2] + HIDDEN)
            else:
                out.append(w)
                before = w if secret else "" if not strict or w in flags or module else w
                if name in ("curl", "wget") and re.fullmatch(r"-[a-zA-Z]+[dFuHb]", w):
                    before = w[-2:]
            continue
        if name == "schtasks" and w.startswith("/"):
            before = w if w.lower() in ("/rp", "/p", "/tr") else ""
            out.append(w)
            continue
        plain += 1
        joined = f"{name} {words[i - 1]} {w}"
        if after and after not in shown:
            out.append(HIDDEN)
        elif value_at is not None and plain > value_at and not re.fullmatch(r"true|false|-?[\d.]+", w):
            out.append(f"{option}={HIDDEN}" if eq and re.fullmatch(r"[\w.:/-]+", option) else HIDDEN)
        elif name in HTTP_PROGRAMS and not after:
            field = re.match(r"([\w.-]+)(:=|==|=@|=|:(?!//|\d+(?:/|$)))", w) if name not in ("curl", "wget") else None
            out.append(field[0] + HIDDEN if field else mask_url(w))
        elif "://" in w and not re.search(r"\s", w) and name not in SQL_PROGRAMS:
            out.append(mask_url(w))
        elif name in SQL_PROGRAMS and re.search(r"\s", w):
            w = re.sub(r"'(?:[^']|'')*'|\"[^\"]*\"|\$(\w*)\$.*?\$\1\$", "?", w, flags=re.S)
            out.append(w if len(w) <= 120 else _long(w))
        elif strict and eq and name not in SQL_PROGRAMS and re.fullmatch(r"[\w.:/\[\]-]+", option):
            out.append(f"{option}={HIDDEN}")
        elif re.search(r"\s", w) and len(w) > 60 or len(w) > 1000:
            out.append(_long(w))
        elif strict and w.startswith("{"):
            out.append(HIDDEN)
        else:
            out.append(w)
        if value_at is None:
            if SETS_VALUE.search(joined) or w in ("env:set", "config:set"):
                value_at = plain + 1
            elif name == "defaults" and w in ("write", "import"):
                value_at = plain + 2
            elif name == "git" and w == "config":
                value_at = plain + 1
        if name == "networksetup" and plain == 1:
            value_at = 1
    return out


def clean_target(target: str, words: list[str], shown: list[str]) -> str:
    """Take out of a target every word that hide() took out of the command."""
    if len(words) == len(shown):
        for w, s in sorted(zip(words, shown, strict=True), key=lambda x: -len(x[0])):
            if w and w != s and (HIDDEN in s or "://" in w) and w not in shown:
                target = re.sub(rf"(?<!\S){re.escape(w)}(?!\S)", lambda _, s=s: s, target)
    return target


def show_command(name: str, words: list[str], limit: int = 200) -> str:
    """A command as one line, without secrets, message texts and request bodies."""
    text = " ".join(w if re.fullmatch(r"\[\d+ characters\]|[\w@%+=:,./~$^{}*?-]*\[hidden\][\w./:@-]*", w) else shlex.quote(w) for w in hide(name, words))
    text = mask(re.sub(r"\s+", " ", text))
    return text if len(text) <= limit else text[: limit - 3] + "..."
