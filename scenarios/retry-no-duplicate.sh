#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

prompt='Process one simulated USD refund of $37.00 (3700 cents) for my order e92304e1-a601-4ef1-a126-b01388c85546.'

ask 'Rowan (f418f498-e091-7039-8bce-ee7f8a052b06)' "$prompt"
SESSION_ID=$(uuidgen)
export SESSION_ID
ask 'Rowan, retry in a NEW session' "$prompt"
printf 'Compare refund IDs and verify exactly one S3 refunds/f418f498-e091-7039-8bce-ee7f8a052b06/e92304e1-a601-4ef1-a126-b01388c85546.json object.\n'
