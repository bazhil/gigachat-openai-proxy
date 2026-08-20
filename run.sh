#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -U pip
  .venv/bin/pip install -e .
fi

has_key="${GIGACHAT_CREDENTIALS:-}${GIGACHAT_API_KEY:-}${GIGACHAT_AUTHORIZATION_KEY:-}"
if [[ -z "$has_key" && ! -f .env && ! -f config.json ]]; then
  echo "Set GIGACHAT_CREDENTIALS (or GIGACHAT_API_KEY), or create .env / config.json." >&2
  exit 1
fi

exec .venv/bin/gigachat-openai-proxy "$@"
