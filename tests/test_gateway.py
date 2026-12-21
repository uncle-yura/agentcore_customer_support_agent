import json
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from botocore.stub import Stubber
from starlette.testclient import TestClient

from src.agent import gateway, main

ENV = {
    "SUPPORT_REGION": "us-east-1",
    "SUPPORT_MODEL_ID": "us.anthropic.claude-haiku-5-5",
    "SUPPORT_GATEWAY_URL": "https://test.example/mcp",
    "AWS_ACCESS_KEY_ID": "offline",
    "AWS_SECRET_ACCESS_KEY": "offline",
    "AWS_SESSION_TOKEN": "offline-session",
}
ORDER_TOOL = "support-orders___get_order"
CUSTOMER_TOOL = "support-customers___get_customer"


def bedrock_response(content, stop_reason):
    return {
        "output": {"message": {"role": "assistant", "content": [content]}},
        "stopReason": stop_reason,
        "usage": {"inputTokens": 10, "outputTokens": 1, "totalTokens": 11},
        "metrics": {"latencyMs": 1},
    }


class GatewayTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", ENV, clear=True))
        self.enterContext(
            patch.object(
                main,
                "buyer_identity",
                return_value="f418f498-e091-7039-8bce-ee7f8a052b06",
            )
        )
        self.enterContext(
            patch.object(gateway, "AsyncClient", side_effect=self.make_client)
        )
        self.enterContext(patch.object(main, "buyer_has_profile", return_value=True))
        self.enterContext(patch.object(main, "check_prompt", return_value=True))
        self.calls = []
        self.http_clients = []
        self.invocation_ids = set()
        self.tools = [ORDER_TOOL, CUSTOMER_TOOL]
        self.discovery_error = False

    def make_client(self, **kwargs):
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(self.respond), **kwargs
        )
        self.http_clients.append(client)
        return client

    def respond(self, request):
        self.assertEqual(str(request.url), ENV["SUPPORT_GATEWAY_URL"])
        self.assertTrue(
            request.headers["authorization"].startswith("AWS4-HMAC-SHA256 ")
        )
        self.assertIn(
            "/us-east-1/bedrock-agentcore/aws4_request",
            request.headers["authorization"],
        )
        for header in ("x-support-invocation-id", "x-support-actor-id"):
            self.assertIn(header, request.headers["authorization"])
        self.assertEqual(
            request.headers["x-support-actor-id"],
            "f418f498-e091-7039-8bce-ee7f8a052b06",
        )
        self.assertEqual(
            request.headers["x-amz-security-token"], ENV["AWS_SESSION_TOKEN"]
        )
        self.invocation_ids.add(request.headers["x-support-invocation-id"])
        call = json.loads(request.content)
        envelope = {"jsonrpc": "2.0", "id": call.get("id")}
        match call["method"]:
            case "initialize":
                result = {
                    "protocolVersion": "2025-11-25",
                    "serverInfo": {"name": "fake", "version": "1"},
                    "capabilities": {"tools": {}},
                }
            case "notifications/initialized":
                return httpx.Response(202)
            case "tools/list":
                if self.discovery_error:
                    return httpx.Response(
                        200,
                        json={
                            **envelope,
                            "error": {"code": -32603, "message": "Fake failure"},
                        },
                    )
                result = {
                    "tools": [
                        {
                            "name": name,
                            "description": f"Gateway description for {name}",
                            "inputSchema": {"type": "object"},
                        }
                        for name in self.tools
                    ]
                }
            case "tools/call":
                self.calls.append(call["params"])
                result = {
                    "content": [{"type": "text", "text": "Synthetic lookup result"}]
                }
            case other:
                self.fail(f"Unexpected MCP method: {other}")
        return httpx.Response(200, json={**envelope, "result": result})

    def check_route(self, tool_name, arguments):
        model = main.create_agent().model
        with (
            Stubber(model.client) as stub,
            patch.object(main, "BedrockModel", return_value=model),
            patch.object(
                model.client, "converse", wraps=model.client.converse
            ) as converse,
        ):
            stub.add_response(
                "converse",
                bedrock_response(
                    {
                        "toolUse": {
                            "toolUseId": "lookupA",
                            "name": tool_name,
                            "input": arguments,
                        }
                    },
                    "tool_use",
                ),
            )
            stub.add_response(
                "converse",
                bedrock_response({"text": "I found a matching record."}, "end_turn"),
            )
            with patch("builtins.print") as print_event, TestClient(main.app) as client:
                response = client.post(
                    "/invocations",
                    json={
                        "prompt": "Look up a record",
                        "gateway_url": "https://not-trusted.invalid",
                    },
                )
            stub.assert_no_pending_responses()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"answer"})
        self.assertEqual(
            response.json()["answer"].strip(), "I found a matching record."
        )
        self.assertEqual(
            [(call["name"], call["arguments"]) for call in self.calls],
            [(tool_name, arguments)],
        )
        first, second = (call.kwargs for call in converse.call_args_list)
        self.assertEqual(
            {
                t["toolSpec"]["name"]: t["toolSpec"]["description"]
                for t in first["toolConfig"]["tools"]
            },
            {name: f"Gateway description for {name}" for name in self.tools},
        )
        self.assertIn("Synthetic lookup result", json.dumps(second["messages"][-1]))
        self.assertEqual(len(self.invocation_ids), 1)
        catalog = [
            json.loads(call.args[0])
            for call in print_event.call_args_list
            if call.args[0].startswith('{"event": "support.gateway_tools"')
        ]
        self.assertEqual(len(catalog), 1)
        self.assertEqual(catalog[0]["tool_count"], len(self.tools))
        self.assertEqual(set(catalog[0]["tool_names"]), set(self.tools))
        self.assertEqual(catalog[0]["invocation_id"], next(iter(self.invocation_ids)))
        self.assertTrue(self.http_clients[0].is_closed)

    def test_cedar_permits_stable_runtime_role_identity(self):
        policy = (
            Path(__file__).resolve().parents[1] / "policy/support.cedar.tftpl"
        ).read_text()
        principal = (
            'principal.id == "arn:aws:sts::${account_id}:'
            'assumed-role/${runtime_role_name}"'
        )
        self.assertEqual(policy.count(principal), 3)
        self.assertNotIn("assumed-role/${runtime_role_name}/*", policy)

    def test_model_calls_tool_with_the_name_and_schema_from_gateway(self):
        self.check_route(
            ORDER_TOOL, {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e"}
        )

    def test_customer_tool_uses_no_model_supplied_id(self):
        self.check_route(CUSTOMER_TOOL, {})

    def test_refund_schema_does_not_expose_customer_id(self):
        gateway = (Path(__file__).resolve().parents[1] / "infra/gateway.tf").read_text()
        refund_target = gateway.split(
            'resource "aws_bedrockagentcore_gateway_target" "refund"'
        )[1].split('resource "aws_bedrockagentcore_gateway_target" "reads"')[0]
        self.assertNotIn('name        = "customer_id"', refund_target)
        self.assertIn('name        = "order_id"', refund_target)
        self.assertIn('name        = "amount_cents"', refund_target)

    def test_agent_accepts_a_different_catalog_from_gateway(self):
        self.tools = ["inventory___find_item"]
        self.check_route("inventory___find_item", {"sku": "example"})

    def test_empty_gateway_catalog_is_logged(self):
        self.tools = []
        model = main.create_agent().model
        with (
            Stubber(model.client) as stub,
            patch.object(main, "BedrockModel", return_value=model),
            patch("builtins.print") as print_event,
            TestClient(main.app) as client,
        ):
            stub.add_response(
                "converse",
                bedrock_response({"text": "No tools available."}, "end_turn"),
            )
            response = client.post("/invocations", json={"prompt": "Check my order"})
        self.assertEqual(response.json()["answer"].strip(), "No tools available.")
        catalog = [
            json.loads(call.args[0])
            for call in print_event.call_args_list
            if call.args[0].startswith('{"event": "support.gateway_tools"')
        ]
        self.assertEqual(catalog[0]["tool_count"], 0)
        self.assertEqual(catalog[0]["tool_names"], [])

    def test_discovery_failure_closes_http_client(self):
        self.discovery_error = True
        model = main.create_agent().model
        with (
            patch.object(main, "BedrockModel", return_value=model),
            patch.object(model.client, "converse") as converse,
            TestClient(main.app) as client,
            self.assertLogs("strands.tools.registry", level="ERROR"),
        ):
            response = client.post(
                "/invocations",
                json={
                    "prompt": "Look up customer d40814d8-80c1-709c-846f-c8e3ad243e24"
                },
            )
        self.assertEqual(response.json(), {"answer": main.UNAVAILABLE})
        converse.assert_not_called()
        self.assertEqual(self.calls, [])
        self.assertTrue(self.http_clients[0].is_closed)
