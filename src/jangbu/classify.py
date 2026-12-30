"""Decide what a command, a file edit or an MCP tool call does to the world outside the project."""

from __future__ import annotations

import posixpath
import re
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import Path

from .mask import ALWAYS_HIDDEN, GH_SWITCHES, SECRET_OPTION, clean_target, hide, mask_url
from .shell import SHELLS, Command

KINDS = {
    "git": "pushes, force pushes, pushed tags, deleted remote branches", "github": "pull requests, issues, comments, releases, repositories, API writes",
    "publish": "packages, images and pages made public", "deploy": "deploys and changes to cloud resources", "message": "messages, mail, comments and calendar events",
    "service": "writes to other services through MCP", "http": "HTTP requests that send or delete data", "install": "programs installed for the whole user or machine",
    "delete": "files deleted outside the project", "settings": "system, shell and agent settings", "schedule": "cron, launchd and other scheduled jobs",
    "database": "database writes", "remote": "commands and copies to other machines", "unknown": "MCP tools the ledger cannot place",
}
GONE = "No, unless a backup has it."
SEEN = "Partly. It can be changed or deleted, but people may have been notified."


@dataclass
class Action:
    kind: str
    what: str
    target: str = ""
    undo: str = ""


@dataclass
class Place:
    """Where a command runs. Paths use / on every system."""

    home: str
    root: str
    cwd: str | None
    back: list[str | None] = field(default_factory=list)  # for popd

    def full(self, path: str) -> str | None:
        """The absolute path, or None when a variable or a substitution hides it."""
        path = slashes(path)
        if path == "~" or path.startswith("~/"):
            path = self.home + path[1:]
        if "$" in path:
            return None
        if not (path.startswith("/") or re.match(r"[A-Za-z]:/", path)):
            if self.cwd is None:
                return None
            path = slashes(self.cwd) + "/" + path
        return posixpath.normpath(path)

    def short(self, path: str) -> str:
        return "~" + path[len(self.home) :] if inside(path, self.home) else path


def slashes(path: str) -> str:
    if re.match(r"[A-Za-z]:\\", path):
        path = path.replace("\\", "/")
    m = re.match(r"/([a-zA-Z])/(?=Users/)", path)  # Git Bash on Windows
    return f"{m[1].upper()}:/{path[3:]}" if m else path


def inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def temporary(path: str) -> bool:
    return bool(re.match(r"/(?:private/)?(?:tmp|var/tmp|var/folders)/|/dev/|[A-Za-z]:/Users/[^/]+/AppData/Local/Temp/", path + "/"))


# --- command line helpers


def split(args: list[str], values: set[str] = frozenset()) -> tuple[list[str], dict[str, str]]:
    """Plain words, and options with their value ("" when there is none)."""
    words, options, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            return words + args[i + 1 :], options
        if a.startswith("-") and len(a) > 1:
            name, eq, value = a.partition("=")
            if (a in values or a in ALWAYS_HIDDEN or SECRET_OPTION.fullmatch(a)) and i + 1 < len(args):
                i += 1
                value = args[i]
            options[name] = value
        else:
            words.append(a)
        i += 1
    return words, options


def short(options: dict[str, str], letter: str) -> bool:
    return any(re.fullmatch(r"-[A-Za-z]+", o) and letter in o for o in options)


GIT_VALUES = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "-o", "--push-option", "--receive-pack", "--exec", "--repo"}


def git(c: Command, at: Place) -> list[Action]:
    args = c.words[1:]
    while args and args[0].startswith("-"):
        args = args[2:] if args[0] in GIT_VALUES else args[1:]
    if not args:
        return []
    words, o = split(args[1:], GIT_VALUES | {"-P", "--prefix"} if args[0] == "subtree" else GIT_VALUES)
    if args[0] == "send-email":
        return [Action("message", "sent patches by mail", o.get("--to", ""), "No.")] if "--dry-run" not in o else []
    if args[0] in ("subtree", "lfs") and words[:1] == ["push"]:
        return [Action("git", "push", " ".join(words[1:]), "Partly: git revert and push again. The commits stay in the history.")]
    if args[0] == "config" and ("--global" in o or "--system" in o) and not any(x in o for x in ("--get", "--list", "-l", "--get-all", "--get-regexp", "--show-origin")):
        words = [w for w in words if w not in ("set", "unset")]
        return [Action("settings", "changed git settings for the user", words[0], "Set the old value again, if you know it.")] if len(words) > 1 or any(x.startswith("--unset") for x in o) else []
    if args[0] != "push" or "--dry-run" in o or short(o, "n"):
        return []
    remote, refs = (words[0] if words else o.get("--repo", "")), words[1:]
    where = " ".join([mask_url(remote), *refs]).strip()
    out = []
    gone = [r for r in refs if r.startswith(":") and len(r) > 1]
    if "--delete" in o or short(o, "d"):
        gone = refs
    elif gone or "--mirror" in o or "--prune" in o:
        gone = gone or ["(mirror or prune)"]
    if gone:
        out.append(Action("git", "deleted a remote branch or tag", where, "Yes, while some clone still has the commit: git push REMOTE COMMIT:refs/heads/NAME, or refs/tags/NAME for a tag"))
        if len(gone) == len(refs):
            return out
    if "--force" in o or "--force-with-lease" in o or "--mirror" in o or short(o, "f") or any(r.startswith("+") for r in refs):
        out.append(Action("git", "force push", where, "Yes, if the old tip is known (this repository's reflog often has it): push the old commit back with force."))
    elif "--tags" in o or refs[:1] == ["tag"] or any(re.search(r"refs/tags/|(?:^|:)v\d+(\.\d+)*[\w.-]*$", r) for r in refs):
        out.append(Action("git", "pushed tags", where, "Partly: git push REMOTE --delete TAG. Copies already fetched, and releases built from the tag, stay."))
    elif len(gone) < max(len(refs), 1):
        out.append(Action("git", "push", where, "Partly: git revert and push again. The commits stay in the history."))
    return out


FORGE_VERBS = {
    "create", "close", "reopen", "update-branch", "comment", "note", "edit", "update", "merge", "review", "approve", "revoke", "ready", "delete", "upload", "transfer", "lock", "unlock", "pin", "unpin", "develop", "rename",
    "archive", "unarchive", "fork", "sync", "run", "rerun", "cancel", "enable", "disable", "set", "add", "remove", "publish", "item-add", "item-edit", "item-create", "item-delete", "copy", "link", "retry",
}
FORGE_NAMES = {"pr": "pull request", "mr": "merge request", "repo": "repository", "ssh-key": "SSH key", "gpg-key": "GPG key", "run": "workflow run", "ci": "pipeline"}
FORGE_VALUES = {
    "-R", "--repo", "-t", "--title", "-b", "--body", "-F", "--body-file", "-B", "--base", "-H", "--head", "-a", "--assignee", "-l", "--label", "-r", "--reviewer", "-m", "--milestone", "-p", "--project",
    "-X", "--method", "-f", "--raw-field", "--field", "--input", "-q", "--jq", "--template", "-n", "--notes", "--notes-file", "--target", "--description", "-d", "--message", "--ref", "--add-label", "--color",
    "--hostname", "--source", "--remote", "--env", "-e", "--org", "-o", "--body-text", "--subject", "--homepage", "--add-topic", "--cache", "--preview", "--visibility", "-c", "--comment", "--reason",
}


def forge(c: Command, at: Place) -> list[Action]:
    words, o = split(c.words[1:], FORGE_VALUES)
    if c.name == "gh" and (switches := GH_SWITCHES.get(tuple(words[:2]))):
        words, o = split(c.words[1:], FORGE_VALUES - switches)
    if not words:
        return []
    group, repo = words[0], o.get("-R") or o.get("--repo") or ""
    if group == "api":
        body = any(x in o for x in ("-f", "-F", "--raw-field", "--field", "--input")) or any(re.match(r"-[fF]\w", x) for x in o)
        method = (o.get("-X") or o.get("--method") or next((x[2:] for x in o if re.match(r"-X\w", x)), "") or ("POST" if body else "GET")).upper()
        path = words[1] if len(words) > 1 else ""
        if path == "graphql":
            return [Action("github", "changed something through GraphQL", "graphql")] if any("mutation" in w for w in c.words) or o.get("--input") else []
        return [] if method == "GET" else [Action("github", f"API {method}", mask_url(path), GONE if method == "DELETE" else "")]
    if group == "auth" and words[1:2] and words[1] in ("login", "logout", "refresh", "setup-git", "switch"):
        return [Action("settings", f"changed the {c.name} sign-in", words[1])]
    if len(words) < 2 or words[1] not in FORGE_VERBS or group in ("alias", "extension", "config", "auth", "codespace", "cache", "attestation"):
        return []
    verb, name = words[1], FORGE_NAMES.get(group, group)
    if verb == "develop" and (group != "issue" or "--list" in o or "-l" in o) or verb == "sync" and not words[2:]:
        return []
    what = f"{name}: {verb}" + (" and push" if group == "repo" and "--push" in o else "")
    if group == "pr" and verb == "merge" and ("--auto" in o or "--disable-auto" in o):
        on = "--auto" in o
        what, undo = f"{name}: turned automatic merge {'on' if on else 'off'}", f"Yes, until it merges: {c.name} pr merge NUMBER --disable-auto" if on else ""
    elif group == "release" and verb == "create":
        undo = f"Partly: {c.name} release delete TAG. Downloads and notifications already sent stay."
    elif verb == "merge":
        undo = "Partly: revert the merge with a new pull request."
    elif verb == "create" and group in ("pr", "mr", "issue"):
        undo = f"Partly: {c.name} {group} close NUMBER. People watching were notified."
    elif verb == "comment" or verb == "note" or verb == "review":
        undo = SEEN
    elif verb == "close" and group in ("pr", "mr", "issue"):
        undo = f"Yes: {c.name} {group} reopen NUMBER"
    elif verb == "delete":
        undo = "Within 90 days for many repositories, in GitHub settings." if group == "repo" and c.name == "gh" else GONE
    elif group == "secret":
        undo = "No. The old value cannot be read back."
    else:
        undo = ""
    return [Action("github", what, " ".join(filter(None, [repo, *words[2:]])), undo)]


HTTP_VALUES = {
    "-X", "--request", "-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--data-urlencode", "--json", "-F", "--form", "--form-string", "-T", "--upload-file", "-H", "--header", "-o", "--output",
    "-u", "--user", "-A", "--user-agent", "-e", "--referer", "-b", "--cookie", "-c", "--cookie-jar", "-m", "--max-time", "--connect-timeout", "-w", "--write-out", "--retry", "-x", "--proxy", "-K", "--config",
    "--url", "--method", "--post-data", "--post-file", "--body-data", "--body-file", "-O", "-P", "-t", "--resolve", "--cacert", "--cert", "--key", "-r", "--range", "--retry-delay", "-D", "--dump-header", "-U",
}
CURL_VALUES = {
    "-C", "-E", "-Q", "-y", "-Y", "-z", "--retry-max-time", "--limit-rate", "--max-redirs", "--interface", "--connect-to", "--unix-socket", "--proxy-user", "--aws-sigv4", "--cert-type", "--key-type", "--ciphers", "--tls-max",
    "--proto", "--proto-default", "--proto-redir", "--url-query", "--variable", "--stderr", "--trace", "--trace-ascii", "--output-dir", "--noproxy", "--speed-limit", "--speed-time", "--keepalive-time", "--capath", "--max-filesize",
}
LOCAL = re.compile(r"(?:\w+://)?(?:[^@/]*@)?(?:localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|[\w.-]+\.localhost)(?::[^@/\s]*)?(?:[/?#].*)?$")


def http(c: Command, at: Place) -> list[Action]:
    if c.name in ("http", "https", "xh"):
        words, _ = split(c.words[1:], {"-a", "--auth", "-A", "--auth-type", "-s", "--style", "-p", "--print", "-o", "--output", "--session", "--timeout", "--proxy", "--verify", "--cert"})
        if words and not words[0].isupper() and any(re.match(r"[\w.-]+(?::=|=@|=(?!=))", w) for w in words[1:]):  # httpie posts when there is data
            words = ["POST", *words]
        if words and words[0].upper() in ("POST", "PUT", "PATCH", "DELETE") and len(words) > 1 and not LOCAL.match(words[1]) and not words[1].startswith((":/", ":3", ":5", ":8")):
            return [Action("http", f"sent {words[0].upper()}", mask_url(words[1]))]
        return []
    values = (HTTP_VALUES | CURL_VALUES) - {"-O"} if c.name == "curl" else HTTP_VALUES - {"-c", "-r", "-d", "-x", "-m", "-K", "-F", "-b", "-H"}
    args = []
    for w in c.words[1:]:  # curl takes -XPOST, and -sX POST
        m = re.fullmatch(r"-([a-zA-Z]*?)([AbcCdDeEFHKmoPQrtTuUwxXyYz])(.*)", w, re.S) if c.name == "curl" and not w.startswith("--") else None
        args += [x for x in (f"-{m[1]}" if m[1] else "", f"-{m[2]}", m[3]) if x] if m else [w]
    words, o = split(args, values)
    if c.name == "wget":
        method = o.get("--method") or ("POST" if any(x in o for x in ("--post-data", "--post-file")) else "GET")
    else:
        data = any(x in o for x in ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--data-urlencode", "--json", "-F", "--form", "--form-string"))
        method = o.get("-X") or o.get("--request") or ("PUT" if "-T" in o or "--upload-file" in o else "POST" if data and "--get" not in o and not short(o, "G") else "GET")
    if method.upper() in ("GET", "HEAD", "OPTIONS"):
        return []
    urls = [u for u in [o.get("--url", ""), *words] if u and not LOCAL.match(u)]
    return [Action("http", f"sent {method.upper()}", mask_url(u)) for u in urls]


# program: (words that must follow, kind, what, undo)
YANK = "Hardly. Registries keep or block the version number, and copies already downloaded stay."
TABLE: dict[str, list[tuple[str, str, str, str]]] = {
    "npm": [("publish", "publish", "npm publish", "Partly: npm unpublish works for a short time only, npm deprecate always."), ("unpublish|deprecate|dist-tag add|dist-tag rm|owner add|owner rm|access set|access grant|access revoke|access public|access restricted", "publish", "changed an npm package", ""),
            ("config set|config delete|login|logout", "settings", "changed npm settings", "")],
    "pnpm": [("publish", "publish", "npm publish", "Partly: npm unpublish works for a short time only, npm deprecate always.")],
    "yarn": [("publish|npm publish", "publish", "npm publish", "Partly: npm unpublish works for a short time only, npm deprecate always."), ("global add|global remove", "install", "installed or removed a global package", "Yes: the opposite command.")],
    "bun": [("publish", "publish", "npm publish", "Partly: npm unpublish works for a short time only, npm deprecate always.")],
    "twine": [("upload", "publish", "uploaded to a Python index", YANK)],
    "uv": [("publish", "publish", "uploaded to a Python index", YANK), ("tool install", "install", "installed a tool", "Yes: uv tool uninstall NAME"), ("tool uninstall|tool upgrade|python install", "install", "changed installed tools", "")],
    "poetry": [("publish", "publish", "uploaded to a Python index", YANK)], "hatch": [("publish", "publish", "uploaded to a Python index", YANK)], "flit": [("publish", "publish", "uploaded to a Python index", YANK)],
    "cargo": [("publish", "publish", "cargo publish", "No. cargo yank only stops new use."), ("yank|owner", "publish", "changed a crate", ""), ("install", "install", "installed a program", "Yes: cargo uninstall NAME")],
    "gem": [("push|yank", "publish", "changed a published gem", YANK), ("install", "install", "installed a gem", "Yes: gem uninstall NAME")],
    "docker": [("push|image push|compose push", "publish", "pushed an image", "Partly: delete the tag in the registry. Copies already pulled stay."), ("login|logout", "settings", "changed the docker sign-in", "")],
    "podman": [("push", "publish", "pushed an image", "Partly: delete the tag in the registry. Copies already pulled stay.")],
    "helm": [("push", "publish", "pushed a chart", ""), ("install|upgrade", "deploy", "helm release changed", "Yes for an upgrade: helm rollback RELEASE"), ("uninstall|delete|rollback", "deploy", "helm release changed", "")],
    "mvn": [("deploy", "publish", "maven deploy", YANK)], "vsce": [("publish|unpublish", "publish", "changed an editor extension", "")],
    "hf": [("upload|upload-large-folder|repo create|repo delete|repos create|repos delete", "publish", "changed a Hugging Face repository", ""), ("auth login|auth logout", "settings", "changed the Hugging Face sign-in", "")],
    "huggingface-cli": [("upload|repo create|repo delete", "publish", "changed a Hugging Face repository", ""), ("login|logout", "settings", "changed the Hugging Face sign-in", "")],
    "netlify": [("deploy", "deploy", "netlify deploy", "Yes: publish an older deploy in the dashboard."), ("env:set|env:unset|sites:create|sites:delete", "deploy", "changed a Netlify site", "")],
    "wrangler": [("deploy|publish|pages deploy", "deploy", "wrangler deploy", "Yes: wrangler rollback"), ("secret put|secret delete|delete|rollback|r2 object put|r2 object delete|kv key put|kv key delete", "deploy", "changed Cloudflare resources", "")],
    "firebase": [("deploy", "deploy", "firebase deploy", "Hosting can be rolled back in the console. Rules and functions need a new deploy.")],
    "fly": [("deploy", "deploy", "fly deploy", "Yes: deploy the earlier image again."), ("secrets set|secrets unset|apps create|apps destroy|scale", "deploy", "changed a Fly app", "")],
    "kubectl": [("apply|create|delete|patch|replace|scale|set|edit|label|annotate|drain|cordon|rollout restart|rollout undo", "deploy", "changed a Kubernetes cluster", "")],
    "terraform": [("apply|destroy|import|state rm|state mv", "deploy", "changed infrastructure", "")], "tofu": [("apply|destroy|import|state rm|state mv", "deploy", "changed infrastructure", "")],
    "pulumi": [("up|destroy|import", "deploy", "changed infrastructure", "")], "cdk": [("deploy|destroy", "deploy", "changed infrastructure", "")], "sam": [("deploy|delete", "deploy", "changed infrastructure", "")],
    "serverless": [("deploy|remove", "deploy", "changed infrastructure", "")], "railway": [("up|deploy|down", "deploy", "railway deploy", "")], "eas": [("submit|update", "deploy", "sent an app build or update", "")],
    "heroku": [("container:release|config:set|config:unset|apps:create|apps:destroy|releases:rollback|ps:scale", "deploy", "changed a Heroku app", "")],
    "supabase": [("db push|db reset|migration up", "database", "ran migrations", ""), ("functions deploy|secrets set|functions delete", "deploy", "changed a Supabase project", "")],
    "prisma": [("migrate deploy|migrate reset|migrate dev|db push", "database", "ran migrations", "")], "alembic": [("upgrade", "database", "ran migrations", "Often: alembic downgrade REVISION. That can drop columns with their data."), ("downgrade", "database", "ran migrations", "The structure: alembic upgrade REVISION. Dropped data only from a backup.")],
    "claude": [("config set", "settings", "changed Claude Code settings", "Yes, if you know the old value."), ("mcp add|mcp add-json|mcp remove|plugin install|plugin uninstall|plugin enable|plugin disable|plugin marketplace add|plugin marketplace remove", "settings", "changed Claude Code settings", "Yes: the opposite command.")],
    "brew": [("install", "install", "brew changed installed programs", "Yes: brew uninstall NAME, if it was not there before."), ("uninstall|remove|untap|tap", "install", "brew changed installed programs", "Yes: the opposite command."), ("reinstall|upgrade", "install", "brew changed installed programs", ""), ("services start|services stop", "schedule", "changed a background service", "Yes: the opposite command."), ("services restart", "schedule", "restarted a background service", "")],
    "pipx": [("install|uninstall|upgrade|inject", "install", "installed or removed a tool", "Yes: the opposite command.")], "go": [("install", "install", "installed a program", "Yes: delete the file from the Go bin folder.")],
    "code": [("--install-extension|--uninstall-extension", "install", "changed editor extensions", "Yes: the opposite command.")], "mas": [("install|uninstall", "install", "changed installed apps", "")],
    "defaults": [("write|delete|import", "settings", "changed a macOS setting", "Yes, if you know the old value: defaults write or defaults delete.")],
    "launchctl": [("load|bootstrap|submit", "schedule", "started or enabled a launchd job", "Yes: launchctl bootout"), ("enable", "schedule", "started or enabled a launchd job", "Yes: launchctl disable"),
                  ("start|kickstart", "schedule", "ran a launchd job", ""), ("unload|bootout|remove", "schedule", "stopped a launchd job", "Yes, if its file is still there: load it again."), ("disable", "schedule", "stopped a launchd job", "Yes: launchctl enable"), ("stop", "schedule", "stopped a launchd job", "Yes: launchctl start")],
    "systemctl": [("enable|disable|start|stop|mask|unmask", "schedule", "changed a systemd unit", "Yes: the opposite command."), ("restart", "schedule", "restarted a systemd unit", "")], "schtasks": [("/create|/delete|/change", "schedule", "changed a Windows scheduled task", "")],
    "networksetup": [("-set*", "settings", "changed network settings", "")], "scutil": [("--set", "settings", "changed the computer name", "")], "sysctl": [("-w", "settings", "changed a kernel setting", "Yes: it is reset by a restart.")],
    "spctl": [("--master-disable|--global-disable|--add", "settings", "changed Gatekeeper", "")], "pmset": [("-a|-b|-c|schedule|repeat", "settings", "changed power settings", "")], "chsh": [("*", "settings", "changed the login shell", "Yes: chsh again.")],
    "dropdb": [("*", "database", "deleted a database", GONE)], "createdb": [("*", "database", "created a database", "Yes: dropdb NAME")], "pg_restore": [("-d|--dbname", "database", "restored into a database", GONE)],
    "winget": [("install|uninstall|upgrade", "install", "changed installed programs", "")], "choco": [("install|uninstall|upgrade", "install", "changed installed programs", "")], "scoop": [("install|uninstall|update", "install", "changed installed programs", "")],
    "sendmail": [("*", "message", "sent mail", "No.")], "mail": [("*", "message", "sent mail", "No.")], "mutt": [("*", "message", "sent mail", "No.")],
}
TABLE["flyctl"], TABLE["sls"] = TABLE["fly"], TABLE["serverless"]
SYSTEM_PACKAGES = {"apt", "apt-get", "dnf", "yum", "zypper", "apk", "port", "snap", "flatpak"}
TABLE_VALUES = {
    "-n", "--namespace", "--context", "--kubeconfig", "-f", "--filename", "-t", "--tag", "--prefix", "--project", "-C", "--dir", "--config", "-c", "-e", "--env", "--repository", "-r", "-u", "-p", "--password", "-H",
    "--registry", "--otp", "-a", "--app", "-s", "--scope", "--site", "--message", "-m", "--repo-type", "--token", "-w", "--workspace", "--transport", "--commit-message", "--access", "--version",
}


def table(c: Command, at: Place) -> list[Action]:
    if c.name in ("docker", "podman") and c.words[-1:] and LOCAL.match(c.words[-1]) or c.words[1:] in (["tap"], []) or c.name == "cargo" and {"--list", "-l", "-n"} & set(c.words):
        return []
    for patterns, kind, what, undo in TABLE.get(c.name, []):
        for p in patterns.split("|"):
            want = p.split()
            # Words that decide are the first plain words. Options that decide (-w) may be anywhere.
            if p.startswith(("-", "/")):
                if any(fnmatchcase(w if p.endswith("*") else w.split("=")[0], p) for w in c.words[1:]):
                    return [Action(kind, what, " ".join(w for w in c.words[1:] if not w.startswith(("-", "/"))), undo)]
                continue
            words, _ = split(c.words[1:], TABLE_VALUES)
            if p == "*" or words[: len(want)] == want:
                rest = words[0 if p == "*" else len(want) :]
                if re.search(r"secret|config|env", p):  # names only, never values
                    rest = [w.split("=")[0] for w in (rest[:1] if p == "config set" else rest)]
                return [Action(kind, what if p == "*" or what.endswith(p) else f"{what} ({p})", " ".join(rest), undo)]
    return []


VERCEL_READS = {"ls", "list", "inspect", "logs", "whoami", "link", "pull", "dev", "build", "login", "logout", "init", "help", "switch", "teams", "open", "metrics", "api", "curl", "telemetry", "usage", "activity",
                "webhooks", "target", "targets", "git", "bisect", "guidance", "mcp", "httpstat", "flags", "routes", "crons", "edge-config", "contract", "skills", "agent", "upgrade", "alerts", "traces"}


def vercel(c: Command, at: Place) -> list[Action]:
    words, o = split(c.words[1:], {"--token", "-t", "--scope", "-S", "--cwd", "-e", "--env", "-b", "--build-env", "-A", "--local-config"})
    verb = words[0] if words else "deploy"
    if verb in ("env", "domains", "dns", "alias", "secrets", "project", "projects", "certs", "integration", "blob", "firewall", "cache"):
        ok = len(words) > 1 and words[1] in ("add", "rm", "remove", "set", "update", "buy", "move", "transfer-in", "put", "del", "create", "purge") or verb == "alias" and len(words) > 1 and words[1] not in ("ls", "list")
        return [Action("deploy", f"vercel {verb} {words[1]}", " ".join(words[2:]))] if ok else []
    if verb in VERCEL_READS:
        return []
    if verb in ("rm", "remove"):
        return [Action("deploy", "removed a deployment", " ".join(words[1:]), "No for the removed one. Deploy again from the source.")]
    if verb in ("promote", "rollback", "redeploy"):
        return [Action("deploy", f"vercel {verb}", " ".join(words[1:]), "Yes: vercel promote DEPLOYMENT, with the one that was live before." if verb != "redeploy" else "")]
    prod = "--prod" in o or o.get("--target") == "production"
    return [Action("deploy", "deployed to production" if prod else "deployed a preview", " ".join(words[1:] if verb == "deploy" else words), "Yes: vercel rollback, which brings back the deployment before it." if prod else "Yes: vercel remove DEPLOYMENT")]


def aws(c: Command, at: Place) -> list[Action]:
    flags = {"--dryrun", "--recursive", "--delete", "--quiet", "--force", "--debug", "--no-paginate", "--no-cli-pager", "--only-show-errors", "--follow-symlinks", "--size-only", "--exact-timestamps", "--publish"}
    words, o = split(c.words[1:], {w for w in c.words if w.startswith("--") and not w.startswith("--no-")} - flags)
    if len(words) < 2 or "--dryrun" in o:
        return []
    service, verb, rest = words[0], words[1], words[2:]
    if service == "s3":
        writes = verb in ("rm", "rb", "mb", "website") or verb in ("cp", "mv", "sync") and any(w.startswith("s3://") for w in (rest if verb == "mv" else rest[1:]))
        return [Action("deploy", f"aws s3 {verb}", " ".join(w for w in rest if w.startswith("s3://")), GONE if verb in ("rm", "rb") else "")] if writes else []
    if re.match(r"(get|list|describe|head|lookup|search|filter|batch-get|wait|help|view|estimate|simulate|validate|tail|query|scan|select|start-query|update-kubeconfig)\b", verb) or service in ("configure", "sso", "help", "sts"):
        return []
    return [Action("deploy", f"aws {service} {verb}", " ".join(rest))]


def gcloud(c: Command, at: Place) -> list[Action]:
    words, _ = split(c.words[1:])
    if words[:1] in (["auth"], ["config"], ["components"]):
        return [Action("settings", "changed gcloud settings", " ".join(words))] if len(words) > 1 and words[1] in ("login", "set", "unset", "install", "update", "revoke") else []
    verbs = {"deploy", "create", "delete", "update", "add-iam-policy-binding", "remove-iam-policy-binding", "set-iam-policy", "enable", "disable", "submit", "import", "resize", "start", "stop", "patch", "cp", "rm", "rsync"}
    hit = next((i for i, w in enumerate(words) if w in verbs), None)
    if hit is not None and words[hit] in ("cp", "rsync") and not words[-1].startswith("gs://"):
        return []  # a download
    return [] if hit is None else [Action("deploy", "gcloud " + " ".join(words[: hit + 1]), " ".join(words[hit + 1 :]))]


SQL_CLIENTS = {"psql", "mysql", "mariadb", "sqlite3", "duckdb", "bq", "sqlcmd", "clickhouse-client"}
SQL_WRITES = "INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|REPLACE|MERGE|COPY|UPSERT|REINDEX|VACUUM|IMPORT|CALL|DO"


def sql_write(text: str) -> str:
    """The first statement in the text that changes something, as its keyword."""
    text = re.sub(r"--[^\n]*|/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"'(?:[^']|'')*'", "''", text)
    for statement in text.split(";"):
        words = statement.split()
        first = re.sub(r"\W.*", "", words[0]).upper() if words else ""
        if re.fullmatch(SQL_WRITES, first):
            if first == "COPY" and re.search(r"\bTO\b", statement, re.I):
                continue
            return first + (" " + re.sub(r"\W.*", "", words[1]).upper() if first in ("DROP", "ALTER", "CREATE", "TRUNCATE") and len(words) > 1 else "")
        if first in ("WITH", "EXPLAIN") and (m := re.search(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b", statement, re.I)) and (first == "WITH" or re.search(r"\bANALYZE\b", statement, re.I)):
            return m[1].split()[0].upper()
    return ""


def database(c: Command, at: Place) -> list[Action]:
    args, texts, files = c.words[1:], [c.stdin], [*c.reads]
    if c.piped_from and c.piped_from.name in ("echo", "printf"):
        texts.append(" ".join(c.piped_from.words[1:]))
    flags = {"psql": ("-c", "--command"), "mysql": ("-e", "--execute"), "mariadb": ("-e", "--execute"), "duckdb": ("-c", "-s"), "sqlcmd": ("-Q", "-q"), "clickhouse-client": ("-q", "--query")}.get(c.name, ())
    values = set(flags) | {"-f", "--file", "-h", "--host", "-U", "--username", "-u", "--user", "-d", "--dbname", "-p", "--port", "-P", "-D", "-cmd", "-separator", "-v", "-S"}
    if c.name in ("mysql", "mariadb"):
        values -= {"-p", "-f"}
    words, o = split(args, values)
    for i, a in enumerate(args):
        if a in flags and i + 1 < len(args):
            texts.append(args[i + 1])
        elif any(a.startswith(f + "=") for f in flags):
            texts.append(a.split("=", 1)[1])
    if c.name == "psql" and (o.get("-f") or o.get("--file")):
        files.append(o.get("-f") or o.get("--file"))
    target = o.get("-d") or o.get("--dbname") or o.get("-D") or (words[0] if words else "")
    if c.name in ("sqlite3", "duckdb"):
        texts += words[1:]
        path = at.full(target) if target and target != ":memory:" else ""
        if not target or target == ":memory:" or path and (inside(path, at.root) or temporary(path)):
            return []  # a file in the project is a working file
    if c.name == "bq":
        texts, target = [" ".join(words[1:])] if words[:1] == ["query"] else [], "BigQuery"
        if words[:1] in (["rm"], ["mk"], ["load"], ["cp"], ["insert"], ["update"]):
            return [Action("database", f"bq {words[0]}", " ".join(words[1:]))]
    verb = next((v for v in map(sql_write, texts) if v), "")
    target = mask_url(target)
    if verb:
        return [Action("database", f"SQL {verb}", target, "Usually only from a backup.")]
    return [Action("database", "ran an SQL file (contents not seen)", f"{target} {f}".strip()) for f in files]


CONFIG = re.compile(
    r"~/\.(?:zshrc|zprofile|zshenv|zlogin|bashrc|bash_profile|bash_login|profile|inputrc|gitconfig|gitignore_global|npmrc|yarnrc|pypirc|netrc|vimrc|tmux\.conf|claude\.json)$"
    r"|~/\.(?:ssh|aws|kube|docker|gnupg|config|codex|gemini|cursor|codeium)/|/etc/|~/Library/Preferences/|/Library/Preferences/")
AGENT = re.compile(r"/\.claude/(?:settings[\w.]*\.json$|CLAUDE\.md$|keybindings\.json$|(?:hooks|skills|agents|commands|plugins|output-styles|rules)/)|/\.mcp\.json$|~/\.claude\.json$|~/\.(?:codex|gemini|cursor)/")
MEMORY = re.compile(r"~/\.claude/projects/[^/]+/memory/")
JOBS = re.compile(r"/Library/Launch(?:Agents|Daemons)/|/etc/cron|/var/spool/cron|/systemd/(?:system|user)/")


def written_file(path: str, at: Place) -> list[Action]:
    """A file the agent wrote, when that file is a setting."""
    full = at.full(path)
    if full is None or temporary(full):
        return []
    name = at.short(full)
    if JOBS.search(full):
        return [Action("schedule", "wrote a scheduled job file", name, "Yes: remove the file, and unload the job if it was loaded.")]
    if MEMORY.search(name):
        return [Action("settings", "changed agent memory", name, "Yes, by editing the file.")]
    if AGENT.search(name) or AGENT.search(full):
        return [Action("settings", "changed agent settings", name, "Yes, if the old text is known (git or a backup).")]
    if CONFIG.search(name):
        return [Action("settings", "changed a settings file", name, "Yes, if the old text is known (git or a backup).")]
    return []


REMOVERS = {"rm", "rmdir", "unlink", "shred", "trash", "del"}


def listed(c: Command) -> list[str]:
    """The folders whose files a pipe hands to xargs rm, as far as its first command shows them."""
    while c.piped_from:
        c = c.piped_from
    paths = [w for w in c.words[1:] if re.match(r"[/~$]|\.\.(?:/|$)", w)]
    return paths or (["."] if c.name in ("find", "ls", "fd", "git", "grep", "rg") else ["$(" + c.name + ")"])


def files(c: Command, at: Place) -> list[Action]:
    """rm and friends outside the project, and commands that write to settings files."""
    words, o = split(c.words[1:], {"-t", "-m", "-o", "-g"} if c.name == "install" else {"-n", "-s"} if c.name in ("shred", "truncate") else set())
    if c.name in REMOVERS or c.name == "find" and ("-delete" in c.words or any(a in ("-exec", "-execdir", "-ok", "-okdir") and posixpath.basename(b) in REMOVERS for a, b in zip(c.words, c.words[1:], strict=False))):
        words = [w for w in words if "{}" not in w]  # find -exec is entered with find itself, xargs below
        if c.name != "find" and not words and c.piped_from:
            words = listed(c.piped_from)
        if c.name == "find":
            words = c.words[1 : next((i for i, w in enumerate(c.words) if i and w.startswith("-")), len(c.words))] or ["."]
        out = []
        for w in words:
            if re.match(r"\$\{?TMPDIR\b", w):
                continue
            full = at.full(w)
            if full is not None and (temporary(full) or inside(full, at.root) and at.root not in (at.home, "/")):
                continue
            undo = "Yes, from the Trash." if c.name == "trash" else GONE
            out.append(Action("delete", "deleted" if full else "deleted (place not clear)", at.short(full) if full else w, undo))
        return out
    if c.name in ("cp", "mv", "ln", "rsync", "install"):
        into = [words[-1], f"{words[-1].rstrip('/')}/{posixpath.basename(words[0].rstrip('/'))}"] if len(words) > 1 else []  # the last word may be a folder
        return next((found for w in into if (found := written_file(w, at))), [])
    if c.name in ("tee", "touch", "truncate", "chmod", "chown"):
        return [a for w in words for a in written_file(w, at)]
    if c.name in ("sed", "gsed", "perl") and any(re.match(r"-[a-z]*i|--in-place", x) for x in o):
        return [a for w in words for a in written_file(w, at)]
    if c.name in ("vim", "nano", "ed"):
        return [a for w in words[-1:] for a in written_file(w, at)]
    return []


def installs(c: Command, at: Place) -> list[Action]:
    words, o = split(c.words[1:], {"-r", "-t", "--prefix", "-C", "-i", "--index-url", "-c"})
    if not words:
        return []
    names = " ".join(words[1:])
    if c.name in ("npm", "pnpm") and ("--global" in o or short(o, "g")) and words[0] in ("install", "i", "add", "uninstall", "remove", "rm", "update", "link"):
        return [Action("install", "installed or removed a global package", names, "Yes for install: npm uninstall -g NAME")]
    if re.fullmatch(r"pip[\d.]*", c.name) and words[0] in ("install", "uninstall") and (c.sudo or "--user" in o or "--break-system-packages" in o or re.match(r"/usr/|/opt/homebrew/", c.words[0])):
        return [Action("install", f"pip {words[0]} outside a virtual environment", names, "Yes for install: pip uninstall NAME. Changed versions of other packages stay.")]
    if c.name in SYSTEM_PACKAGES and words[0] in ("install", "remove", "purge", "upgrade", "add", "del", "dist-upgrade", "autoremove", "uninstall"):
        return [Action("install", f"{c.name} {words[0]}", names, "Yes for install: remove the package again.")]
    if c.name == "pacman" and any(re.match(r"-[SRU]", x) and not re.match(r"-S[si]", x) for x in o):
        return [Action("install", "pacman changed packages", " ".join(words))]
    return []


def remote(c: Command, at: Place) -> list[Action]:
    if c.name == "ssh":
        words, _ = split(c.words[1:], {"-p", "-i", "-o", "-l", "-F", "-J", "-L", "-R", "-D", "-W", "-b", "-c", "-E", "-m", "-S", "-w"})
        return [Action("remote", "ran a command on another machine" if words[1:] or c.stdin else "opened a shell on another machine", words[0])] if words and words[0] != "git@github.com" and not LOCAL.match(words[0]) else []
    words, o = split(c.words[1:], {"-e", "--rsh", "-P", "-i", "-o", "-F", "--exclude", "--include", "-J", "-l", "-c"})
    if words and re.match(r"(?:[\w.-]+@)?[\w.-]{2,}:(?!//)", words[-1]) and "--dry-run" not in o and not (c.name == "rsync" and short(o, "n")) or words and words[-1].startswith("rsync://"):
        return [Action("remote", "copied files to another machine", words[-1])]
    return []


def crontab(c: Command, at: Place) -> list[Action]:
    if "-l" in c.words:
        return []
    return [Action("schedule", "removed the crontab" if "-r" in c.words else "replaced the crontab", "", GONE if "-r" in c.words else "Yes, if the old crontab is known.")]


READERS = {
    "git": git, "gh": forge, "glab": forge, "curl": http, "wget": http, "http": http, "https": http, "xh": http, "vercel": vercel, "vc": vercel, "aws": aws, "gcloud": gcloud, "gsutil": gcloud,
    "ssh": remote, "scp": remote, "rsync": remote, "sftp": remote, "crontab": crontab, **dict.fromkeys(SQL_CLIENTS, database),
}
HARMLESS = {"--help", "--dry-run", "--dryrun", "--check"}
INTERPRETERS = re.compile(r"(?:python[\d.]*|node|deno|bun|ruby|perl|php|Rscript|osascript|tsx|ts-node|make|just|ansible-playbook|swift|java|pwsh|powershell)$")


def command(c: Command, at: Place, rules: Rules | None = None) -> list[Action]:
    """What one command does outside the project. An empty list means nothing the ledger knows of."""
    out = [a for w in c.writes for a in written_file(w, at)]
    if not c.words:
        return out
    if rules and (r := rules.for_command(c.words)):
        return out if r.kind == "ignore" else [*out, Action(r.kind, r.what or " ".join(r.match), " ".join(c.words[len(r.match) :]), r.undo)]
    if any(w in HARMLESS or w.startswith("--dry-run=") and w not in ("--dry-run=none", "--dry-run=false") for w in c.words[1:]) or c.words[-1] in ("-h", "--version") or c.words[1:] in (["-h"], ["-V"], ["-v"], ["help"]):
        return out
    m = re.fullmatch(r"python[\d.]*|py", c.name)
    if m and "-m" in c.words[:4] and len(c.words) > (i := c.words.index("-m")) + 1:
        inner = Command(c.words[i + 1 :], stdin=c.stdin, sudo=c.sudo)
        return out + command(inner, at, rules)
    if c.name in SHELLS and c.piped_from and c.piped_from.name in ("curl", "wget"):
        return [*out, Action("install", "ran a script from the web", next((mask_url(w) for w in c.piped_from.words if "://" in w), ""), "")]
    if c.name == "manage.py" and c.words[1:2] == ["migrate"]:
        return [*out, Action("database", "ran migrations", "")]
    if c.name == "docker" and c.words[1:2] in (["buildx"], ["build"]) and "--push" in c.words:
        return [*out, Action("publish", "pushed an image", next((c.words[i + 1] for i, w in enumerate(c.words[:-1]) if w in ("-t", "--tag")), ""), "Partly: delete the tag in the registry.")]
    if c.name in READERS:
        out += READERS[c.name](c, at)
    else:
        out += table(c, at) or installs(c, at)
    if c.name not in ("ssh", "scp") and c.name not in TABLE:
        out += files(c, at)
    return out


def line(commands: list[Command], at: Place, rules: Rules | None = None) -> Iterator[tuple[Command, Action]]:
    """The actions of a whole shell line, following cd along the way."""
    places = {(): at}
    for c in commands:
        if c.scope not in places:
            around = next(places[c.scope[:n]] for n in range(len(c.scope) - 1, -1, -1) if c.scope[:n] in places)
            places[c.scope] = replace(around, back=[*around.back])
        here = places[c.scope]
        for a in command(c, here, rules):
            a.target = clean_target(a.target, c.words, hide(c.name, c.words))[:200]
            yield c, a
        if c.name in ("cd", "pushd"):
            here.back += [here.cwd] if c.name == "pushd" else []
            words = [w for w in c.words[1:] if not w.startswith("-")]
            here.cwd = here.full(words[0]) if words else None if c.words[1:] else here.home
        elif c.name == "popd":
            here.cwd = here.back.pop() if here.back else None


def blind(c: Command) -> bool:
    """True when the command runs code that is not on the line: a script, a Makefile, a program named by a variable."""
    if not c.words:
        return False
    if c.words[0].startswith("$"):
        return True
    if c.name in SHELLS or c.name in ("source", "."):
        return any(not w.startswith("-") for w in c.words[1:]) and not any(re.fullmatch(r"-[a-z]*c", w) for w in c.words[1:])
    if INTERPRETERS.match(c.name):
        return (len(c.words) > 1 or bool(c.stdin) or c.name in ("make", "just")) and "--version" not in c.words and "-m" not in c.words[:3]
    return c.name in ("npm", "pnpm", "yarn") and c.words[1:2] and c.words[1] in ("run", "start", "test", "exec") or bool(re.match(r"\.{1,2}/|.*\.(?:sh|py|js|rb|pl)$", c.words[0]))


# --- MCP tools


@dataclass
class Rule:
    kind: str
    tool: str = ""
    match: list[str] = field(default_factory=list)
    what: str = ""
    undo: str = ""


class RulesError(ValueError):
    pass


@dataclass
class Rules:
    """The user's own rules. The first match wins, before anything built in."""

    rules: list[Rule] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path) -> Rules:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise RulesError(f"The rules file {path} cannot be read: {e.strerror}.") from e
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            raise RulesError(f"The rules file {path} is not valid TOML: {e}") from e
        out = []
        if extra := set(data) - {"rule"}:
            raise RulesError(f"{path}: unknown entry {sorted(extra)[0]!r}. Every rule starts with [[rule]].")
        for n, r in enumerate(data.get("rule", []), 1):
            if not isinstance(r, dict) or not all(isinstance(v, str) for v in r.values()) or set(r) - {"tool", "command", "kind", "what", "undo"}:
                raise RulesError(f"{path}, rule {n}: a rule has tool or command, and kind, and if you like what and undo, all as text.")
            if ("tool" in r) == ("command" in r):
                raise RulesError(f"{path}, rule {n}: give either tool or command.")
            if r.get("kind") not in {*KINDS, "ignore"}:
                raise RulesError(f"{path}, rule {n}: kind must be ignore or one of {', '.join(KINDS)}.")
            out.append(Rule(r["kind"], r.get("tool", ""), r.get("command", "").split(), r.get("what", ""), r.get("undo", "")))
        return cls(out)

    def for_tool(self, name: str) -> Rule | None:
        return next((r for r in self.rules if r.tool and fnmatchcase(name, r.tool)), None)

    def for_command(self, words: list[str]) -> Rule | None:
        return next((r for r in self.rules if r.match and [posixpath.basename(slashes(words[0])), *words[1:]][: len(r.match)] == r.match), None)


READS = {
    "get", "list", "read", "search", "fetch", "find", "query", "describe", "show", "view", "lookup", "check", "resolve", "count", "browse", "status", "download", "export", "preview", "validate", "analyze",
    "calculate", "compare", "explain", "inspect", "tail", "whoami", "help", "guide", "wait", "poll", "suggest", "screenshot", "zoom", "recheck", "convert", "semantic", "keyword", "compound", "target", "drug",
}
SENDS = {"send", "reply", "forward", "respond", "post", "schedule", "invite", "notify", "publish", "comment"}
WRITES = {
    "create", "add", "update", "edit", "delete", "remove", "move", "write", "insert", "upload", "set", "trash", "archive", "rename", "copy", "duplicate", "merge", "close", "open", "assign", "share", "apply", "append",
    "cancel", "restore", "replace", "patch", "put", "upsert", "label", "unlabel", "mark", "unmark", "untrash", "unarchive", "save", "import", "submit", "start", "stop", "run", "execute", "trigger", "enable", "disable", "pin", "unpin",
}
CONTROLS = re.compile(r"(?i)browser|chrome|playwright|puppeteer|computer-use|simulator|terminal")
MESSAGE_NOUNS = {"message", "messages", "mail", "email", "emails", "draft", "event", "events", "calendar", "thread", "threads", "comment", "comments", "dm", "sms", "slack", "gmail", "chat", "invite", "discussion"}
TARGETS = (
    "to", "recipient", "recipients", "channel", "channel_id", "email", "url", "repo", "repository", "project", "project_id", "database", "calendar_id", "calendarId", "summary", "title", "name", "slug", "page_id", "file_id",
    "fileId", "event_id", "eventId", "messageId", "message_id", "threadId", "id", "path", "taskId",
)


def mcp(tool: str, data: dict, rules: Rules | None = None, hint: str = "") -> Action | None | str:
    """An action, None for a read, or "blind" for tools that drive a browser, a screen or a terminal.

    hint is what Claude Code noted about the tool's annotations: "declared" when the server says the tool is not read-only.
    """
    _, server, name = (tool.split("__", 2) + ["", ""])[:3]
    words = [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", name)]
    target = _target(data)
    if rules and (r := rules.for_tool(tool)):
        return None if r.kind == "ignore" else Action(r.kind, r.what or name, target, r.undo)
    if CONTROLS.search(server):
        return "blind"
    label = name if re.fullmatch(r"[0-9a-f-]{30,}", server) else f"{name} ({server})"
    sql = next((data[k] for k in ("sql", "query", "statement") if isinstance(data.get(k), str)), "") if {"sql", "execute"} & set(words) else ""
    if sql:
        verb = sql_write(sql)
        return Action("database", f"SQL {verb} through {label}", target, "Only from a backup.") if verb else None
    verb = next((w for w in words if w in READS | SENDS | WRITES), "")
    if verb in READS and hint != "declared":
        return None
    if verb not in SENDS | WRITES:
        return Action("unknown", label, target)
    nouns = set(words) | set(re.findall(r"[a-z]+", server.lower()))
    if "deploy" in words or "deployment" in words:
        kind = "deploy"
    elif {"scheduled", "cron", "routine", "routines"} & nouns:
        kind = "schedule"
    elif {"github", "gitlab"} & nouns or "pull" in words and "request" in words:
        kind = "github"
    elif {"migration", "sql"} & set(words):
        kind = "database"
    elif verb in SENDS and verb != "publish" or MESSAGE_NOUNS & set(words):
        kind = "message"
    else:
        kind = "publish" if verb == "publish" else "service"
    undo = ""
    if "draft" in words:
        undo = "Yes: delete the draft. It was not sent."
    elif verb in ("send", "reply", "forward", "post"):
        undo = "Slack messages can be deleted, mail cannot be called back. It may have been read already."
    elif {"event", "events"} & set(words) and verb == "create":
        undo = "Partly: delete the event. Invited people may have been told."
    elif verb == "trash":
        undo = "Yes, from the trash, for a limited time."
    return Action(kind, label, target, undo)


def _target(data: dict) -> str:
    for k in TARGETS:
        v = data.get(k)
        if isinstance(v, list):
            v = ", ".join(x if isinstance(x, str) else str(x.get("email") or x.get("name") or "") for x in v if isinstance(x, (str, dict)))
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
            v = re.sub(r"\s+", " ", str(v)).strip()
            return mask_url(v[:300])[:120] if "://" in v else v[:120]
    return ""

