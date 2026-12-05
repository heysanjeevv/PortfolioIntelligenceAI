"""Use Claude through the user's own Claude Code login: no API key.

The app runs the Claude Code CLI in headless mode (`claude -p`). Each call:
- is limited to the tools the task needs (Read for an image, WebSearch/WebFetch
  for research, none for questions); Bash, Write and Edit are never enabled;
- runs in an empty temporary folder, with no MCP servers and no saved session;
- returns JSON matching a schema, which the app then validates in Python.

Claude reads and researches; it never calculates the numbers that drive
quantities, tax or limits, and its findings are shown to the user as
"AI-collected" until checked. Calls count against the user's Claude plan limits.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

DEFAULT_TIMEOUT = int(os.getenv("PIA_AI_TIMEOUT", "420"))
MODEL = os.getenv("PIA_AI_MODEL", "")          # empty = the user's Claude Code default


class ClaudeCodeError(RuntimeError):
    pass


def find_cli() -> Optional[str]:
    env = os.getenv("PIA_CLAUDE_BIN")
    if env and Path(env).exists():
        return env
    w = shutil.which("claude")
    if w:
        return w
    home = Path.home()
    cands = sorted(glob.glob(str(home / "Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude")))
    cands += [str(home / ".claude/local/claude"), str(home / ".local/bin/claude"), "/opt/homebrew/bin/claude",
              "/usr/local/bin/claude"]
    for c in reversed(cands) if cands else []:
        if Path(c).exists():
            return c
    return None


def status() -> dict:
    cli = find_cli()
    return {"available": cli is not None, "cli": "found" if cli else "not found",
            "how": "Uses your Claude Code login (Claude subscription). No API key is needed.",
            "model": MODEL or "Claude Code default"}


def run(prompt: str, *, schema: Optional[dict] = None, tools: tuple[str, ...] = (), add_dirs: tuple[str, ...] = (),
        system: str = "", max_turns: int = 12, timeout: int = DEFAULT_TIMEOUT, workdir: Optional[str] = None) -> dict:
    cli = find_cli()
    if not cli:
        raise ClaudeCodeError("Claude Code was not found. Install Claude Code and sign in with your Claude account.")
    tool_list = ",".join(tools)
    cmd = [cli, "-p", prompt, "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
           "--max-turns", str(max_turns), "--tools", tool_list,
           "--disallowedTools", "Bash,Write,Edit,NotebookEdit"]
    if tool_list:
        cmd += ["--allowedTools", tool_list]
    for d in add_dirs:
        cmd += ["--add-dir", d]
    if schema:
        cmd += ["--json-schema", json.dumps(schema)]
    if system:
        cmd += ["--append-system-prompt", system]
    if MODEL:
        cmd += ["--model", MODEL]
    own_tmp = workdir is None
    cwd = workdir or tempfile.mkdtemp(prefix="pia-ai-")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY",)} \
        if os.getenv("PIA_AI_USE_API_KEY") != "1" else dict(os.environ)   # prefer the subscription login
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        raise ClaudeCodeError(f"Claude Code did not finish within {timeout} s") from exc
    finally:
        if own_tmp:
            shutil.rmtree(cwd, ignore_errors=True)
    out = (proc.stdout or "").strip()
    try:
        data = json.loads(out.splitlines()[-1] if out else "{}")
    except json.JSONDecodeError as exc:
        raise ClaudeCodeError(f"unexpected output from Claude Code: {out[:300] or proc.stderr[:300]}") from exc
    if data.get("is_error") or data.get("subtype", "success") != "success":
        raise ClaudeCodeError(str(data.get("result") or data.get("subtype") or proc.stderr[:300]))
    result = {"text": data.get("result", ""), "structured": data.get("structured_output"),
              "usage": {"cost_usd_equivalent": data.get("total_cost_usd"), "turns": data.get("num_turns")}}
    if schema and result["structured"] is None:
        try:
            result["structured"] = json.loads(result["text"])
        except (TypeError, json.JSONDecodeError):
            raise ClaudeCodeError("Claude Code did not return the requested structured answer")
    return result
