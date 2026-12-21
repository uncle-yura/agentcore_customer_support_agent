# Scripts

Run commands from the repository root. See `infra/README.md` for environment setup and deployment.

- `sh scripts/package-runtime.sh`: package the Runtime and dependencies into `.build/runtime.zip`; requires `uv`, `requirements.txt`, and Python **3.13 in a virtual environment** (default `.build/test-venv/bin/python`). Installs Linux ARM64 wheels.
- `sh scripts/package-tools.sh`: package each Lambda tool with shared utilities into `.build/{get_order,get_customer,refund_customer}.zip`; requires Python (default `.build/test-venv/bin/python`).
Authentication and Runtime smoke-test scripts are in [`scenarios/`](../scenarios/README.md). Terraform deploys the customer/order fixtures directly from `fixtures/` (or the configured `fixture_directory`).
