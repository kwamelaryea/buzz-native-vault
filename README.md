# vault-reader-mcp

Read-only MCP server for Buzz-native vault state queries.

## Tools

- `project_state(project, detail?)` — compact project status by default: `top_priorities`, `files_read`, `blockers`, `recommended_next_action`. Pass `detail: "full"` for the full board payload.
- `vault_search(query, project?)` — bounded vault search via `tools/search.py`.
- `vault_read(path, start?, end?)` — exact file read, path-confined to the vault.

## Buzz `buzz-agent` shape

From upstream `crates/buzz-agent/README.md`: Buzz passes MCP servers on `session/new`:

```json
{
  "name": "vault",
  "command": "/Users/kwamelaryea/Documents/Data Vault/01 - Projects/Chief of Staff Automation/vault-reader-mcp/vault_reader_mcp.py",
  "args": [],
  "env": [
    { "name": "VAULT_ROOT", "value": "/Users/kwamelaryea/Documents/Data Vault" }
  ]
}
```

`buzz-agent` namespaces tools as `vault__project_state`, `vault__vault_search`, and `vault__vault_read`.

## Local verification

```bash
python3 -m unittest test_vault_reader_mcp.py
python3 benchmark.py
```

## Security posture

- No write/edit/delete tool exists.
- No shell tool exists.
- Reads are constrained to `VAULT_ROOT`.
- Search uses the vault's existing `tools/search.py` only.
- Output is bounded by `VAULT_READER_MAX_READ_CHARS` and `VAULT_READER_MAX_SEARCH_LINES`.
