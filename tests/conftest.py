import json

import pytest

HOME, ROOT = "/u/kim", "/u/kim/shop"


class Session:
    """Writes an invented transcript in the shape Claude Code uses."""

    def __init__(self, folder, name="s1", cwd=ROOT, day="2026-12-01"):
        self.file, self.name, self.cwd, self.day, self.n = folder / f"{name}.jsonl", name, cwd, day, 0
        folder.mkdir(parents=True, exist_ok=True)
        self.lines = []

    def put(self, **d):
        self.n += 1
        d = {"sessionId": self.name, "cwd": self.cwd, "timestamp": f"{self.day}T10:{self.n:02d}:00.000Z", **d}
        self.lines.append(json.dumps(d, ensure_ascii=False, separators=(",", ":")))
        self.file.write_text("\n".join(self.lines) + "\n", encoding="utf-8")
        return self

    def says(self, text, **d):
        return self.put(type="user", message={"role": "user", "content": text}, **d)

    def call(self, tool, data, result="", error=None, key=None, agent=None, **d):
        key = key or f"{self.name}-{self.n}"
        self.put(type="assistant", message={"content": [{"type": "tool_use", "id": key, "name": tool, "input": data}]}, **({"agentId": agent} if agent else {}))
        if result is not None:
            self.put(type="user", message={"content": [{"type": "tool_result", "tool_use_id": key, "content": result, **({} if error is None else {"is_error": error})}]}, **d)
        return self

    def bash(self, command, result="", error=None, **d):
        return self.call("Bash", {"command": command}, result, error, **d)


@pytest.fixture
def projects(tmp_path):
    return tmp_path / "projects"


@pytest.fixture
def session(projects):
    return Session(projects / "shop")
