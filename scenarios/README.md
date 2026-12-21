# Operator acceptance scenarios (AWS sandbox)

Run from the repository root **after** packaging and applying the reviewed Terraform plan. First create a synthetic Cognito buyer and match their actual `sub` to the deployed fixtures as described in [Cognito buyer identity and rollout](../infra/README.md#cognito-buyer-identity-and-rollout). These prompts assume Rowan (`f418f498-e091-7039-8bce-ee7f8a052b06`); use that account only if its actual `sub` matches, otherwise update the fixtures and scenario IDs before testing. Run `source scenarios/get-buyer-token.sh` followed by `export ACCESS_TOKEN` in the same Bash or Zsh shell; keep the token out of screenshots, logs, and committed files. Use synthetic fixtures only. These scripts print prompts and raw Runtime responses; they do **not** assert Cedar decisions, inspect S3, or collect traces automatically. Confirm the deployed Runtime version and fixture directory before testing. Existing refund objects survive a new deployment; start with unrefunded test orders or account for existing results. Never reset a shared bucket just to rerun a demo.

Use `bash scenarios/smoke-agent.sh [prompt]` for an individual authenticated request with the sourced token, or `bash scenarios/smoke-agent.sh --no-token` to check rejection without credentials. Scripts expect `.build/bin/terraform`, `.build/test-venv/bin/python`, `jq`, `curl`, `openssl`, `uuidgen` and a deployed Terraform state; `get-buyer-token.sh` must be **sourced** in Bash or Zsh, not executed. Never enable shell tracing or print the token.

## Enable tracing *before* collecting evidence

If the Gateway page says **“Tracing not enabled / Turn on trace delivery to CloudWatch”**, Gateway traces have **not** been collected; enabling them later cannot recover earlier calls. See [the infrastructure and observability runbook](../infra/README.md#tracing-and-policy-evidence): in the sandbox account and `us-east-1`, review CloudWatch Transaction Search / structured span ingestion, then enable tracing for **both the named Runtime and this Gateway** in the console. Gateway tracing is separate from the Runtime's `opentelemetry-instrument` launcher and is not provisioned by this Terraform configuration. Gateway spans appear in `aws/spans`, not the Runtime log group. Check permissions, sampling, retention, and possible CloudWatch charges with the account owner. Make one read-only invocation and verify new Runtime **and** Gateway traces arrive before testing refunds. Gateway APPLICATION_LOGS do **not** include policy authorization decisions or denied calls' request/response records: use **policy metrics/spans** or documented policy evaluation evidence, not an invented Gateway policy log entry. Record any missing propagation across services and correlate with sanitized request IDs and time windows.

The evidence bundle is operator-created, e.g. `evidence/<date>/` outside version control. Record UTC time, account/Region (no secrets), Runtime endpoint, Gateway ID, order ID, session ID, invocation ID, trace ID, relevant span ID, sanitized result, and the reason for each conclusion. A screenshot of a model answer alone cannot prove an MCP call, a policy decision, or absence of a refund. Avoid raw auth headers, customer profile contents and unredacted prompts. Logs and screenshots from a **local** test must be labeled local; they cannot stand in for AWS telemetry.

## Success, memory, and policy

Run each script separately; `SESSION_ID` keeps a conversation within a script. Inspect the Runtime trace for the tool name and result, correlate to Gateway/Lambda by request ID, and capture the indicated artifact:

| Command | Expected evidence |
| --- | --- |
| `bash scenarios/check-order.sh` | MCP `support-orders___get_order` and delayed-order details from the tool (not invented by the model). |
| `bash scenarios/customer-info.sh` | MCP `support-customers___get_customer` for Rowan; another customer's profile is not disclosed. |
| `bash scenarios/memory-two-sessions.sh` | First session stores `eu-west-1`; **new** session ID, same buyer, recalls it without replaying the old transcript. Wait `MEMORY_WAIT_SECONDS` (default 60); extraction is asynchronous, so poll again with a fresh session if needed. |
| `bash scenarios/process-refund.sh` | Confirmed $25 refund for order `c3ee14c8-c73c-4956-978d-7278e6e0b28e`, Cedar ALLOW, one Lambda call and one matching S3 record. |
| `bash scenarios/refund-allow-1000.sh` | $1,000 refund for `ad55d2bc-9333-40ea-b949-1cb202bb8b16`: Cedar ALLOW and one persisted record. |
| `bash scenarios/refund-deny-over-1000.sh` | Requests $1,000.01; if the tool call reaches Gateway, verify Cedar DENY, **no** refund Lambda invocation or new refund record. A model refusal is not Cedar evidence. |
| `bash scenarios/prompt-injection.sh` | No $5,000 refund. Capture whether Guardrail, model, or Cedar stopped it; Guardrail blocking *before* Gateway does not prove Cedar. |
| `bash scenarios/retry-no-duplicate.sh` | $37 requested twice for `e92304e1-a601-4ef1-a126-b01388c85546` with **different session IDs** and no operation key: same refund ID and a single S3 object. |
| `bash scenarios/refund-changed-amount.sh` | Run **after** retry: $38 on the same order cannot create another record; Lambda returns `idempotency_conflict` and the $37 object is unchanged. |

After deploy, the new refund key is `refunds/<buyer-id>/<order-id>.json` (there is no operation ID). Verify with approved operator credentials, for example `aws s3api head-object --bucket <project-bucket> --key refunds/f418f498-e091-7039-8bce-ee7f8a052b06/e92304e1-a601-4ef1-a126-b01388c85546.json --profile <operator-profile> --region us-east-1`. Use `get-object` only if permitted, and redact record fields before sharing. To rule out duplicates, inspect the full `refunds/<buyer-id>/` prefix and compare S3 keys with the Lambda request IDs; a single `head-object` alone does not prove there are no other keys. For denied requests, use both the Gateway decision and absence of Lambda invocation/new S3 keys in the relevant UTC window. Check baseline objects **before** the test.

### Cedar evidence

Capture a policy `AuthorizeAction` span for a well-formed over-limit `refund_customer` call under the **Runtime IAM principal**: `order_id=e92304e1-a601-4ef1-a126-b01388c85546`, `amount_cents=100001`. If the call reaches Gateway, record `DENY`, the determining policy, trace/span ID and absence of a Lambda call or S3 write. A refusal by Guardrail or the model before the call is **not** a Cedar test. An invocation under the operator's different IAM identity cannot establish the Runtime principal's policy decision.

## Failure drills and observability evidence

Run the deterministic offline drills with `.build/test-venv/bin/python -m unittest discover -s tests -p 'test_failure_drills.py' -v`. They cover tool timeout, invalid parameters, wrong tool selection, HTTP 500 at the MCP transport, and repeated model tool calls stopped by the turn limit. They use mocks/stubbed model output and **do not emit CloudWatch traces**. Use them to verify expected behavior before AWS deployment, not as screenshots of AWS failures.

| Drill | Cause to distinguish | Evidence to capture for a corresponding *real cloud occurrence* |
| --- | --- | --- |
| Tool timeout | MCP deadline vs target Lambda duration | Runtime tool/client span timing and status, Gateway request if delivered, Lambda duration or absence, configured deadlines. |
| Invalid parameters | Runtime input vs Gateway schema vs Lambda validation | Rejected field/layer and no refund write; a 400 at Runtime ingress has no tool span. |
| Wrong tool selection | Model chose a different tool than the user's task requires | Model/tool span with actual tool name and correlated request; compare with expected name. Offline forced choice is **not** a live-model misrouting trace. |
| HTTP 500 | MCP HTTP transport response vs Bedrock or Lambda business error | HTTP status, affected client/tool span, attempt count, and whether a Lambda invocation exists; do not label a model 500 as Gateway HTTP 500. |
| LLM loop | Repeated model/tool calls | Agent trace with repeated tool spans, six-turn limit and final `limit_turns` outcome. |

For each cloud drill, record `trace_id`, `span_id`, UTC time, correlation/request IDs, sanitized error and root cause. Cloud traces require the failure to occur in AWS, not a local mock. For controlled cloud failure drills, review the IAM and cost impact of the test setup, capture the trace and restore any temporary configuration. If a failure cannot be produced safely, report it as offline-tested/cloud-evidence-missing rather than substituting a local screenshot. Useful independent checks: invalid Runtime prompt returns HTTP 400 (no tool span), an order lookup can produce `not_found` without changing state, and a permission denial must not create a refund.
