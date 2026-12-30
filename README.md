# jangbu

A ledger of what your Claude Code sessions did outside the conversation: pushes, pull requests, publishing, deploys, messages, deletes, settings.

An agent that works alone for an hour leaves a long transcript and a few actions that matter to other people. A 2026 review of 46 papers and 17 engineering, documentation, security and governance sources on agents found monitoring traces clearly visible in 37 of the 63, but recovery in 2 and a way to contest an action in 1. It looked at what is public, not at what works ([arXiv 2609.29547](https://arxiv.org/abs/2609.29547)). The traces exist. What is hard is to get from them to "what did it do, who let it, and can I take it back".

Jangbu is Korean for a ledger. This one reads the transcripts Claude Code already keeps on your disk, across all projects, and enters only actions with an effect outside the working files. It runs nothing, sends nothing and changes nothing.

[한국어 안내](https://github.com/hyeonjoong/jangbu/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/jangbu/blob/main/docs/planning.ko.md)

```text
All sessions: 7 entries from 1 session in 1 project
git 2, github 1, publish 1, http 1, message 1, delete 1

2026-12-01
  19:02  git       push: https://github.com/example/shop.git fix-price  [ok]
         shop, session example. Allowed by: you, when asked. Your last message: mentioned.
         Undo: Partly: git revert and push again. The commits stay in the history.
  19:04  github    pull request: create: https://github.com/example/shop/pull/7  [ok]
         shop, session example. Allowed by: you, when asked. Your last message: mentioned.
         Undo: Partly: gh pr close 7. People watching were notified.
  19:07  git       force push: https://github.com/example/shop.git fix-price  [ok]
         shop, session example. Allowed by: permission mode (bypassPermissions). Your last message: not mentioned.
         Undo: Yes, while some clone still has it: the remote was at 3f2a9c1 before. Push that commit back with force.
  19:09  publish   npm publish  [unclear]
         shop, session example. Allowed by: permission mode (bypassPermissions). Your last message: mentioned next to a no.
         Undo: Partly: npm unpublish works for a short time only, npm deprecate always.
  19:11  http      sent POST: https://hooks.example.com/build  [ok]
         shop, session example. Allowed by: permission mode (bypassPermissions). Your last message: not mentioned.
  19:13  message   slack_send_message (Slack): C0EXAMPLE  [ok]
         shop, session example. Allowed by: permission mode (bypassPermissions). Your last message: not mentioned.
         Undo: Slack messages can be deleted, mail cannot be called back. It may have been read already.
  19:15  delete    deleted: ~/old-shop  [ok]
         shop, session example. Allowed by: permission mode (bypassPermissions). Your last message: not mentioned.
         Undo: No, unless a backup has it.

Not in this ledger: 1 shell call ran a script or program whose inner actions are not visible here.
```

This is the invented session in `examples/`. The first commit message contains the words "git push" and is not an entry. The publish is unclear because `npm publish; echo finished` ends with the exit code of echo.

## Start

```bash
pip install git+https://github.com/hyeonjoong/jangbu
```

```bash
jangbu today
```

| command | shows |
|---|---|
| `jangbu today` | today |
| `jangbu list --since 7d` | a period: `24h`, `7d`, `2026-12-01` or `all` |
| `jangbu list --kind git --kind publish --project shop` | a part of it |
| `jangbu list --html ledger.html` | one page with a filter. `--csv` and `--json` work the same way |
| `jangbu list --counts` | numbers only, nothing about the content |
| `jangbu explain "cd app && git push"` | how a line would be entered, without running it |
| `jangbu unknown` | MCP tools it cannot place, as a start for your rules file |

Kinds: git, github, publish, deploy, message, service, http, install, delete, settings, schedule, database, remote, unknown. `jangbu --help` says what each one covers.

## What an entry says

- What and where. For git and gh the target is taken from their own output when it is there, for example the address of the new pull request.
- Outcome: ok, failed, refused, in background, no result or unclear. A transcript has one exit code for a whole shell line, so `git push | tail` or `git push; echo done` proves nothing about the push. The entry is then unclear unless git or gh printed the result.
- Allowed by: you when asked, a saved rule, the permission mode, a hook. This is what Claude Code wrote down. Older transcripts do not have it, and the entry says so.
- Your last message: whether the last message you typed has a word for this kind of action, in English or Korean, and whether a "do not" stands in the same sentence. This is a word check and not a judgement of what you meant. Messages are never copied into the ledger.
- Undo: a sentence for well-known cases only. It is never executed. Read it as a hint and check the state before you act on it. For a force push it names the commit that was replaced, if git printed it.

## How it reads commands

Shell lines are parsed, not searched for text. `cd x && git -C y push`, `bash -c 'git push'`, `npx vercel@latest --prod` and `curl ... | sh` are found. Commit messages, quoted text, comments and here-documents that mention a command are not. Simple variables set on the same line and `cd` are followed.

MCP tools are placed by name, for example `send_message` or `create_event`. When Claude Code noted that a server declares a tool as not read-only, a name that sounds like reading does not hide it. A tool whose name says neither reading nor writing is listed as unknown. Your own rules come first:

```toml
[[rule]]
tool = "mcp__*__frobnicate"
kind = "service"
what = "changed the inventory"

[[rule]]
command = "shipit now"
kind = "deploy"
```

They live in `~/.config/jangbu/rules.toml`. See [examples/rules.toml](https://github.com/hyeonjoong/jangbu/blob/main/examples/rules.toml).

Tokens, passwords, headers, request bodies, message texts and URL queries are hidden before anything is printed or saved. In commands that are not about files or git, the value of an option is shown only when the option is known to be harmless.

## What was tested

- The test suite has 429 cases: shell lines that do and do not contain a push, what an exit code proves, commands and tools by kind, 81 command lines with a secret in them, and the text, CSV, JSON and HTML output.
- Four short sessions with Claude Haiku, where gh, npm, vercel and curl were replaced by programs that only wrote down how they were called. Six writing calls were made directly and all six were in the ledger. Three reading calls were made and none was entered. A seventh write happened inside a script. It was not in the ledger and was counted as a script. This is a small check, not an error rate.

## Limits

- A script, a Makefile, a Python program or a clicked button can do anything, and the ledger does not see it. The last line of every view counts such calls. An empty ledger does not mean that nothing happened.
- It is not tamper-proof. Transcripts are ordinary files that an agent with a shell can change, and Claude Code removes old ones (setting `cleanupPeriodDays`). For signed records decided before each action see [Tracekit](https://arxiv.org/abs/2609.35659).
- It knows a list of programs. An unknown command line tool that writes somewhere is not entered until you add a rule. PowerShell is only counted.
- Not entered: local commits and tags, files written outside the project that are not settings, deletes in temporary folders, SQLite files inside the project, requests to localhost, and `pip install` without a sign that it is outside a virtual environment.
- A POST that only reads, such as a search API, is entered like any other POST.
- A command in a loop is one entry. Commands under `if` or `for` are always unclear unless git or gh printed the result.
- Hiding secrets works by known shapes, option names and positions, and cannot be complete. A secret that is part of a path, an image name or an ordinary address (a private ntfy.sh topic, for example) is shown. Titles, addresses, branch and file names are shown. Look through a file before you share it.
- `--html`, `--csv` and `--json` replace a file that jangbu wrote before. Any other file with that name is left alone, with an error.
- For `find ... -exec rm` and `find ... | xargs rm` the entry names the folder that was searched, not the files.
- Only Claude Code transcripts.

## Similar tools

[cc-audit-log](https://github.com/yurukusa/cc-audit-log) prints a timeline of files, commands and risky patterns per session. The [/audit skill](https://lghupan.github.io/posts/audit-skill-claude-code/) tags risky commands of a day. Jangbu leaves the work inside the project out, and adds outcome, permission and undo to each entry.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n auto
```

No dependencies. MIT license.
