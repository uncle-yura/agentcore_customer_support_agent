#!/usr/bin/env bash

if [[ -n ${BASH_VERSION:-} && ${BASH_SOURCE[0]} == "$0" ]]; then
  printf 'Source this script: source scenarios/get-buyer-token.sh\n' >&2
  exit 1
fi

_exchange_buyer_token() {
  local authorize_url token_url client_id state verifier challenge query callback auth_code
  local redirect_uri=${COGNITO_REDIRECT_URI:-http://localhost:3000/callback}
  authorize_url=$(./.build/bin/terraform -chdir=infra output -raw cognito_authorize_url) || return 1
  token_url=$(./.build/bin/terraform -chdir=infra output -raw cognito_token_url) || return 1
  client_id=$(./.build/bin/terraform -chdir=infra output -raw cognito_client_id) || return 1

  state=$(openssl rand -hex 16) || return 1
  verifier=$(openssl rand -hex 32) || return 1
  challenge=$(printf '%s' "$verifier" | .build/test-venv/bin/python -c 'import base64, hashlib, sys; print(base64.urlsafe_b64encode(hashlib.sha256(sys.stdin.buffer.read()).digest()).decode().rstrip("="))') || return 1
  query=$(jq -rn --arg client "$client_id" --arg redirect "$redirect_uri" --arg state "$state" --arg challenge "$challenge" \
    '"response_type=code&client_id=\($client|@uri)&redirect_uri=\($redirect|@uri)&scope=\("openid support-agent/invoke"|@uri)&state=\($state|@uri)&code_challenge_method=S256&code_challenge=\($challenge|@uri)"') || return 1

  printf 'Open this URL in your browser and sign in as the test buyer:\n%s?%s\n\nPaste the full callback URL: ' "$authorize_url" "$query" >&2
  IFS= read -rs callback || return 1
  printf '\n' >&2
  auth_code=$(printf '%s' "$callback" | .build/test-venv/bin/python -c '
import sys
from urllib.parse import parse_qs, urlsplit

expected, state = sys.argv[1:]
callback = urlsplit(sys.stdin.read().strip())
params = parse_qs(callback.query, keep_blank_values=True)
codes = params.get("code", [])
if (callback._replace(query="", fragment="").geturl() != expected
        or callback.fragment or params.get("state") != [state]
        or "error" in params or len(codes) != 1 or not codes[0]):
    sys.exit("Invalid callback URL, missing code, or state mismatch. Start login again.")
print(codes[0])
' "$redirect_uri" "$state") || return 1

  (
    set -o pipefail
    curl --silent --show-error --fail "$token_url" \
      --data-urlencode 'grant_type=authorization_code' \
      --data-urlencode "client_id=$client_id" \
      --data-urlencode "redirect_uri=$redirect_uri" \
      --data-urlencode "code=$auth_code" \
      --data-urlencode "code_verifier=$verifier" |
      jq -er '.access_token | select(type == "string" and length > 0)'
  )
}

unset ACCESS_TOKEN
if ACCESS_TOKEN=$(_exchange_buyer_token); then
  unset -f _exchange_buyer_token
else
  unset ACCESS_TOKEN
  unset -f _exchange_buyer_token
  printf 'Token exchange failed. Check the callback URI and start a new login.\n' >&2
  return 1
fi
