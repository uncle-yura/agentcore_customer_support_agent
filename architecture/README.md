# Architecture

![Customer Support Agent architecture](diagram.svg)

Cognito-authenticated buyer → Strands on AgentCore Runtime → IAM/MCP Gateway → Cedar Policy → three Lambda tools → S3. Runtime also uses Bedrock, Guardrail and actor-scoped Memory; refunds are unique per buyer/order.

CloudWatch Transaction Search is a one-time prerequisite. Enable **Runtime, Gateway and Memory tracing separately**; Policy spans follow Gateway tracing. Lambda logs work with the configured IAM roles; Lambda X-Ray tracing is optional.
