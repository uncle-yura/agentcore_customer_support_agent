#!/usr/bin/env bash
set -euo pipefail

headers=(-H 'Content-Type: application/json')

if [[ ${1:-} == --no-token ]]; then
  shift
else
  headers+=(-H "Authorization: Bearer ${ACCESS_TOKEN:?Obtain the buyer access token first}")
fi
if (( $# > 1 )); then
  printf 'Usage: bash scenarios/smoke-agent.sh [--no-token] [prompt]\n' >&2
  exit 2
fi

infra=$(dirname -- "${BASH_SOURCE[0]}")/../infra
runtime_arn=$(./.build/bin/terraform -chdir="$infra" output -raw runtime_arn)
qualifier=$(./.build/bin/terraform -chdir="$infra" output -raw runtime_endpoint_name)
encoded_arn=$(jq -rn --arg arn "$runtime_arn" '$arn | @uri')
region=$(cut -d: -f4 <<< "$runtime_arn")
session_id=${SESSION_ID:-$(uuidgen)}
prompt=${1:-What can you help with? Do not perform any refunds.}
payload=$(jq -cn --arg prompt "$prompt" '{prompt: $prompt}')

curl --silent --show-error --fail-with-body \
  "https://bedrock-agentcore.$region.amazonaws.com/runtimes/$encoded_arn/invocations?qualifier=$qualifier" \
  "${headers[@]}" \
  -H "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id: $session_id" \
  --data-binary "$payload"
