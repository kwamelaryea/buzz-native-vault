#!/usr/bin/env python3
"""Read-only MCP server for Kwame's Data Vault.

Implements a tiny stdio JSON-RPC MCP surface for Buzz's buzz-agent:
- project_state(project)
- vault_search(query, project?)
- vault_read(path, start?, end?)

No shell passthrough. No writes. All paths are constrained to VAULT_ROOT.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

VAULT_ROOT = Path(os.environ.get("VAULT_ROOT", "/Users/kwamelaryea/Documents/Data Vault")).resolve()
PROJECTS_ROOT = VAULT_ROOT / "01 - Projects"
MAX_READ_CHARS = int(os.environ.get("VAULT_READER_MAX_READ_CHARS", "20000"))
MAX_SEARCH_LINES = int(os.environ.get("VAULT_READER_MAX_SEARCH_LINES", "80"))

PROJECT_ALIASES = {
    "zdrive": "ZDrive",
    "zdrivex": "ZDrive",
    "zdrive x": "ZDrive",
    "obsydian": "Obsydian",
    "hl flush bot": "HL Flush Bot",
    "hyperliquid flush bot": "HL Flush Bot",
    "hyperliquid bot": "HL Flush Bot",
    "bull or bear": "Bull or Bear",
    "bob": "Bull or Bear",
    "chief of staff": "Chief of Staff Automation",
    "chief of staff automation": "Chief of Staff Automation",
    "buzz native vault reader architecture": "Chief of Staff Automation",
    "nerve center": "Nerve Center",
    "kwameos": "Nerve Center",
}

STATUS_RE = re.compile(r"(✅|⏳|🔄|🚫|❌|🟡|🟢|🔴|⚠️|Done|Pending|In Progress|Blocked)", re.I)
BLOCKER_RE = re.compile(r"\b(blocked|blocker|blockers|open|pending|not yet|needs|must|unresolved|failed|gap)\b", re.I)
NEXT_RE = re.compile(r"\b(next|start here|gate|priority|priorities|now unblocked|start)\b", re.I)
PENDING_STATUS_RE = re.compile(r"(⏳|🔄|🚫|❌)")


def _reply(id_: Any, result: Any = None, error: Any = None) -> None:
    msg: dict[str, Any] = {"jsonrpc": "2.0", "id": id_}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _tool_text(payload: Any, is_error: bool = False) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _safe_path(path: str) -> Path:
    candidate = (VAULT_ROOT / path).resolve() if not path.startswith(str(VAULT_ROOT)) else Path(path).resolve()
    if candidate != VAULT_ROOT and VAULT_ROOT not in candidate.parents:
        raise ValueError("path escapes VAULT_ROOT")
    if not candidate.exists() or not candidate.is_file():
        raise FileNotFoundError(str(candidate))
    return candidate


def _rel(path: Path) -> str:
    return str(path.resolve().relative_to(VAULT_ROOT))


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _read_lines(path: Path, start: int | None = None, end: int | None = None) -> dict[str, Any]:
    lines = _read_text(path).splitlines()
    total = len(lines)
    s = max(1, start or 1)
    e = min(total, end or total)
    selected = lines[s - 1 : e]
    text = "\n".join(selected)
    truncated = False
    if len(text) > MAX_READ_CHARS:
        text = text[:MAX_READ_CHARS] + "\n...[truncated by VAULT_READER_MAX_READ_CHARS]"
        truncated = True
    return {"path": _rel(path), "start": s, "end": e, "total_lines": total, "truncated": truncated, "text": text}


def _canonical_project(project: str) -> Path:
    key = re.sub(r"\s+", " ", project.strip().lower())
    name = PROJECT_ALIASES.get(key, project.strip())
    candidate = PROJECTS_ROOT / name
    if candidate.exists() and candidate.is_dir():
        return candidate.resolve()

    # Deterministic fallback: exact case-insensitive folder match only.
    for child in PROJECTS_ROOT.iterdir():
        if child.is_dir() and child.name.lower() == key:
            return child.resolve()
    raise FileNotFoundError(f"Unknown project: {project}")


def _last_handoff_entry(text: str) -> str:
    matches = list(re.finditer(r"^## Session\b.*$", text, flags=re.M))
    if not matches:
        return text[-MAX_READ_CHARS:]
    return text[matches[-1].start() :]


def _extract_table_rows(text: str) -> list[str]:
    """Return active/current task rows, filtering completed archive noise."""
    rows: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or "---" in stripped:
            continue
        if not STATUS_RE.search(stripped):
            continue
        # For state queries, default to unfinished/rule rows. Completed rows are usually archive noise.
        if "✅" in stripped and not any(token in stripped.lower() for token in ("stale", "superseded", "rule")):
            continue
        rows.append(stripped)
    return rows[:30]


def _priority_rows(rows: list[str], limit: int = 8) -> list[str]:
    """Rank execution rows by now-value, not board order.

    Strongest signals:
    - validation/WTP/growth anomalies/current distribution work
    - explicit blockers/pending statuses
    Weaker signals:
    - long-horizon roadmap rows like schema/MCP/x402 unless surfaced by latest handoff.
    """
    high = ("wtp", "validation", "beta users", "telegram", "shortlink", "/chat", "ga4", "linkedin", "production deploy", "growth")
    medium = ("block", "pending", "gate", "open", "audit", "conversion", "purchase", "wallet")
    low = ("agent_state", "agent state", "mcp server layer", "x402", "bazaar", "org tier", "routing layer", "subscription")

    def score(row: str) -> int:
        l = row.lower()
        s = 0
        if any(k in l for k in high):
            s += 100
        if any(k in l for k in medium):
            s += 30
        if PENDING_STATUS_RE.search(row):
            s += 20
        if "🚫" in row or "❌" in row:
            s += 40
        if any(k in l for k in low):
            s -= 60
        if "✅" in row:
            s -= 80
        return s

    return [row for row in sorted(rows, key=score, reverse=True) if score(row) > -20][:limit]


def _section(text: str, heading: str) -> str:
    m = re.search(rf"^### {re.escape(heading)}\s*$", text, flags=re.M | re.I)
    if not m:
        return ""
    nxt = re.search(r"^### ", text[m.end() :], flags=re.M)
    end = m.end() + nxt.start() if nxt else len(text)
    return text[m.end() : end].strip()


def _bullets(section: str, pattern: re.Pattern[str] | None = None, limit: int = 12) -> list[str]:
    out: list[str] = []
    for line in section.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("- ", "* ", "> ")):
            if pattern is None or pattern.search(stripped):
                out.append(stripped)
        elif pattern is not None and pattern.search(stripped) and len(stripped) < 220:
            out.append(stripped)
        if len(out) >= limit:
            break
    return out


def project_state(project: str, detail: str = "compact") -> dict[str, Any]:
    if detail not in ("compact", "full"):
        raise ValueError('detail must be "compact" or "full"')

    folder = _canonical_project(project)
    files_read: list[str] = []
    texts: dict[str, str] = {}
    for filename in ("AGENTS.md", "execution.md", "handoff.md"):
        path = folder / filename
        if path.exists() and path.is_file():
            files_read.append(_rel(path))
            text = _read_text(path)
            texts[filename] = _last_handoff_entry(text) if filename == "handoff.md" else text

    execution = texts.get("execution.md", "")
    handoff = texts.get("handoff.md", "")
    done = _section(handoff, "Done")
    decisions = _section(handoff, "Decisions")
    blockers = _section(handoff, "Blockers")
    start_here = _section(handoff, "Start here next session")
    context_dump = _section(handoff, "Context dump")
    combined = "\n".join([execution, handoff])

    current_rows = _extract_table_rows(execution)
    next_actions = _bullets(start_here, None, 4)
    blocker_bullets = _bullets(blockers, None, 8)
    handoff_priority_context = next_actions + blocker_bullets
    ranked_rows = _priority_rows(current_rows, 8)

    priorities = (handoff_priority_context + ranked_rows)[:8]
    recommended_next_action = next_actions[0] if next_actions else "UNKNOWN"

    compact_payload = {
        "top_priorities": priorities[:3],
        "files_read": files_read,
        "blockers": blocker_bullets,
        "recommended_next_action": recommended_next_action,
    }

    if detail == "compact":
        return compact_payload

    return {
        "project": folder.name,
        "canonical_path": _rel(folder),
        "files_read": files_read,
        "last_session": {
            "done": _bullets(done, None, 8),
            "decisions": _bullets(decisions, None, 6),
        },
        "current_state": current_rows,
        "top_priorities": priorities[:3],
        "priorities": priorities,
        "blockers": blocker_bullets,
        "recommended_next_action": recommended_next_action,
        "next_actions": next_actions,
        "instruction_to_model": "For 'One next action', quote recommended_next_action exactly. Do not synthesize or invent a new action.",
        "conflicts": _bullets(combined, re.compile(r"\b(conflict|duplicate|stale|wrong|contradict|legacy)\b", re.I), 8),
    }


def vault_search(query: str, project: str | None = None) -> dict[str, Any]:
    if not query.strip():
        raise ValueError("query is required")
    cmd = [sys.executable, str(VAULT_ROOT / "tools" / "search.py"), query]
    if project:
        folder = _canonical_project(project)
        cmd += ["--folder", _rel(folder)]
    proc = subprocess.run(cmd, cwd=str(VAULT_ROOT), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    output = proc.stdout if proc.returncode == 0 else (proc.stdout + proc.stderr)
    lines = output.splitlines()[:MAX_SEARCH_LINES]
    return {"query": query, "project": project, "returncode": proc.returncode, "truncated": len(output.splitlines()) > MAX_SEARCH_LINES, "output": "\n".join(lines)}


def vault_read(path: str, start: int | None = None, end: int | None = None) -> dict[str, Any]:
    return _read_lines(_safe_path(path), start, end)


TOOLS = [
    {
        "name": "project_state",
        "description": "Read canonical project execution/handoff state and return current status, blockers, and next actions. Defaults to compact output; pass detail='full' for the bulky board payload. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "detail": {"type": "string", "enum": ["compact", "full"], "default": "compact"},
            },
            "required": ["project"],
        },
    },
    {
        "name": "vault_search",
        "description": "Bounded search of the Data Vault, optionally scoped to a project. Read-only.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "project": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "vault_read",
        "description": "Read an exact vault file path with optional 1-indexed start/end lines. Read-only and path-confined.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "start": {"type": "integer", "minimum": 1}, "end": {"type": "integer", "minimum": 1}},
            "required": ["path"],
        },
    },
]


def _call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "project_state":
        return _tool_text(project_state(str(args.get("project", "")), str(args.get("detail", "compact"))))
    if name == "vault_search":
        return _tool_text(vault_search(str(args.get("query", "")), args.get("project")))
    if name == "vault_read":
        return _tool_text(vault_read(str(args.get("path", "")), args.get("start"), args.get("end")))
    return _tool_text(f"unknown tool: {name}", True)


def main() -> None:
    for raw in sys.stdin:
        if not raw.strip():
            continue
        try:
            msg = json.loads(raw)
            method = msg.get("method")
            id_ = msg.get("id")
            if id_ is None:
                continue
            if method == "initialize":
                _reply(id_, {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "vault-reader-mcp", "version": "0.1.0"}})
            elif method == "tools/list":
                _reply(id_, {"tools": TOOLS})
            elif method == "tools/call":
                params = msg.get("params", {})
                _reply(id_, _call_tool(params.get("name", ""), params.get("arguments", {}) or {}))
            else:
                _reply(id_, error={"code": -32601, "message": f"method not found: {method}"})
        except Exception as exc:  # Return protocol-visible errors, not stderr-only failures.
            _reply(msg.get("id") if isinstance(locals().get("msg"), dict) else None, _tool_text(str(exc), True))


if __name__ == "__main__":
    main()
