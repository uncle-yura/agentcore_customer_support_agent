# Customer Support Agent on Amazon Bedrock AgentCore

A synthetic customer-support agent on **AgentCore Runtime + Strands**. It checks orders and customer profiles and records simulated refunds through three Lambda tools exposed via **IAM-authenticated AgentCore Gateway/MCP**. **AgentCore Memory** recalls buyer preferences across sessions; **Cedar Policy** restricts refunds to $1,000, with the same cap enforced in Lambda. Refunds are idempotent per buyer/order, even across sessions. [Architecture diagram](architecture/README.md).

## Rebuild `.build/` (macOS Apple Silicon)

Install [Homebrew](https://brew.sh/) if needed. From the repository root, install `uv`, AWS CLI and `jq`, then create the pinned Python 3.13 environment from `requirements.txt`:

```sh
brew install uv awscli jq
uv python install 3.13
uv venv --python 3.13 .build/test-venv
uv pip sync --python .build/test-venv/bin/python requirements.txt
```

Install the exact Terraform version required by `infra/versions.tf` **locally** (macOS Intel: replace `darwin_arm64` with `darwin_amd64` throughout):

```sh
mkdir -p .build/bin
curl -fsSLo .build/terraform_1.17.3_darwin_arm64.zip https://releases.hashicorp.com/terraform/1.17.3/terraform_1.17.3_darwin_arm64.zip
curl -fsSLo .build/terraform_1.17.3_SHA256SUMS https://releases.hashicorp.com/terraform/1.17.3/terraform_1.17.3_SHA256SUMS
(cd .build && grep ' terraform_1.17.3_darwin_arm64.zip$' terraform_1.17.3_SHA256SUMS | shasum -a 256 -c -)
unzip -o .build/terraform_1.17.3_darwin_arm64.zip terraform -d .build/bin
.build/bin/terraform version
```

macOS already includes `curl`, `unzip`, `openssl` and `uuidgen`; verify these are available. `.build/` is ignored by Git. Keep `infra/terraform.tfstate` and `infra/agent.auto.tfvars` safe: they live **outside** `.build/` and are not recreated by these steps.

## Quick start

With the tools above installed, from the repository root:

```sh
.build/test-venv/bin/python -m unittest discover -s tests -q
sh scripts/package-runtime.sh
sh scripts/package-tools.sh
.build/bin/terraform -chdir=infra init
.build/bin/terraform -chdir=infra validate
.build/bin/terraform -chdir=infra plan -out=reviewed.tfplan
# After reviewing account, costs, IAM and the saved plan: operator only
.build/bin/terraform -chdir=infra apply reviewed.tfplan
source scenarios/get-buyer-token.sh
export ACCESS_TOKEN
bash scenarios/check-order.sh
```

**Before deploying:** read [infrastructure and Cognito setup](infra/README.md); use a named sandbox AWS profile, verified account ID, configured `infra/agent.auto.tfvars` (start with [the example](infra/agent.auto.tfvars.example)) and synthetic fixtures. Only the operator applies Terraform or runs cloud scenarios; do not commit credentials, tokens, Terraform state or plans.

**Observability:** CloudWatch Transaction Search is an account/Region prerequisite. Enable tracing **separately** on Runtime, Gateway and Memory; Policy spans follow Gateway tracing. Review cost, retention and possible sensitive log payloads before enabling delivery. Cloud responses alone do not prove Cedar decisions—collect policy spans and verify no Lambda call/S3 write on denial. [Operator scenarios and evidence](scenarios/README.md).

Docs by area: [architecture](architecture/README.md) · [infrastructure](infra/README.md) · [source](src/README.md) · [scripts](scripts/README.md) · [tests](tests/README.md) · [fixtures](fixtures/README.md) · [policy](policy/README.md).
