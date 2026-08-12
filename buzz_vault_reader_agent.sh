#!/usr/bin/env bash
set -euo pipefail

# Wrapper for Buzz Desktop → buzz-agent.
# Purpose: provide OPENAI_COMPAT_API_KEY without storing secrets in Buzz custom_harness JSON.
# Supports:
# - Chutes OpenAI-compatible endpoint (preferred for this Vault Reader).
# - OpenAI direct fallback.

if [[ -z "${OPENAI_COMPAT_API_KEY:-}" ]]; then
  if [[ "${BUZZ_VAULT_READER_PROVIDER:-}" == "chutes" || "${OPENAI_COMPAT_BASE_URL:-}" == *"chutes.ai"* ]]; then
    for spec in "chutes-api:chutes" "chutes-api-key:kwame" "CHUTES_API_KEY:kwame"; do
      service="${spec%%:*}"
      account="${spec##*:}"
      if key="$(security find-generic-password -s "$service" -a "$account" -w 2>/dev/null)" && [[ -n "$key" ]]; then
        export OPENAI_COMPAT_API_KEY="$key"
        break
      fi
    done
  elif [[ -n "${OPENAI_API_KEY:-}" ]]; then
    export OPENAI_COMPAT_API_KEY="$OPENAI_API_KEY"
  else
    for service in openai-api-key OPENAI_API_KEY openai OpenAI; do
      if key="$(security find-generic-password -s "$service" -a kwame -w 2>/dev/null)" && [[ -n "$key" ]]; then
        export OPENAI_COMPAT_API_KEY="$key"
        break
      fi
    done
  fi
fi

exec /Applications/Buzz.app/Contents/MacOS/buzz-agent "$@"
