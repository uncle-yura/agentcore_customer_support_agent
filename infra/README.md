# Infrastructure and operator runbook

`infra/` is the single Terraform root. Terraform is pinned to 1.17.3 and AWS provider 6.75.0, uses **local state**, and restricts the named deployment profile to `account_id` in `us-east-1`. The model is `us.anthropic.claude-haiku-5-5`; the named Runtime endpoint is `smoke`. No deployment or cloud evidence is implied by these instructions. Only an authorized operator should run AWS apply, smoke tests, or destroy. Use synthetic data only; never commit credentials, tokens, state, plans, or personal data.

## Preflight, plan, and apply

From the repository root, copy the [example inputs](agent.auto.tfvars.example) **only if** `infra/agent.auto.tfvars` does not already exist: `cp -n infra/agent.auto.tfvars.example infra/agent.auto.tfvars`. Replace the example `account_id`, `deploy_profile` (not `default`) and `project_name` with values for your sandbox. `fixture_directory` defaults to `../fixtures`; `cognito_callback_url` defaults to `http://localhost:3000/callback` for local testing only. Check the account and caller before planning: `aws configure list-profiles` and `aws sts get-caller-identity --profile <deploy-profile> --region us-east-1`. Confirm access, quotas, Bedrock model availability and costs in the target account. Review the plan for changes to fixtures, client/endpoint authentication, IAM and policy before applying; retain the **same local state** across updates. Do not apply a stale saved plan or use `agentcore deploy` alongside this Terraform root.

Package current source before planning; `scripts/package-runtime.sh` requires a Python 3.13 virtual environment, `uv`, and the pinned `requirements.txt`. It creates `.build/runtime.zip` with the executable ADOT `bin/opentelemetry-instrument` launcher. `scripts/package-tools.sh` creates three Lambda ZIPs. Run from the repository root:

```sh
sh scripts/package-runtime.sh
sh scripts/package-tools.sh
.build/test-venv/bin/python -m unittest discover -s tests -v
.build/bin/terraform -chdir=infra init
.build/bin/terraform -chdir=infra fmt -check
.build/bin/terraform -chdir=infra validate
.build/bin/terraform -chdir=infra plan -out=reviewed.tfplan
.build/bin/terraform -chdir=infra show reviewed.tfplan
# Operator only, after checking the saved plan and account:
.build/bin/terraform -chdir=infra apply reviewed.tfplan
```

The packaging scripts write to `.build/`; create/install the local tools and test environment if missing. Offline tests and `validate` do not establish cloud status. The project bucket blocks public access and uses S3 SSE-S3; Terraform manages customer/order fixtures and ZIP artifacts, **not** refund test fixtures or refund records. Review IAM grants before apply: Runtime reads its artifact and customer profiles, invokes Gateway and uses Memory; Gateway invokes the tool Lambdas; the refund Lambda reads orders and existing refunds and can create refunds only with `s3:if-none-match = "*"`. The Runtime tracing role includes X-Ray permissions and account-wide `logs:PutResourcePolicy` (`Resource = "*"`, because it has no resource-level IAM scope). Do not grant buyers direct Runtime container, Gateway, Lambda or S3 access.

## Cognito buyer identity and rollout

Buyers use Cognito managed login with OAuth 2.0 authorization code + S256 PKCE. The public buyer client has no secret, allows `openid support-agent/invoke`, and issues 10-minute access tokens; self-registration is disabled. Runtime's AgentCore JWT authorizer checks issuer, client and scope before forwarding. Runtime uses the validated Cognito `sub` as both customer ID and Memory actor and checks `customers/<sub>.json` before model invocation; the Lambdas use propagated trusted metadata for record ownership, not model-supplied IDs. Runtime calls the IAM-authenticated Gateway over SigV4. Refunds record the actor, customer ID and order ID.

Set `cognito_callback_url` to the **exact** OAuth redirect URI, rebuild both ZIP types and review/apply the plan. No frontend is deployed here; use a client that checks `state` and PKCE. Confirm that `smoke` references the intended JWT-enabled Runtime version. Terraform creates the Cognito pool and client, but no buyer users; self-registration is disabled. Before signing in, have an authorized operator create a synthetic test user in that pool (for example, with Cognito's admin user creation flow), set up their login, and read the user's actual Cognito `sub`. Cognito assigns the `sub`; do not assume it matches a checked-in fixture ID. If it differs, rename the relevant `fixtures/customers/<sub>.json` file and update the associated `fixtures/orders/*.json` records to use the actual `sub`; review/apply the Terraform plan so S3 contains `customers/<sub>.json` and the matching orders before testing. Follow the same steps for additional buyers. Terraform uploads only customers and orders, not local refund test cases. Do not put secrets or real customer data in fixtures.

## Get an access token with curl

From the repository root in **Bash or Zsh**, with `.build/bin/terraform`, `.build/test-venv/bin/python`, `jq`, OpenSSL and `curl` available, set `COGNITO_REDIRECT_URI` only if it differs from the Terraform callback. Source the script (do not execute it):

```sh
# COGNITO_REDIRECT_URI='http://localhost:3000/callback'  # exact configured URI if different
source scenarios/get-buyer-token.sh
export ACCESS_TOKEN  # required by child Bash scenario scripts
```

Open the printed login URL, sign in, and paste the **full callback URL** from the address bar. A local callback without a listener may show a browser connection error while the URL still contains `code` and `state`. The script builds a fresh PKCE challenge and state, validates the callback, exchanges the single-use code, and sets `ACCESS_TOKEN` in the same shell; export it before running scenario scripts in child processes. On failure, start a new login and check the redirect URI/verifier. Never print or log the token, run `set -x`, or use an ID token in place of the access token. See [AgentCore inbound JWT authentication](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html).

## Tracing and policy evidence

Runtime starts via `opentelemetry-instrument` and exports Strands/OpenTelemetry spans through ADOT. Terraform sets `AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true` to prevent extracting prompt/model/tool payload content into spans, `UNIFIED_TRACES_DESTINATION_ENABLED=true` for Runtime span delivery, and `OTEL_LOGS_EXPORTER=none` to disable the separate OTLP log exporter (not tracing). Verify the Runtime ZIP contains both the launcher and ADOT packages. Standard Runtime CloudWatch stdout/stderr logs remain independent.

Terraform manages Runtime log groups (3-day retention) and permissions, **not** account/Region CloudWatch Transaction Search or AgentCore console tracing switches. Before collecting evidence, get approval to review/enable CloudWatch **Application Signals / Transaction Search**, structured span ingestion, and X-Ray trace-segment delivery to CloudWatch Logs in the intended Region; these account settings can incur charges. In the AgentCore console enable tracing for the Runtime and **separately** for the Gateway (Gateways → select Gateway → Tracing → Edit → Enable → Save); Memory tracing is a third separate switch if Memory spans are needed. A Gateway “Tracing not enabled” banner means Runtime ADOT does not enable Gateway delivery. Gateway application log delivery is a different, optional **Log delivery → Add → CloudWatch Logs** setting; assess prompt/tool-body exposure, permissions, retention and cost first.

After the reviewed apply, invoke `smoke` with a **read-only tool request** and verify fresh Runtime spans in `/aws/bedrock-agentcore/runtimes/<agent-runtime-id>-smoke` (`spans` stream) and Gateway spans in `aws/spans`. Use Transaction Search to correlate trace/span IDs and sanitized request IDs; if missing, check Region, sampling, delivery, permissions and the current Runtime version. Gateway APPLICATION_LOGS do **not** contain policy authorization decisions or denied tool request/response records: use policy telemetry (metrics/spans) or documented policy evaluation evidence. Enabling tracing later does not backfill calls. Local mock drills do not produce AWS traces; see [operator evidence scenarios](../scenarios/README.md). Do not set up a paid X-Ray trail or CloudTrail Lake for this runbook.

Export troubleshooting: an OTLP logs HTTP 400 for a missing stream concerns the separate log exporter, not the trace exporter; a duplicate logging-handler warning is separate. For span HTTP 403, check live Runtime role X-Ray permissions in `iam.tf`, Transaction Search and delivery in the correct Region, any permissions boundary/SCP, and whether `smoke` references the updated version; try a fresh session before broadening IAM.

## Refund contract and operator smoke test

`refund_customer(order_id, amount_cents)` records a **simulated** refund, not a payment. `order_id` must be a lowercase UUID and `amount_cents` an integer from 1 to 100000 ($1,000). The Lambda rejects model-supplied `customer_id`, validates the trusted buyer identity, stored order ownership, refundable flag and order total, and writes `refunds/<customer-id>/<order-id>.json`. The customer + order is the business idempotency key; there is **no operation ID** in the key. Invocation IDs are for correlation only. It stores a normalized request and stable refund ID with conditional S3 `PutObject` (`IfNoneMatch="*"`); a duplicate with the same amount returns the original result, a changed amount conflicts without overwriting. Transient S3 write failures have a bounded retry budget with backoff/jitter; validation, authorization and idempotency conflicts are not retried. `fixtures/refunds/*.json` are local test data, not deployed refund objects. Offline refund and failure-drill tests cover invalid inputs, cross-buyer access, cap, concurrent duplicates/lost responses and exhausted retries; a model refusal alone is not evidence of Cedar or Lambda enforcement.

Gateway policy is configured in `ENFORCE` mode with intended read grants, a refund allow for in-range integer cents and an explicit over-limit deny; Lambda also enforces the cap. The MCP schema does **not** impose the cap before Cedar can evaluate a well-formed over-limit request. Do not give Runtime or buyers direct refund-prefix write or Lambda invocation rights. For a live Cedar denial, capture a policy `AuthorizeAction` span for an over-limit request under the Runtime IAM principal, with no Lambda invocation or S3 write. A Guardrail or model refusal before Gateway is not evidence of a Cedar decision.

After deploying the intended Runtime, Gateway policy and buyer fixtures, get `ACCESS_TOKEN` above. From the repository root in the **same Bash shell**, start read-only:

```sh
SESSION_ID=$(uuidgen)
ACCESS_TOKEN="$ACCESS_TOKEN" SESSION_ID="$SESSION_ID" bash scenarios/smoke-agent.sh
ACCESS_TOKEN="$ACCESS_TOKEN" SESSION_ID="$SESSION_ID" bash scenarios/smoke-agent.sh 'What is the status of my order ORDER_UUID?'
bash scenarios/smoke-agent.sh --no-token
```

Expect an `answer` for a valid buyer; no token should be rejected before the model. If Runtime reports `Buyer access denied`, check for `customers/<sub>.json`. Keep the same session for follow-ups; use a new session and a second buyer's token to verify cross-buyer isolation. Check own-order access, rejection of another buyer's order, and a valid eligible refund at or below both order total and 100000 cents. Verify the stored record's actor/customer/order with approved operator credentials, not the buyer token. Repeating the same buyer/order/amount in a **new session** should yield the same refund ID and only one object; a changed amount must conflict. Over-limit amounts (100001 and 500000 cents) and cross-buyer refunds must not create objects. Check the baseline and inspect the **full** buyer refund prefix, not just one `head-object`; correlate sanitized policy decisions, Lambda invocations, request/trace IDs, UTC time and S3 keys. Policy DENY with no Lambda invocation requires policy telemetry, not just the model answer. Use the [operator scenarios](../scenarios/README.md) for test order IDs and evidence limits. `unset ACCESS_TOKEN` when done.

## Cleanup and security boundary

Keep cloud actions operator-run. Before teardown inventory Terraform-owned and service-created resources (including any default endpoint/log groups), S3 artifacts and **non-Terraform refund records**, Memory data, Gateway/Policy, Lambdas, Runtime endpoints, IAM, and tracing/log deliveries. Review account and the destroy plan, then apply **that** saved plan:

```sh
.build/bin/terraform -chdir=infra plan -destroy -out=reviewed-destroy.tfplan
.build/bin/terraform -chdir=infra show reviewed-destroy.tfplan
# Operator only, after review:
.build/bin/terraform -chdir=infra apply reviewed-destroy.tfplan
```

A nonempty bucket (including refunds or artifacts) can block destroy; inspect and delete only confirmed project-owned objects with approved operator credentials before retrying. Verify deletion by resource names/ARNs as well as tags; check remaining log groups/delivery and billable telemetry. Retain local state until verification, then securely remove local state, plan and build artifacts; do not blindly delete non-project files. CloudTrail's built-in 90-day Event History does not require a paid trail; do not leave billable project data or telemetry behind. These are verification steps, not a claim that cleanup or cloud acceptance has happened.
