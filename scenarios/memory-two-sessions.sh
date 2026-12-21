#!/usr/bin/env bash
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
SESSION_ID=$(uuidgen)
export SESSION_ID
ask 'Rowan (f418f498-e091-7039-8bce-ee7f8a052b06)' 'My preferred AWS region is eu-west-1.'
ask 'Rowan' 'What AWS region do I prefer?'
printf '\nWaiting for asynchronous Memory extraction (%s seconds)...\n' "${MEMORY_WAIT_SECONDS:-60}"
sleep "${MEMORY_WAIT_SECONDS:-60}"
SESSION_ID=$(uuidgen)
export SESSION_ID
ask 'Rowan, NEW session' 'What is my preferred AWS region?'
