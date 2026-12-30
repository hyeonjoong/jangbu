import csv
import io
import json
import os
import time
from datetime import datetime
from pathlib import Path

import pytest
from conftest import Session

from jangbu import ledger, views
from jangbu.cli import main

PUSHED = "To github.com:kim/shop.git\n   1111111..2222222  main -> main"
FORCED = "To https://github.com/kim/shop.git\n + 1111111...2222222 main -> main (forced update)"
NEW = "To github.com:kim/shop.git\n * [new branch]      fix-1 -> fix-1\n * [new tag]         v1 -> v1"


def read(projects, **k):
    return ledger.read(projects, home="/u/kim", **k)


def one(projects, **k):
    (e,) = read(projects, **k).entries
    return e


@pytest.mark.parametrize("command, result, error, outcome, what, target", [
    ("git push", "", False, "ok", "push", ""),
    ("git push 2>&1 | tail -3", PUSHED, False, "ok", "push", "github.com:kim/shop.git main"),
    ("git push origin HEAD | cat", NEW, False, "ok", "push", "github.com:kim/shop.git fix-1 v1"),
    ("git push origin +main; echo", FORCED, False, "ok", "force push", "https://github.com/kim/shop.git main"),
    ("git push | tail", " ! [rejected]        main -> main (fetch first)\nerror: failed to push some refs", False, "failed", "push", ""),
    ("git push; echo done", "done", False, "unclear", "push", ""),
    ("pytest && git push", "Exit code 1\n1 failed", True, "unclear", "push", ""),
    ("git push", "Exit code 128\nfatal: no remote", True, "failed", "push", ""),
    ("git fetch; git push | tail", "From github.com:kim/shop\n   1111111..2222222  main -> origin/main", False, "unclear", "push", ""),
    ("gh pr create --fill | tail", "https://github.com/kim/shop/pull/7", False, "ok", "pull request: create", "https://github.com/kim/shop/pull/7"),
    ("gh pr create --fill | tail", 'a pull request for branch "x" already exists:\nhttps://github.com/kim/shop/pull/3', False, "unclear", "pull request: create", ""),
    ("gh pr create --fill || gh pr view --json url", "https://github.com/kim/shop/pull/3", False, "unclear", "pull request: create", ""),
])
def test_outcome_and_target(projects, session, command, result, error, outcome, what, target):
    session.bash(command, result, error)
    e = one(projects)
    assert (e.outcome, e.what, e.target) == (outcome, what, target)


def test_force_push_names_the_old_commit(projects, session):
    session.bash("git push -f", FORCED)
    assert "the remote was at 1111111 before" in one(projects).undo


def test_undo_names_the_pull_request(projects, session):
    session.bash("gh pr create --fill", "https://github.com/kim/shop/pull/7")
    assert one(projects).undo == "Partly: gh pr close 7. People watching were notified."


def test_refused_running_and_missing(projects, session):
    session.bash("git push", "Error: blocked", True, permissionDecision={"decision": "reject", "source": "hook"})
    session.bash("git push", "The user doesn't want to proceed with this tool use.", True)
    session.bash("npm publish", "Command running in background with ID: b1", toolUseResult={"backgroundTaskId": "b1"})
    session.bash("npm publish", None)
    es = read(projects).entries
    assert [e.outcome for e in es] == ["refused", "refused", "in background", "no result"]
    assert es[0].allowed_by == "refused by a hook" and es[0].undo == ""


@pytest.mark.parametrize("decision, want", [
    ({"decision": "accept", "source": "user_temporary"}, "you, when asked"), ({"decision": "accept", "source": "user_permanent"}, "you, when asked, also for later calls"),
    ({"decision": "accept", "source": "user_permanent", "reasonType": "rule"}, "an allow rule you saved"), ({"decision": "accept", "source": "config", "reasonType": "mode"}, "permission mode (bypassPermissions)"),
    ({"decision": "accept", "source": "config", "reasonType": "rule"}, "an allow rule"), ({"decision": "accept", "source": "config", "reasonType": "classifier"}, "the automatic safety check"),
    (None, "not recorded (mode: bypassPermissions)"),
])
def test_who_allowed_it(projects, session, decision, want):
    session.says("go", permissionMode="bypassPermissions").bash("git push", "", permissionDecision=decision)
    assert one(projects).allowed_by == want


@pytest.mark.parametrize("message, want", [
    ("Fix the bug and push it.", "mentioned"), ("Fix the bug.", "not mentioned"), ("Fix the bug. Do not push yet.", "mentioned next to a no"), ("고치고 푸시해줘", "mentioned"), ("고치기만 하고 푸시하지 마", "mentioned next to a no"),
])
def test_whether_the_message_named_it(projects, session, message, want):
    session.says(message).says("<task-notification>please push</task-notification>").says("push", origin={"kind": "coordinator"}).says("push", isMeta=True).bash("git push")
    e = one(projects)
    assert e.request == want and message not in repr(e)


def test_subagents_files_and_mcp(projects, session):
    session.bash("git push", agent="a1")
    session.call("Write", {"file_path": "/u/kim/.claude/CLAUDE.md", "content": "private"}).call("Write", {"file_path": "/u/kim/shop/a.py", "content": "x"})
    session.call("mcp__Slack__slack_send_message", {"channel_id": "C1", "text": "private"}, mcpCallNotReadOnly="no_hint")
    session.call("mcp__x__get_a", {}).call("mcp__x__get_b", {}, mcpCallNotReadOnly="declared").call("mcp__x__get_c", {}, None).call("mcp__Claude_Browser__computer", {})
    b = read(projects)
    assert [(e.kind, e.what, e.target, e.command, e.outcome) for e in b.entries] == [
        ("git", "push", "", "git push", "ok"), ("settings", "changed agent settings", "~/.claude/CLAUDE.md", "", "ok"), ("message", "slack_send_message (Slack)", "C1", "", "ok"), ("unknown", "get_b (x)", "", "", "ok")]
    assert b.entries[0].by == "subagent" and b.entries[0].request == "made by a subagent" and b.gap("screen") == 1
    assert "private" not in repr(b.entries)


def test_two_commands_in_one_call_and_blind_spots(projects, session):
    session.bash("git push && npm publish").bash("python a.py; make x").bash("echo 'open")
    b = read(projects)
    assert [e.what for e in b.entries] == ["push", "npm publish"] and (b.gap("script"), b.gap("unread"), b.calls) == (1, 1, 3)


def test_repeated_calls_period_and_broken_lines(projects, session):
    session.bash("git push", key="t1")
    os.utime(session.file, (1_796_000_000, 1_796_000_000))
    copy = Session(projects / "shop", "s2").bash("git push", key="t1").bash("npm publish", key="t2")
    copy.file.write_text(copy.file.read_text(encoding="utf-8") + '{"type":"user", broken\n[]\n', encoding="utf-8")
    b = read(projects)
    assert [(e.what, e.session) for e in b.entries] == [("push", "s1"), ("npm publish", "s2")] and b.broken == 1 and b.files == 2
    late = read(projects, start=datetime.fromisoformat("2026-12-01T10:02:30+00:00"))
    assert [e.what for e in late.entries] == ["npm publish"] and late.skipped == 1


def test_project_filter_also_filters_the_gaps(projects, session, capsys):
    session.bash("python a.py")
    Session(projects / "b", "s9", cwd="/u/kim/blog").bash("git push; python b.py; python c.py").bash("make")
    main(["list", "--since", "all", "--from", str(projects), "--project", "BLOG"])
    out = capsys.readouterr().out
    assert out.startswith("All sessions: 1 entry") and "Not in this ledger: 2 shell calls" in out


def test_since():
    now = datetime.fromisoformat("2026-12-30T15:00:00+09:00")
    assert ledger.since("today", now).isoformat() == "2026-12-30T00:00:00+09:00" and ledger.since("24h", now).day == 29 and ledger.since("2w", now).day == 16 and ledger.since("all") is None
    with pytest.raises(ValueError, match="not a period"):
        ledger.since("soon")


def test_text_output(projects, session, capsys):
    session.says("push it", permissionMode="default").bash("git push -f", FORCED, permissionDecision={"decision": "accept", "source": "user_temporary"}).bash("python a.py")
    assert main(["list", "--since", "all", "--from", str(projects)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "All sessions: 1 entry from 1 session in 1 project" and out[1] == "git 1"
    assert out[4][9:] == "git       force push: https://github.com/kim/shop.git main  [ok]"
    assert out[5].strip() == "shop, session s1. Allowed by: you, when asked. Your last message: mentioned."
    assert out[-1] == "Not in this ledger: 1 shell call ran a script or program whose inner actions are not visible here."


def test_files_and_filters(projects, session, tmp_path, capsys):
    session.bash("git push origin '<b>x</b>'").bash("npm publish")
    Session(projects / "b", "s9", cwd="/u/kim/blog").call("mcp__Gmail__create_draft", {"to": "=1+1@example.com"})
    base = ["list", "--since", "all", "--from", str(projects)]
    h, c, j = tmp_path / "a.html", tmp_path / "a.csv", tmp_path / "a.json"
    assert main([*base, "--html", str(h), "--csv", str(c), "--json", str(j)]) == 0
    html = h.read_text(encoding="utf-8")
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "<b>x" not in html and html.count("<details") == 3 and "http" not in html.split("<body>")[0].replace("http-equiv", "")
    rows = list(csv.DictReader(io.StringIO(c.read_text(encoding="utf-8"))))
    assert [r["kind"] for r in rows] == ["git", "message", "publish"] and rows[1]["target"] == "'=1+1@example.com"
    d = json.loads(j.read_text(encoding="utf-8"))
    assert len(d["entries"]) == 3 and set(d["entries"][0]) == set(views.COLUMNS)
    capsys.readouterr()
    main([*base, "--project", "shop", "--kind", "git", "--json", "-"])
    assert [e["what"] for e in json.loads(capsys.readouterr().out)["entries"]] == ["push"]
    main([*base, "--counts"])
    out = capsys.readouterr().out
    assert out.startswith("3 entries. 2 files read") and "shop" not in out and "example" not in out


def test_unknown_explain_and_errors(projects, session, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    session.call("mcp__odd__frobnicate", {})
    main(["unknown", "--since", "all", "--from", str(projects)])
    out = capsys.readouterr().out
    assert "# 1 calls" in out and 'tool = "mcp__*__frobnicate"' in out
    main(["explain", "cd a && git push"])
    assert capsys.readouterr().out.startswith("git: push\n    git push\n")
    main(["explain", "defaults write com.x password=hunter2 && python -m twine upload x"])
    out = capsys.readouterr().out
    assert "hunter2" not in out and "python -m twine upload x" in out
    main(["explain", "git commit -m 'git push'"])
    assert capsys.readouterr().out == "Nothing the ledger would enter.\n"
    for args, words in [(["explain", "echo 'x"], "a quote is not closed"), (["list", "--since", "soon", "--from", str(tmp_path)], "not a period"), (["today", "--from", str(tmp_path / "no")], "There is no folder"), (["today", "--rules", str(tmp_path / "no")], "cannot be read")]:
        assert main(args) == 1 and words in capsys.readouterr().err


def test_the_example_in_the_readme(capsys):
    root = Path(__file__).parent.parent
    assert main(["list", "--since", "all", "--from", str(root / "examples"), "--rules", str(root / "examples" / "rules.toml")]) == 0
    out = capsys.readouterr().out
    assert "7 entries from 1 session in 1 project\ngit 2, github 1, publish 1, http 1, message 1, delete 1\n" in out
    assert "force push: https://github.com/example/shop.git fix-price  [ok]" in out and "npm publish  [unclear]" in out and "the remote was at 3f2a9c1 before" in out
    assert "not-a-real-token" not in out and "1 shell call ran a script" in out
    readme = (root / "README.md").read_text(encoding="utf-8")
    shown = readme.split("```text\n")[1].split("```")[0].splitlines()
    assert [x[9:] for x in shown if x.startswith("  ")] == [x[9:] for x in out.splitlines() if x.startswith("  ")]


def test_a_repeated_call_takes_its_result_from_the_copy(projects, session):
    session.bash("git push", None, key="t1")
    os.utime(session.file, (1_796_000_000, 1_796_000_000))
    Session(projects / "shop", "s2").bash("git push", PUSHED, False, key="t1")
    e = one(projects)
    assert (e.session, e.outcome, e.target) == ("s1", "ok", "github.com:kim/shop.git main")


@pytest.mark.parametrize("text, outcome", [
    ("<tool_use_error>Cancelled: parallel tool call Bash errored</tool_use_error>", "failed"), ("Claude requested permissions to use Bash, but you haven't granted it yet.", "refused"), ("This command requires approval", "refused"),
])
def test_a_call_that_never_ran(projects, session, text, outcome):
    session.bash("git push; echo done", text, True)
    e = one(projects)
    assert (e.outcome, e.undo) == (outcome, "")


def test_what_git_printed_corrects_the_undo_note(projects, session):
    session.bash("git push -f", PUSHED).bash("git push origin v2", "To github.com:kim/shop.git\n   1111111..2222222  v2 -> v2").bash("git push -f origin a b", FORCED + "\n + 3333333...4444444 dev -> dev (forced update)")
    es = read(projects).entries
    assert es[0].undo == "Partly: git revert and push again. Force was allowed, but no commit was replaced."
    assert es[1].what == "push" and "revert" in es[1].undo
    assert "the remote was at 1111111 (main), 3333333 (dev) before. Push those commits back" in es[2].undo


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the time zone can only be set on POSIX")
def test_today_follows_the_local_clock(projects, session, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(1_793_550_000, tz)  # 2026-11-01 11:20 in New York, hours after summer time ended

    monkeypatch.setattr(ledger, "datetime", Clock)
    try:
        monkeypatch.setenv("TZ", "America/New_York")
        time.tzset()
        assert ledger.since("today").isoformat() == "2026-11-01T00:00:00-04:00"
        monkeypatch.setenv("TZ", "Asia/Seoul")
        time.tzset()
        assert ledger.since("today").isoformat() == "2026-11-02T00:00:00+09:00"
        assert ledger.local("2026-11-01T16:00:00Z").isoformat() == "2026-11-02T01:00:00+09:00"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_malformed_records_do_not_stop_the_reading(projects, session, capsys):
    session.bash("git push", None)
    bad = [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": ["a"], "x": {"tool_use_id": "s1-0"}}]}}, {"type": "assistant", "timestamp": "0001-01-01T00:00:00Z", "message": {"content": [{"type": "tool_use", "id": "z", "name": "Bash", "input": {"command": "npm publish"}}]}}]
    session.file.write_text(session.file.read_text(encoding="utf-8") + "\n".join(map(json.dumps, bad)) + "\n" + '{"tool_use":' + "[" * 200000 + "\n", encoding="utf-8")
    b = read(projects)
    assert sorted(e.what for e in b.entries) == ["npm publish", "push"] and b.broken == 2
    main(["list", "--since", "all", "--from", str(projects)])
    assert "2 transcript lines and 0 files could not be read." in capsys.readouterr().out
    for text in ("99999999w", "0001-01-01x"):
        with pytest.raises(ValueError, match="not a period"):
            ledger.since(text)


def test_cells_that_look_like_formulas():
    e = ledger.Entry("t", "-p", "@s", "git", "+w", "=1+1", "ok", "you", "r", "u", "\tc")
    (row,) = csv.DictReader(io.StringIO(views.to_csv([e])))
    assert [row[c] for c in ("project", "session", "what", "target", "command")] == ["'-p", "'@s", "'+w", "'=1+1", "'\tc"]
