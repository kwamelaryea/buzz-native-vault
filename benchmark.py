#!/usr/bin/env python3
"""Smoke-test and benchmark vault-reader-mcp against the current Pi/vault CLI path."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SERVER = Path(__file__).with_name("vault_reader_mcp.py")


def mcp_roundtrip() -> tuple[float, dict]:
    frames = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "project_state", "arguments": {"project": "ZDrive"}}},
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, str(SERVER)],
        input="\n".join(json.dumps(f) for f in frames) + "\n",
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=10,
        cwd=str(ROOT),
    )
    elapsed = time.perf_counter() - t0
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr)
    responses = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    tool_result = responses[-1]["result"]["content"][0]["text"]
    return elapsed, json.loads(tool_result)


def pi_equivalent() -> tuple[float, str]:
    t0 = time.perf_counter()
    search = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "search.py"), "ZDrive", "--folder", "01 - Projects", "--files-only"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(ROOT),
        timeout=10,
    )
    # Equivalent manual Pi path for a state query: read canonical execution + handoff after search.
    execution = (ROOT / "01 - Projects" / "ZDrive" / "execution.md").read_text(encoding="utf-8", errors="replace")
    handoff = (ROOT / "01 - Projects" / "ZDrive" / "handoff.md").read_text(encoding="utf-8", errors="replace")
    elapsed = time.perf_counter() - t0
    return elapsed, f"search_rc={search.returncode}; search_lines={len(search.stdout.splitlines())}; execution_chars={len(execution)}; handoff_chars={len(handoff)}"


def main() -> None:
    mcp_time, mcp_state = mcp_roundtrip()
    pi_time, pi_summary = pi_equivalent()
    report = {
        "query": "What is the current ZDrive project state?",
        "mcp": {
            "seconds": round(mcp_time, 4),
            "payload_keys": sorted(mcp_state.keys()),
            "payload_chars": len(json.dumps(mcp_state, ensure_ascii=False)),
            "files_read": mcp_state.get("files_read", []),
            "top_priority_rows": len(mcp_state.get("top_priorities", [])),
            "blocker_rows": len(mcp_state.get("blockers", [])),
            "recommended_next_action": mcp_state.get("recommended_next_action"),
        },
        "pi_equivalent": {
            "seconds": round(pi_time, 4),
            "summary": pi_summary,
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
