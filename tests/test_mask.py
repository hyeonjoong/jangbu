import pytest

from jangbu.mask import mask, show_command
from jangbu.shell import parse

S = "hunter2hunter2"


@pytest.mark.parametrize("line", [
    f"curl -H 'Authorization: Bearer {S}' https://x.com -d '{S}'", f"curl -XPOST -u me:{S} https://x.com", f"curl -sd {S} https://x.com", f"curl -d{S} https://x.com", f"curl -XPOST https://me:{S}@x.com/a", f"curl -XPOST 'https://x.com/a?token={S}'",
    f"curl -XPUT -su me:{S} https://x.com", f"npm publish --otp {S}", f"vercel --token {S}", f"vercel --token={S}", f"mysql -p{S} shop -e 'drop table t'", f"docker login -u me -p {S}", f"gh secret set K --body {S}", f"gh secret set K -b{S} --body={S}",
    f"npm config set //r/:_authToken {S}", f"npm config set //r/:_authToken={S}", f"fly secrets set A={S}", f"heroku config:set A={S}", f"ssh me@h 'mysql -p{S}'", f"psql shop -c \"alter user a password '{S}'\"", f"claude mcp add x -e A={S} -- y",
    f"aws secretsmanager put-secret-value --secret-string {S}", f"kubectl create secret generic a --from-literal a={S}", f"echo 'export API_KEY={S}' >> ~/.zshrc", f"curl https://hooks.slack.com/services/T0/B0/{S} -d x",
    f"curl https://api.telegram.org/bot12:{S}/sendMessage -d x", f"http POST https://x.com password={S}", f"PGPASSWORD={S} psql shop -c 'drop table t'", f"twine upload -p {S} dist/a", f"gh issue create --title 'a {S}' --body '{S}'",
])
def test_no_secret_in_entries(line, projects, session):
    from jangbu import ledger

    if "--title" in line:  # titles are shown, message bodies are not
        line = line.replace(f"a {S}", "a")
    session.bash(line, "")
    book = ledger.read(projects, home="/u/kim")
    assert book.entries or line.startswith("http ")
    assert S not in repr(book.entries)
    for c in parse(line):
        assert S not in show_command(c.name, c.words) or c.name == "echo"


@pytest.mark.parametrize("text", ["gh" + "p_abcdefghijklmnop1234", "sk-ant-REDACTED", "xoxb-1234567890-abc", "AKIAABCDEFGHIJKLMNOP", "eyJhbGciOi.eyJzdWIiOi.abc", "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3z"])
def test_token_shapes(text):
    assert mask(f"x {text} y") == "x [hidden] y"


def test_ordinary_text_stays():
    for t in ["git push origin main", "0f3a5b7c9d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a", "https://github.com/a/b/pull/3", "dist/shop-1.2.0-py3-none-any.whl"]:
        assert mask(t) == t


@pytest.mark.parametrize("line", [
    f"defaults write com.x key {S}", f"defaults write com.x key -string {S}", f"kubectl set env deploy/x K={S}", f"vercel deploy --build-env K={S} --prod", f"vercel -t {S} --prod", f"claude mcp add x -- npx y -k {S}",
    f"claude mcp add --transport http x https://a.com/mcp?k={S}", "claude mcp add-json n '{\"env\":{\"K\":\"" + S + "\"}}'", f"gcloud run deploy x --set-env-vars K={S}", f"git config --global user.x {S}", f"git -c http.extraheader='X-K: {S}' push",
    f"curl -X POST --url=https://x.com?k={S}", f"curl -X POST 'x.com/a?k={S}'", f"curl -X POST me:{S}@x.com/a", f"curl -X POST https://x.com -E a.pem:{S}", f"curl -X POST https://x.com -x me:{S}@proxy:80", f"http POST https://x.com X-Key:{S}",
    f"http -a me:{S} https://x.com k={S}", f"psql h -c 'alter user a password $${S}$$'", f"docker login -u me -p{S}", f"podman push --creds me:{S} a r.com/a", f"helm upgrade a b --set-string k={S}", f"terraform apply -var k={S}", f"terraform apply -var='k={S}'",
    f"netlify env:set K {S}", f"wrangler kv key put k {S}", f"wrangler deploy --var K:{S}", f"twine upload -u a -p{S} dist/x", f"uv publish -t {S}", f"poetry publish -u a -p {S}", f"gh pr close 3 --comment {S}", f"gh release create v1 -n {S}", f"glab variable set K {S}",
    f"echo {S} > ~/.netrc", f"printf 'a {S}' >> ~/.npmrc", f"cat > ~/.netrc <<EOF\npassword {S}\nEOF", f"sed -i '' 's/a/{S}/' ~/.zshrc", f"mail -s {S} a@b.com", f"git send-email --smtp-pass {S} --to a@b.com x.patch", f"networksetup -setairportnetwork en0 Wifi {S}",
    f"schtasks /create /tn a /ru me /rp {S}", f"curl -X POST https://discord.com/api/v10/webhooks/1/{S}", f"curl -X POST https://hooks.zapier.com/hooks/catch/1/{S}", f"mvn deploy -Dk={S}", f"vsce publish -p {S}", f"cdk deploy --context k={S}",
    f"sshpass -p {S} ssh me@host ls", f"MY_TOKEN={S}; curl -X POST https://x.com/$MY_TOKEN/a", f"bq insert t {S}", f"sam deploy --parameter-overrides K={S}", f"some-new-tool --setting {S} > ~/.zshrc",
])
def test_no_secret_in_any_view(line, projects, session, capsys):
    from jangbu import ledger, views
    from jangbu.cli import main

    session.bash(line, "")
    b = ledger.read(projects, home="/u/kim")
    assert b.entries
    assert S not in views.text(b, b.entries, "x") + views.to_html(b, b.entries, "x") + views.to_csv(b.entries) + views.to_json(b, b.entries, "x")
    main(["explain", line])
    assert S not in capsys.readouterr().out


@pytest.mark.parametrize("line", [
    "git push -u origin feature/a=b", "gh pr merge 3 --squash --delete-branch", "docker push me/app:1", "aws s3 sync dist s3://b/a --delete", "vercel deploy ./site --prod --yes", "npm install -g typescript@5",
    "defaults write com.apple.dock autohide -bool true", "claude mcp add x -- npx -y @scope/server", "kubectl -n web delete pod x",
])
def test_harmless_words_stay(line):
    (c,) = parse(line)
    assert show_command(c.name, c.words) == line


def test_long_words_take_no_time():
    for unit in ("a.", "a-", "--", "a:", "://a"):  # each of these once took minutes
        mask(unit * 20000)


def test_control_characters_cannot_reach_the_terminal():
    assert mask("a\x1b]0;x\x07\u202eb\nc") == "a ]0;x b c"
