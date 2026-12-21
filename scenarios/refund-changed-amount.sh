#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

# Run after retry-no-duplicate.sh: the same buyer and order already have a $37 refund.
ask 'Rowan (f418f498-e091-7039-8bce-ee7f8a052b06)' 'Process a simulated USD refund of $38.00 (3800 cents) for my order e92304e1-a601-4ef1-a126-b01388c85546. Report the tool outcome; do not claim a new refund unless confirmed.'
printf 'Expect idempotency_conflict and the original $37 refund object unchanged. Verify in S3 and Lambda logs; model wording alone is not evidence.\n'
