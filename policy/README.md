# Gateway policy

`support.cedar.tftpl` is the Terraform-rendered Cedar policy for the AgentCore Gateway. It permits the Runtime IAM role to call the order and customer read tools and to request refunds only for `amount_cents` from **1 through 100000** ($1,000); it explicitly forbids amounts above 100000. `infra/gateway.tf` attaches the policy engine with mode `ENFORCE`.

`src/tools/refund_customer.py` independently validates the same amount cap and checks buyer identity, order ownership, refundable status, and order total before recording a simulated refund. Policy source/configuration is not proof of live enforcement; verify deployed behavior separately.
