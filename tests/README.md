# Tests

From the repository root, with the project dependencies installed in `.build/test-venv`, run:

```sh
.build/test-venv/bin/python -m unittest discover -s tests -q
```

These are offline `unittest` tests: Bedrock, Gateway/MCP, S3, and Memory interactions are stubbed or mocked, not calls to live AWS. They cover Runtime identity/guardrails, tools and Gateway routing, memory, refund validation/idempotency, and failure drills. They do not prove a deployed Gateway policy denies requests.

The refund cases use the synthetic JSON files in `fixtures/refunds/`. The full offline suite currently runs 49 tests.
