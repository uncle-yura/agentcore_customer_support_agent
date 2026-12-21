import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError, EndpointConnectionError

from src.tools import get_customer, get_order, utils

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def context(tool="ignored", customer_id="f418f498-e091-7039-8bce-ee7f8a052b06"):
    return SimpleNamespace(
        aws_request_id="lambda-request",
        client_context=SimpleNamespace(
            custom={
                "bedrockAgentCoreToolName": tool,
                "bedrockAgentCoreAwsRequestId": "gateway-request",
                "bedrockAgentCoreMcpMessageId": "42",
                "bedrockAgentCorePropagatedHeaders": {
                    "x-support-invocation-id": "runtime-request",
                    "x-support-actor-id": customer_id,
                },
            }
        ),
    )


class ToolsTest(unittest.TestCase):
    def test_scenario_fixtures_have_cognito_owners_and_sufficient_totals(self):
        customers = {path.stem for path in (FIXTURES / "customers").glob("*.json")}
        self.assertEqual(
            customers,
            {
                "f418f498-e091-7039-8bce-ee7f8a052b06",
                "d40814d8-80c1-709c-846f-c8e3ad243e24",
                "44a83468-10b1-70d0-ecd9-2ec8a7d5cb3b",
            },
        )
        for path in FIXTURES.glob("*/*.json"):
            with self.subTest(path=path.name):
                data = json.loads(path.read_text())
                self.assertIn(data["customer_id"], customers)
                if path.parent.name == "customers":
                    self.assertEqual(path.stem, data["customer_id"])
                if path.parent.name == "orders":
                    self.assertEqual(path.stem, data["order_id"])
        for order_id, total in (
            ("ad55d2bc-9333-40ea-b949-1cb202bb8b16", 100000),
            ("e92304e1-a601-4ef1-a126-b01388c85546", 500000),
        ):
            order = json.loads((FIXTURES / "orders" / f"{order_id}.json").read_text())
            self.assertEqual(order["total_cents"], total)
            self.assertTrue(order["refundable"])

    def setUp(self):
        self.enterContext(
            patch.dict(
                "os.environ",
                {
                    "SUPPORT_BUCKET": "offline-fixtures",
                    "SUPPORT_FIXTURE_KEYS": json.dumps(
                        sorted(
                            p.relative_to(FIXTURES).as_posix()
                            for p in FIXTURES.glob("*/*.json")
                        )
                    ),
                },
                clear=True,
            )
        )
        self.s3 = self.enterContext(
            patch.object(utils, "s3_client", return_value=Mock())
        ).return_value
        self.print = self.enterContext(patch("builtins.print"))

    def test_handlers_read_exact_fixture_keys_and_log_only_metadata(self):
        cases = [
            (
                get_order.handler,
                "support-orders___get_order",
                "order_id",
                "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                "orders/c3ee14c8-c73c-4956-978d-7278e6e0b28e.json",
                {"order_id", "status", "delay_reason", "estimated_delivery_date"},
                "delay_reason",
            ),
            (
                get_customer.handler,
                "support-customers___get_customer",
                None,
                None,
                "customers/d40814d8-80c1-709c-846f-c8e3ad243e24.json",
                {"customer_id", "display_name", "preferred_language"},
                "display_name",
            ),
        ]
        for handler, name, field, record_id, key, fields, private_field in cases:
            with self.subTest(name=name):
                data = (FIXTURES / key).read_bytes()
                body = io.BytesIO(data)
                self.s3.get_object.return_value = {
                    "Body": body,
                    "ResponseMetadata": {"RequestId": "s3-request"},
                }
                arguments = {field: record_id} if field else {}
                result = handler(
                    arguments, context(customer_id=json.loads(data)["customer_id"])
                )
                self.s3.get_object.assert_called_with(
                    Bucket="offline-fixtures", Key=key
                )
                self.assertTrue(body.closed)
                self.assertEqual(
                    result,
                    {
                        "outcome": "ok",
                        "record": {
                            name: value
                            for name, value in json.loads(data).items()
                            if name in fields
                        },
                    },
                )
                log = json.loads(self.print.call_args.args[0])
                self.assertEqual(log["tool"], name)
                self.assertEqual(log["invocation_id"], "runtime-request")
                self.assertEqual(log["gateway_request_id"], "gateway-request")
                self.assertEqual(log["lambda_request_id"], "lambda-request")
                self.assertEqual(log["s3_request_id"], "s3-request")
                self.assertNotIn(
                    result["record"][private_field], self.print.call_args.args[0]
                )

    def test_actor_header_is_case_insensitive_and_missing_identity_fails_closed(self):
        buyer = "f418f498-e091-7039-8bce-ee7f8a052b06"
        caller = context()
        headers = caller.client_context.custom["bedrockAgentCorePropagatedHeaders"]
        headers["X-Support-Actor-Id"] = headers.pop("x-support-actor-id")
        self.assertEqual(utils.buyer_identity(caller), buyer)
        headers["x-support-actor-id"] = "d40814d8-80c1-709c-846f-c8e3ad243e24"
        self.assertIsNone(utils.buyer_identity(caller))
        headers.clear()
        self.assertEqual(
            get_order.handler(
                {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e"}, caller
            ),
            {"outcome": "not_authorized"},
        )
        self.s3.get_object.assert_not_called()
        diagnostic = json.loads(self.print.call_args_list[-3].args[0])
        self.assertEqual(
            diagnostic,
            {
                "event": "support.identity_rejected",
                "reason": "missing_actor",
                "propagated_headers_present": False,
            },
        )
        received = json.loads(self.print.call_args_list[-2].args[0])
        self.assertEqual(
            received,
            {
                "event": "support.rejected_input",
                "event_type": "dict",
                "event_fields": ["order_id"],
                "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                "client_context_present": True,
                "custom_type": "dict",
                "custom_fields": [
                    "bedrockAgentCoreToolName",
                    "bedrockAgentCoreAwsRequestId",
                    "bedrockAgentCoreMcpMessageId",
                    "bedrockAgentCorePropagatedHeaders",
                ],
                "propagated_headers_type": "dict",
                "propagated_header_fields": [],
                "actor_header_present": False,
                "actor_header_type": "NoneType",
                "actor_header_valid": False,
                "invocation_header_present": False,
            },
        )

    def test_rejected_input_logs_header_names_not_secrets(self):
        caller = context()
        caller.client_context.custom["bedrockAgentCorePropagatedHeaders"] = {
            "Authorization": "Bearer private-token",
            "X-Support-Invocation-Id": "request-123",
        }
        result = get_order.handler(
            {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e"}, caller
        )
        self.assertEqual(result, {"outcome": "not_authorized"})
        received = json.loads(self.print.call_args_list[-2].args[0])
        self.assertEqual(
            received["propagated_header_fields"],
            ["Authorization", "X-Support-Invocation-Id"],
        )
        self.assertTrue(received["invocation_header_present"])
        self.assertFalse(received["actor_header_present"])
        self.assertNotIn(
            "private-token", " ".join(str(call) for call in self.print.call_args_list)
        )

    def test_invalid_or_unknown_ids_do_not_read_s3(self):
        for event in (
            {},
            None,
            {"order_id": 123},
            {"order_id": True},
            {"order_id": "../c3ee14c8-c73c-4956-978d-7278e6e0b28e"},
            {"order_id": "١٢٣"},
            {"order_id": "1" * 13},
        ):
            with self.subTest(event=event):
                self.assertEqual(
                    get_order.handler(event, context())["outcome"], "invalid_argument"
                )
        self.assertEqual(
            get_customer.handler(None, context())["outcome"], "invalid_argument"
        )
        self.assertEqual(
            get_customer.handler(
                {"customer_id": "f418f498-e091-7039-8bce-ee7f8a052b06"}, context()
            )["outcome"],
            "invalid_argument",
        )
        self.s3.get_object.assert_not_called()
        self.s3.get_object.side_effect = ClientError(
            {"Error": {"Code": "NoSuchKey"}}, "GetObject"
        )
        self.assertEqual(
            get_order.handler(
                {"order_id": "d21f920a-4ced-4b58-840a-636aee84e9bb"}, context()
            )["outcome"],
            "not_found",
        )
        self.s3.get_object.reset_mock()
        forged_context = context("support-customers___get_customer")
        self.assertEqual(
            get_order.handler(
                {"customer_id": "d40814d8-80c1-709c-846f-c8e3ad243e24"}, forged_context
            )["outcome"],
            "invalid_argument",
        )
        self.s3.get_object.assert_not_called()

    def test_buyer_cannot_read_another_buyers_records(self):
        key = "orders/c3ee14c8-c73c-4956-978d-7278e6e0b28e.json"
        self.s3.get_object.return_value = {
            "Body": io.BytesIO((FIXTURES / key).read_bytes()),
            "ResponseMetadata": {},
        }
        other = context(customer_id="d40814d8-80c1-709c-846f-c8e3ad243e24")
        self.assertEqual(
            get_order.handler({"order_id": Path(key).stem}, other),
            {"outcome": "not_found"},
        )
        self.s3.get_object.reset_mock()
        self.assertEqual(
            get_customer.handler(
                {"customer_id": "f418f498-e091-7039-8bce-ee7f8a052b06"}, other
            ),
            {"outcome": "invalid_argument"},
        )
        self.assertEqual(
            get_customer.handler({}, context(customer_id=None)),
            {"outcome": "not_found"},
        )
        self.s3.get_object.assert_not_called()
        own_key = "customers/d40814d8-80c1-709c-846f-c8e3ad243e24.json"
        self.s3.get_object.return_value = {
            "Body": io.BytesIO((FIXTURES / own_key).read_bytes()),
            "ResponseMetadata": {},
        }
        self.assertEqual(
            get_customer.handler({}, other)["record"]["customer_id"],
            "d40814d8-80c1-709c-846f-c8e3ad243e24",
        )
        self.s3.get_object.assert_called_once_with(
            Bucket="offline-fixtures", Key=own_key
        )

    def test_storage_errors_are_not_missing_records(self):
        for code, expected in (
            ("AccessDenied", "storage_denied"),
            ("403", "storage_denied"),
            ("SlowDown", "storage_unavailable"),
            ("NoSuchKey", "not_found"),
        ):
            with self.subTest(code=code):
                self.s3.get_object.side_effect = ClientError(
                    {"Error": {"Code": code}}, "GetObject"
                )
                result = get_order.handler(
                    {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e"}, context()
                )
                self.assertEqual(result["outcome"], expected)
        self.s3.get_object.side_effect = EndpointConnectionError(
            endpoint_url="https://example.invalid"
        )
        self.assertEqual(
            get_order.handler(
                {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e"}, context()
            )["outcome"],
            "storage_unavailable",
        )

    def test_fixture_corruption_is_storage_unavailable(self):
        for contents in (
            b"not json",
            b'{"order_id":"c3ee14c8-c73c-4956-978d-7278e6e0b28e","status":"delayed","delay_reason":1}',
        ):
            self.s3.get_object.return_value = {
                "Body": io.BytesIO(contents),
                "ResponseMetadata": {"RequestId": "s3"},
            }
            self.assertEqual(
                get_order.handler(
                    {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e"}, context()
                )["outcome"],
                "storage_unavailable",
            )
