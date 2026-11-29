"""Claude Code: reads the session logs it keeps on this computer. Nothing is sent anywhere.

One event is stored per log record, holding only the time, session, project name,
whether you typed it, files edited and `git commit` commands. The conversation text
is never stored. Claude writes many records per reply, so only prompts are counted.
Claude Code deletes old logs (30 days by default), but what's been synced stays.
"""

import json
import os
import re
from pathlib import Path

NAME = "Claude Code"
EDIT_TOOLS = {"Edit", "Write", "NotebookEdit"}
# "git commit" at the start of a command or after ; & | ( — not inside another word.
GIT_COMMIT = re.compile(r"(?:^|[;&|\n(])\s*git\s+(?:-[cC]\s+\S+\s+)*commit(?![\w-])")


def logs_dir():
    return Path(os.getenv("CLAUDE_PROJECTS_DIR") or "~/.claude/projects").expanduser()


def missing():
    if not logs_dir().is_dir():
        return f"No Claude Code logs found at {logs_dir()}"


def project_name(folder):
    # A git worktree belongs to the project it was made from.
    return Path(folder.split("/.claude/worktrees/")[0]).name or "unknown"


def blocks(record):
    content = (record.get("message") or {}).get("content")
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def is_prompt(record):
    """True for something you typed, not a tool result or a message from the system."""
    if record["type"] != "user" or any(record.get(key) for key in ("isMeta", "isSidechain", "isCompactSummary")):
        return False
    if (record.get("origin") or {}).get("kind", "human") != "human":
        return False
    content = (record.get("message") or {}).get("content")
    if isinstance(content, str):
        return not content.startswith(("<", "[Request interrupted"))
    texts = [block.get("text", "") for block in blocks(record) if block.get("type") == "text"]
    return bool(texts) and not texts[0].startswith(("<", "[Request interrupted"))


def convert(lines):
    """Turn the lines of one log file into events."""
    records = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue  # a half-written last line
        if record.get("type") in ("user", "assistant") and record.get("uuid") and record.get("timestamp"):
            records.append(record)

    # Tool calls that failed or were refused don't count as edits or commits.
    failed = {block.get("tool_use_id") for record in records for block in blocks(record) if block.get("is_error")}

    events = []
    for record in records:
        files, commits = [], 0
        for block in blocks(record):
            if block.get("type") != "tool_use" or block.get("id") in failed:
                continue
            tool_input = block.get("input") or {}
            if block.get("name") in EDIT_TOOLS:
                path = tool_input.get("file_path") or tool_input.get("notebook_path")
                if path:
                    files.append(path)
            elif block.get("name") == "Bash":
                commits += len(GIT_COMMIT.findall(tool_input.get("command", "")))
        events.append({
            "external_id": record["uuid"],  # resumed sessions copy old messages; same id = same message
            "started_at": record["timestamp"],
            "kind": "message",
            "title": project_name(record.get("cwd", "")),
            "data": {"session": record.get("sessionId"), "prompt": is_prompt(record),
                     "files": files, "commits": commits},
        })
    return events


def fetch(since):
    events = []
    for path in logs_dir().rglob("*.jsonl"):  # includes subagent logs
        with open(path, errors="ignore") as file:
            events += convert(file)
    return [], events
