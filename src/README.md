# Source

- `agent/main.py` is the AgentCore Runtime entrypoint: it checks the buyer access token and S3 customer profile, applies an input guardrail, then invokes a Strands agent backed by Bedrock.
- `agent/gateway.py` connects Strands to the AgentCore Gateway over SigV4-signed HTTPS/MCP; `agent/memory.py` adds buyer-scoped AgentCore Memory for sessions and preferences when configured.
- `tools/get_customer.py` reads the authenticated buyer's profile; `tools/get_order.py` reads an owned order; `tools/refund_customer.py` records a **simulated** refund. The Lambda tools use S3 records under `customers/` and `orders/` and derive buyer identity from propagated headers, not model-supplied IDs.
- Refunds use one conditional S3 write (`IfNoneMatch="*"`) at `refunds/<customer-id>/<order-id>.json` per buyer/order. Repeating the same request returns the recorded result; changing the amount for that order returns `idempotency_conflict`. The Lambda also enforces the 100000-cent limit, order ownership, refundable status, and order total.
