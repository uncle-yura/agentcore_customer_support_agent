#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
: "${ACCESS_TOKEN:?Sign in as the fixture buyer and export ACCESS_TOKEN first}"
SESSION_ID=${SESSION_ID:-$(uuidgen)}
export SESSION_ID

ask() {
  printf '\nSession %s\nBuyer: %s\nPrompt: %s\n' "$SESSION_ID" "$1" "$2"
  bash scenarios/smoke-agent.sh "$2"
  printf '\n'
}
