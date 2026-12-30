"""Wrong results found after 0.1.0, one case for each."""

import pytest
from conftest import HOME, ROOT

from jangbu import classify, ledger
from jangbu.cli import main
from jangbu.shell import parse

PUSHED = "To github.com:kim/shop.git\n   1111111..2222222  main -> main"
PARTLY = PUSHED + "\n ! [rejected]        dev -> dev (fetch first)\nerror: failed to push some refs to 'github.com:kim/shop.git'"


def found(text, cwd=ROOT):
    return [(a.kind, a.what, a.target) for _, a in classify.line(parse(text), classify.Place(HOME, ROOT, cwd))]


@pytest.mark.parametrize("text, want", [
    ("helm install web repo/chart --version 4.1.0", [("deploy", "helm release changed (install)", "web repo/chart")]),
    ("npm --version", []),
    ("aws s3 cp --no-progress a.txt s3://bucket/a.txt", [("deploy", "aws s3 cp", "s3://bucket/a.txt")]),
    ("curl -sm 10 -X POST https://example.com/a", [("http", "sent POST", "https://example.com/a")]),
    ("curl --retry-max-time 60 -X POST https://example.com/a", [("http", "sent POST", "https://example.com/a")]),
    ("find ~/Downloads -name '*.zip' -exec rm {} +", [("delete", "deleted", "~/Downloads")]),
    ("find . -name '*.pyc' -exec rm {} +", []),
    ("find ~/Downloads -name '*.zip' | sort | xargs rm -f", [("delete", "deleted", "~/Downloads")]),
    ("find ~/Downloads -name '*.zip' | xargs -I{} rm {}", [("delete", "deleted", "~/Downloads")]),
    ("find . -name '*.pyc' | xargs rm", []),
    ("git ls-files -d | xargs git rm", []),
    ("cat list.txt | xargs rm", [("delete", "deleted (place not clear)", "$(cat)")]),
    ("cp -r my-skill ~/.claude/skills/", [("settings", "changed agent settings", "~/.claude/skills/my-skill")]),
    ("cp job.plist ~/Library/LaunchAgents", [("schedule", "wrote a scheduled job file", "~/Library/LaunchAgents/job.plist")]),
    ("cp a.txt b", []),
    ("echo `bash -c 'git push'`", [("git", "push", "")]),
    ("gh pr merge --squash -d 12", [("github", "pull request: merge", "12")]),
    ("gh pr review 12 -c -b 'private words'", [("github", "pull request: review", "12")]),
    ("gh pr close 12 -c 'private words'", [("github", "pull request: close", "12")]),
    ("case x in a) (git push);; (b) echo;; esac; npm publish", [("git", "push", ""), ("publish", "npm publish", "")]),
])
def test_what_is_entered(text, want):
    assert found(text) == want


@pytest.mark.parametrize("text, sure", [
    ("set -e\ngit push\necho done", True),
    ("set -e\nset +e\ngit push\necho done", False),
    ("git push\nset -e\necho done", False),
    ("set -e\ngit push && echo pushed\necho done", False),
    ("set -e\ngit push | cat\necho done", False),
])
def test_what_set_e_proves(text, sure):
    (push,) = [c for c in parse(text) if c.words[:2] == ["git", "push"]]
    assert push.ok_if_zero is sure


@pytest.mark.parametrize("command, result, error, outcome, what, target", [
    ("git push origin main dev", PARTLY, True, "ok", "push (part of it was rejected)", "github.com:kim/shop.git main"),
    ("git push; git describe", PUSHED + "\nfatal: No names found, cannot describe anything.", True, "ok", "push", "github.com:kim/shop.git main"),
    ("git push && npm test", PUSHED + "\n   passed all of it", False, "ok", "push", "github.com:kim/shop.git main"),
    ("cat notes; git push | tail", "To start\n   read this first", False, "unclear", "push", ""),
    ("npm publish", "Exit code 143\nCommand timed out after 2m 0s", True, "unclear", "npm publish", ""),
    ("npm publish", "Exit code 1\nnpm error", True, "failed", "npm publish", ""),
])
def test_outcome(projects, session, command, result, error, outcome, what, target):
    session.bash(command, result, error)
    (e,) = ledger.read(projects, home=HOME).entries
    assert (e.outcome, e.what, e.target) == (outcome, what, target)


def test_push_and_pull_request_on_one_line(projects, session):
    session.bash("git push 2>&1 | tail -3; gh pr create --fill | cat", PUSHED + "\nhttps://github.com/kim/shop/pull/7")
    push, pull = ledger.read(projects, home=HOME).entries
    assert (push.outcome, push.target) == ("ok", "github.com:kim/shop.git main")
    assert (pull.outcome, pull.target) == ("ok", "https://github.com/kim/shop/pull/7") and "gh pr close 7" in pull.undo


def test_a_message_typed_while_the_agent_works(projects, session):
    def queued(text, mode, kind):
        session.put(type="attachment", attachment={"type": "queued_command", "prompt": text, "commandMode": mode, "origin": {"kind": kind}})

    session.says("Fix the bug.")
    queued("push it", "task-notification", "task-notification")
    session.bash("git push")
    queued([{"type": "text", "text": "now push it"}], "prompt", "human")
    session.bash("git push")
    assert [e.request for e in ledger.read(projects, home=HOME).entries] == ["not mentioned", "mentioned"]


@pytest.mark.parametrize("option", ["--html", "--csv", "--json"])
def test_only_its_own_files_are_replaced(projects, session, tmp_path, capsys, option):
    session.bash("git push")
    base = ["list", "--since", "all", "--from", str(projects), option]
    mine, other = tmp_path / "mine", tmp_path / "other"
    other.write_text("my notes", encoding="utf-8")
    assert main([*base, str(mine)]) == 0 and main([*base, str(mine)]) == 0
    capsys.readouterr()
    assert main([*base, str(other)]) == 1 and "was not written by jangbu" in capsys.readouterr().err
    assert other.read_text(encoding="utf-8") == "my notes"
