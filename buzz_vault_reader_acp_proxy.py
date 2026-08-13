#!/usr/bin/env python3
"""ACP proxy for Buzz Vault Reader.

Buzz Desktop does not attach `mcp_command` to custom runtimes. This proxy is an
ACP-speaking shim: it launches bundled buzz-agent, forwards JSON-RPC over stdio,
and injects vault-reader-mcp into `session/new.mcpServers`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

BUZZ_AGENT = "/Applications/Buzz.app/Contents/MacOS/buzz-agent"
VAULT_ROOT = "/Users/kwamelaryea/Documents/Data Vault"
MCP = f"{VAULT_ROOT}/01 - Projects/Chief of Staff Automation/vault-reader-mcp/vault_reader_mcp.py"


def keychain(service: str, account: str) -> str:
    try:
        p = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return p.stdout.strip() if p.returncode == 0 else ""
    except Exception:
        return ""


def child_env() -> dict[str, str]:
    env = os.environ.copy()

    # OpenAI direct is the preferred Vault Reader backend for latency benchmarking.
    env.setdefault("BUZZ_VAULT_READER_PROVIDER", "openai")
    env.setdefault("BUZZ_AGENT_PROVIDER", "openai")
    env.setdefault("BUZZ_AGENT_MODEL", "gpt-5-mini")
    env.setdefault("OPENAI_COMPAT_BASE_URL", "https://api.openai.com/v1")
    env.setdefault("OPENAI_COMPAT_API", "chat")
    env.setdefault("BUZZ_AGENT_MAX_ROUNDS", "2")
    env.setdefault("BUZZ_AGENT_MAX_OUTPUT_TOKENS", "1024")
    env.setdefault("BUZZ_AGENT_MAX_HISTORY_BYTES", "1048576")
    env.setdefault("BUZZ_AGENT_MAX_TOOL_RESULT_TEXT_BYTES", "4000")
    env.setdefault("BUZZ_AGENT_MAX_PARALLEL_TOOLS", "1")
    env.setdefault("BUZZ_AGENT_REQUIRE_REPLY", "0")

    if not env.get("OPENAI_COMPAT_API_KEY"):
        if env.get("BUZZ_VAULT_READER_PROVIDER") == "chutes" or "chutes.ai" in env.get("OPENAI_COMPAT_BASE_URL", ""):
            services = (("chutes-api", "chutes"), ("chutes-api-key", "kwame"))
        else:
            services = (("openai-api-key", "kwame"), ("OPENAI_API_KEY", "kwame"), ("openai", "kwame"), ("OpenAI", "kwame"))
        for service, account in services:
            key = keychain(service, account)
            if key:
                env["OPENAI_COMPAT_API_KEY"] = key
                break

    return env


def inject_mcp(msg: dict[str, Any]) -> dict[str, Any]:
    if msg.get("method") != "session/new":
        return msg
    params = msg.setdefault("params", {})
    servers = params.setdefault("mcpServers", [])
    if not isinstance(servers, list):
        servers = []
        params["mcpServers"] = servers

    # Avoid duplicate injection if client retries/reuses modified frames.
    if not any(s.get("name") == "vault" for s in servers if isinstance(s, dict)):
        servers.append(
            {
                "name": "vault",
                "command": MCP,
                "args": [],
                "env": [{"name": "VAULT_ROOT", "value": VAULT_ROOT}],
            }
        )
    return msg


def pump_child_stdout(child: subprocess.Popen[str]) -> None:
    assert child.stdout is not None
    for line in child.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()


def pump_child_stderr(child: subprocess.Popen[str]) -> None:
    assert child.stderr is not None
    for line in child.stderr:
        sys.stderr.write(line)
        sys.stderr.flush()


def main() -> int:
    if not Path(BUZZ_AGENT).exists():
        print(f"buzz-agent not found: {BUZZ_AGENT}", file=sys.stderr)
        return 127
    if not Path(MCP).exists():
        print(f"vault-reader-mcp not found: {MCP}", file=sys.stderr)
        return 127

    child = subprocess.Popen(
        [BUZZ_AGENT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=child_env(),
    )
    assert child.stdin is not None

    threading.Thread(target=pump_child_stdout, args=(child,), daemon=True).start()
    threading.Thread(target=pump_child_stderr, args=(child,), daemon=True).start()

    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                msg = inject_mcp(json.loads(line))
                out = json.dumps(msg, ensure_ascii=False) + "\n"
            except Exception:
                out = line
            child.stdin.write(out)
            child.stdin.flush()
    finally:
        try:
            child.stdin.close()
        except Exception:
            pass

    return child.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
