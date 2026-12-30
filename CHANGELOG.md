# Changelog

## 0.1.1 (2026-12-30)

Wrong or missing entries in 0.1.0, now fixed:

- Missing: `helm install`, `cargo install` and others with `--version X`, `find ... -exec rm` and `find ... | xargs rm` outside the project, files copied into a settings or LaunchAgents folder, `aws s3 cp --no-progress`, a `( )` inside `case`.
- Entered twice: a `bash -c` inside backticks, and `curl` with options such as `-sm 10` or `--retry-max-time 60`.
- A call that was cut off by a time limit was called failed. It is now unclear, because it may have done its work before.
- A push where only some branches were rejected was called failed. The branches that went out are now shown.
- Text printed by another command on the same line could turn a good push into a failed one, or add words to its target.
- After `set -e`, a push followed by `&& echo` or by `set +e` was called ok without proof.
- `git push` and `gh pr create` on one line lost the address of the pull request.
- A message you typed while the agent was working was not used for "Your last message".
- The number of a pull request was lost after `gh pr merge -d`.

`--html`, `--csv` and `--json` no longer replace a file that jangbu did not write. Closing the pipe early no longer prints an error.

## 0.1.0 (2026-12-30)

First release: reads Claude Code transcripts, parses shell lines, enters 13 kinds of outside actions and unknown MCP tools with outcome, permission and undo notes, hides secrets, and shows the result as text, HTML, CSV or JSON. A rules file for your own tools and commands.
