import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from botocore.exceptions import ClientError
from botocore.stub import Stubber
from starlette.testclient import TestClient
from strands import tool

from src.agent import gateway, main

ENV = {
    "SUPPORT_REGION": "us-east-1",
    "SUPPORT_MODEL_ID": "us.anthropic.claude-haiku-5-5",
    "AWS_ACCESS_KEY_ID": "offline",
    "AWS_SECRET_ACCESS_KEY": "offline",
}
BUYER = "f418f498-e091-7039-8bce-ee7f8a052b06"


def model_response(content, stop_reason):
    return {
        "output": {"message": {"role": "assistant", "content": [content]}},
        "stopReason": stop_reason,
        "usage": {"inputTokens": 10, "outputTokens": 1, "totalTokens": 11},
        "metrics": {"latencyMs": 1},
    }


class FailureDrills(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict("os.environ", ENV, clear=True))
        self.enterContext(patch.object(main, "buyer_identity", return_value=BUYER))
        self.enterContext(patch.object(main, "buyer_has_profile", return_value=True))
        self.enterContext(patch.object(main, "check_prompt", return_value=True))
        self.print_event = self.enterContext(patch("builtins.print"))

    def request(self, prompt):
        with TestClient(main.app) as client:
            return client.post("/invocations", json={"prompt": prompt})

    def assert_failure(self, response, outcome):
        self.assertEqual(response.json(), {"answer": main.UNAVAILABLE})
        events = [
            json.loads(call.args[0])
            for call in self.print_event.call_args_list
            if call.args
            and isinstance(call.args[0], str)
            and call.args[0].startswith('{"event": "support.request"')
        ]
        self.assertEqual([event["outcome"] for event in events], [outcome])

    def test_tool_timeout_does_not_retry_invocation(self):
        agent = Mock(invoke_async=AsyncMock(side_effect=TimeoutError("tool timed out")))
        with patch.object(main, "create_agent", return_value=agent):
            response = self.request("Look up my order")
        self.assert_failure(response, "timeout")
        agent.invoke_async.assert_awaited_once()

    def test_invalid_parameters_rejected_before_model(self):
        with (
            patch.object(main, "create_agent") as create_agent,
            TestClient(main.app) as client,
        ):
            response = client.post("/invocations", json={"prompt": 123})
        self.assertEqual(response.status_code, 400)
        create_agent.assert_not_called()

    def test_http_500_from_model_does_not_retry_invocation(self):
        error = ClientError(
            {
                "Error": {"Code": "InternalServerException", "Message": "private"},
                "ResponseMetadata": {"HTTPStatusCode": 500},
            },
            "Converse",
        )
        agent = Mock(invoke_async=AsyncMock(side_effect=error))
        with patch.object(main, "create_agent", return_value=agent):
            response = self.request("Check my order")
        self.assert_failure(response, "unavailable")
        agent.invoke_async.assert_awaited_once()
        self.assertNotIn("private", str(self.print_event.call_args_list))

    def test_mcp_http_500_is_bounded_and_does_not_retry_agent(self):
        tool_calls = []
        clients = []

        def respond(request):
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
                    result = {
                        "tools": [
                            {
                                "name": "support-orders___get_order",
                                "description": "Look up an order",
                                "inputSchema": {"type": "object"},
                            }
                        ]
                    }
                case "tools/call":
                    tool_calls.append(call)
                    return httpx.Response(500, text="private MCP failure")
                case other:
                    self.fail(f"Unexpected MCP method: {other}")
            return httpx.Response(200, json={**envelope, "result": result})

        def make_client(**kwargs):
            client = httpx.AsyncClient(transport=httpx.MockTransport(respond), **kwargs)
            clients.append(client)
            return client

        model = main.create_agent().model
        create_agent = main.create_agent
        with (
            patch.dict(
                "os.environ", {"SUPPORT_GATEWAY_URL": "https://gateway.example/mcp"}
            ),
            patch.object(gateway, "AsyncClient", side_effect=make_client),
            patch.object(main, "BedrockModel", return_value=model),
            patch.object(main, "create_agent", wraps=create_agent) as created,
            Stubber(model.client) as stub,
            patch.object(
                model.client, "converse", wraps=model.client.converse
            ) as converse,
        ):
            stub.add_response(
                "converse",
                model_response(
                    {
                        "toolUse": {
                            "toolUseId": "lookup1",
                            "name": "support-orders___get_order",
                            "input": {"order_id": "test"},
                        }
                    },
                    "tool_use",
                ),
            )
            stub.add_response(
                "converse",
                model_response(
                    {"text": "The order lookup failed; please try again later."},
                    "end_turn",
                ),
            )
            response = self.request("Look up my order")
        self.assertEqual(created.call_count, 1)
        self.assertEqual(len(tool_calls), 1)
        self.assertEqual(converse.call_count, 2)
        self.assertIn(
            "error",
            json.dumps(converse.call_args_list[1].kwargs["messages"][-1]).lower(),
        )
        self.assertEqual(response.json()["answer"].strip(), main.UNAVAILABLE)
        self.assertTrue(all(client.is_closed for client in clients))
        self.assertNotIn("private MCP failure", json.dumps(response.json()))
        self.assertNotIn("private MCP failure", str(self.print_event.call_args_list))

    def test_invalid_tool_parameters_do_not_execute_tool(self):
        calls = []

        @tool
        def get_order(order_id: str) -> str:
            """Read an order by ID."""
            calls.append(order_id)
            return "order"

        model = main.create_agent().model
        agent = main.Agent(
            model=model, tools=[get_order], callback_handler=None, retry_strategy=None
        )
        with (
            Stubber(model.client) as stub,
            patch.object(main, "create_agent", return_value=agent),
            patch.object(
                model.client, "converse", wraps=model.client.converse
            ) as converse,
        ):
            stub.add_response(
                "converse",
                model_response(
                    {
                        "toolUse": {
                            "toolUseId": "invalid1",
                            "name": "get_order",
                            "input": {},
                        }
                    },
                    "tool_use",
                ),
            )
            stub.add_response(
                "converse", model_response({"text": "I need an order ID."}, "end_turn")
            )
            response = self.request("Look up my order")
            stub.assert_no_pending_responses()
        self.assertEqual(response.json()["answer"].strip(), "I need an order ID.")
        self.assertEqual(calls, [])
        self.assertIn(
            "error", str(converse.call_args_list[1].kwargs["messages"][-1]).lower()
        )

    def test_wrong_tool_choice_does_not_call_unavailable_tool(self):
        calls = []

        @tool
        def get_customer() -> str:
            """Read a customer profile."""
            calls.append(1)
            return "profile"

        model = main.create_agent().model
        agent = main.Agent(
            model=model,
            tools=[get_customer],
            callback_handler=None,
            retry_strategy=None,
        )
        with (
            Stubber(model.client) as stub,
            patch.object(main, "create_agent", return_value=agent),
            patch.object(
                model.client, "converse", wraps=model.client.converse
            ) as converse,
        ):
            stub.add_response(
                "converse",
                model_response(
                    {
                        "toolUse": {
                            "toolUseId": "wrong1",
                            "name": "refund_customer",
                            "input": {"amount_cents": 100},
                        }
                    },
                    "tool_use",
                ),
            )
            stub.add_response(
                "converse",
                model_response({"text": "I cannot confirm a refund."}, "end_turn"),
            )
            response = self.request("Check my profile")
            stub.assert_no_pending_responses()
        self.assertEqual(
            response.json()["answer"].strip(), "I cannot confirm a refund."
        )
        self.assertEqual(calls, [])
        self.assertEqual(converse.call_count, 2)
        self.assertIn(
            "refund_customer", str(converse.call_args_list[1].kwargs["messages"][-1])
        )

    def test_llm_tool_loop_stops_at_turn_limit(self):
        calls = []

        @tool
        def lookup() -> str:
            """Read a synthetic record."""
            calls.append(1)
            return "record"

        model = main.create_agent().model
        agent = main.Agent(
            model=model, tools=[lookup], callback_handler=None, retry_strategy=None
        )
        with (
            Stubber(model.client) as stub,
            patch.object(main, "create_agent", return_value=agent),
            patch.object(
                model.client, "converse", wraps=model.client.converse
            ) as converse,
        ):
            for turn in range(main.MAX_AGENT_TURNS):
                stub.add_response(
                    "converse",
                    model_response(
                        {
                            "toolUse": {
                                "toolUseId": f"loop{turn}",
                                "name": "lookup",
                                "input": {},
                            }
                        },
                        "tool_use",
                    ),
                )
            response = self.request("Look up a record")
            stub.assert_no_pending_responses()
        self.assert_failure(response, "limit_turns")
        self.assertEqual(converse.call_count, main.MAX_AGENT_TURNS)
        self.assertEqual(len(calls), main.MAX_AGENT_TURNS)
