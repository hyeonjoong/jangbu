import pytest

from jangbu.shell import ShellError, parse


def pushes(line):
    return [c for c in parse(line) if c.name == "git" and "push" in c.words[1:] and "commit" not in c.words]


@pytest.mark.parametrize("line", [
    "git push", "cd x && git push", "true; git push", "make || git push", "sudo -u bob git push", "A=1 git push", "env A=1 git push", "/usr/bin/git push", "bash -c 'git push'", 'sh -lc "cd a && git push"',
    "eval 'git push'", "echo $(git push)", 'echo "$(git push)"', "echo `git push`", "nohup git push &", "timeout -k 5 30 git push", "(git push)", "if true; then git push; fi", "git \\\n push",
    "bash <<EOF\ngit push\nEOF", "echo hi\ngit push", "find . -name x -exec git push \\;", "ls | xargs -n 1 git push", "for x in a b; do git push $x; done", "! git push", "cat <<EOF\n$(git push)\nEOF",
    "git push>log", "true&&git push", "diff <(git push) x", "function f { git push; }; f", "f() { git push; }; f", "case x in x) git push;; esac", "git pu''sh", "\\git push", 'G="git push"; $G', "git push 2>&1 | tail",
    "{ git push; }", "while read x; do git push; done < list", "a=(1 2); git push", "((n=1<<2)); git push", "echo $((1<<2)); git push", "if [[ $a == (x|y) ]]; then git push; fi", "echo 'a' # it's\ngit push",
    "cat > f <<'EOF'\nit's (odd\nEOF\ngit push", 'git commit -m "$(cat <<\'EOF\'\ndon\'t (stop\nEOF\n)" && git push', "x=$(case a in a) echo;; esac); git push", "git push&", "cat <<-EOF\n\tx\n\tEOF\ngit push",
])
def test_finds_the_push(line):
    assert len(pushes(line)) == 1


@pytest.mark.parametrize("line", [
    "git status", "git commit -m 'git push later'", "echo git push", "echo 'git push'", "grep -r 'git push' .", "cat <<'EOF'\ngit push\nEOF", "git commit -F - <<EOF\nthen git push\nEOF", "legit push", "ls # git push",
    'git commit -m "$(cat <<\'EOF\'\ngit push && gh pr create\nEOF\n)"', "echo 'a; git push'", "echo '$(git push)'", 'echo "\\$(git push)"', "cat <<'EOF'\n$(git push)\nEOF", "command -v git push", "python -c 'print(\"git push\")'",
    "for x in git push; do echo $x; done",
])
def test_a_mention_is_not_a_push(line):
    assert pushes(line) == []


@pytest.mark.parametrize("line", ["echo 'open", 'echo "open', "echo $(ls", "echo `ls", "ls )"])
def test_unreadable_lines_say_so(line):
    with pytest.raises(ShellError):
        parse(line)


def test_words_variables_and_redirects():
    c = parse('D=~/old; rm -rf "$D/a b" ${D} > ~/log 2>&1')[-1]
    assert c.words == ["rm", "-rf", "~/old/a b", "~/old"] and c.writes == ["~/log"]
    assert parse("npx vercel@13 --prod")[0].words == ["vercel", "--prod"]
    assert parse("npx -y @scope/tool@latest x")[0].words == ["@scope/tool", "x"]
    assert parse("psql <<EOF\nselect 1\nEOF")[0].stdin == "select 1"
    assert parse("sudo npm i")[0].sudo


@pytest.mark.parametrize("line, zero, other", [
    ("git push", True, True), ("cd x && git push", True, False), ("cd x; git push", True, True), ("git push && echo ok", True, False), ("git push; echo ok", False, False), ("git push | tail", False, False),
    ("git push || true", False, False), ("make || git push", False, False), ("yes | git push", True, True), ("git push &", False, False), ("if a; then git push; fi", False, False), ("bash -c 'git push'", True, True),
    ("bash -c 'git push; true'", False, False), ("bash -c 'git push' | tail", False, False), ("set -e; make; git push; echo", True, False), ("echo $(git push)", False, False), ("git push && a | b", True, False),
    ("! git push", False, False), ("(cd x && git push)", True, False), ("a || b | git push", False, False),
])
def test_what_the_exit_code_proves(line, zero, other):
    c = pushes(line)[0]
    assert (c.ok_if_zero, c.failed_if_not) == (zero, other)


def test_a_stray_carriage_return_ends():
    assert len(pushes("case x\r in a) git push;; esac")) == 1  # once an endless loop
    assert len(pushes("select x\r in a; do git push; done")) == 1


def test_many_commands():
    line = parse("echo a\n" * 20000)  # quadratic before
    assert len(line) == 20000 and line[-1].ok_if_zero and not line[0].ok_if_zero


def test_a_file_as_input():
    assert parse("psql shop < up.sql")[0].reads == ["up.sql"]
