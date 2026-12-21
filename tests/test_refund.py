import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

from botocore.exceptions import ClientError, EndpointConnectionError

from src.tools import refund_customer

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


CUSTOMER = "f418f498-e091-7039-8bce-ee7f8a052b06"


def context(invocation_id="runtime-request-1", customer_id=CUSTOMER):
    return SimpleNamespace(
        aws_request_id="lambda-request",
        client_context=SimpleNamespace(
            custom={
                "bedrockAgentCorePropagatedHeaders": {
                    "x-support-invocation-id": invocation_id,
                    "x-support-actor-id": customer_id,
                }
            }
        ),
    )


class RefundTest(unittest.TestCase):
    def setUp(self):
        keys = sorted(
            p.relative_to(FIXTURES).as_posix() for p in FIXTURES.glob("orders/*.json")
        )
        self.enterContext(
            patch.dict(
                "os.environ",
                {
                    "SUPPORT_BUCKET": "offline-fixtures",
                    "SUPPORT_FIXTURE_KEYS": json.dumps(keys),
                },
                clear=True,
            )
        )
        self.s3 = Mock()
        self.enterContext(
            patch.object(refund_customer, "s3_client", return_value=self.s3)
        )
        self.read_fixture = self.enterContext(
            patch.object(
                refund_customer,
                "read_fixture",
                side_effect=lambda key: (
                    json.loads((FIXTURES / key).read_text()),
                    "ok",
                    "order-request",
                ),
            )
        )
        self.enterContext(patch("builtins.print"))
        self.s3.put_object.return_value = {
            "ResponseMetadata": {"RequestId": "put-request"}
        }

    def invoke(self, event, invocation_id="runtime-request-1", customer_id=CUSTOMER):
        return refund_customer.handler(event, context(invocation_id, customer_id))

    def test_invocation_header_is_not_required_for_refund(self):
        self.assertEqual(
            self.invoke(
                {
                    "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                    "amount_cents": 100,
                },
                invocation_id=None,
            )["outcome"],
            "ok",
        )

    def test_valid_request_writes_one_conditional_record(self):
        result = self.invoke(
            {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e", "amount_cents": 100000}
        )
        self.assertEqual(
            result,
            {
                "outcome": "ok",
                "refund_id": f"refund-{CUSTOMER}-c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                "status": "recorded",
            },
        )
        args = self.s3.put_object.call_args.kwargs
        self.assertEqual(
            args["Key"], f"refunds/{CUSTOMER}/c3ee14c8-c73c-4956-978d-7278e6e0b28e.json"
        )
        self.assertEqual(args["IfNoneMatch"], "*")
        self.assertEqual(json.loads(args["Body"])["amount_cents"], 100000)
        self.assertEqual(json.loads(args["Body"])["actor_id"], CUSTOMER)
        self.assertEqual(json.loads(args["Body"])["customer_id"], CUSTOMER)
        self.assertNotIn("operation_id", json.loads(args["Body"]))

    def test_invalid_amounts_and_ids_do_not_write(self):
        base = {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e", "amount_cents": 1}
        cases = [
            {**base, "amount_cents": True},
            {**base, "amount_cents": 1.0},
            {**base, "amount_cents": 0},
            {**base, "amount_cents": -1},
            {**base, "amount_cents": 100001},
            {**base, "customer_id": CUSTOMER},
            {**base, "customer_id": "../f418f498-e091-7039-8bce-ee7f8a052b06"},
        ]
        for event in cases:
            with self.subTest(event=event):
                self.assertEqual(self.invoke(event)["outcome"], "invalid_argument")
        self.s3.put_object.assert_not_called()

    def test_refund_cases_use_order_data_not_claims_from_request(self):
        fixtures = sorted((FIXTURES / "refunds").glob("*.json"))
        self.assertTrue(fixtures)
        for fixture in fixtures:
            case = json.loads(fixture.read_text())
            with self.subTest(fixture=fixture.name):
                self.s3.put_object.reset_mock()
                event = {key: case[key] for key in ("order_id", "amount_cents")}
                event.update(total_cents=1000000, refundable=True)
                self.assertEqual(
                    self.invoke(event, fixture.stem, case["customer_id"])["outcome"],
                    case["outcome"],
                )
                self.read_fixture.assert_called_with(f"orders/{case['order_id']}.json")
                if case["outcome"] == "ok":
                    self.s3.put_object.assert_called_once()
                    self.assertEqual(
                        self.s3.put_object.call_args.kwargs["Key"],
                        f"refunds/{case['customer_id']}/{case['order_id']}.json",
                    )
                else:
                    self.s3.put_object.assert_not_called()

    def test_missing_or_invalid_order_total_fails_closed(self):
        order = json.loads(
            (FIXTURES / "orders/c3ee14c8-c73c-4956-978d-7278e6e0b28e.json").read_text()
        )
        for total in (None, True, "129900", 0):
            with self.subTest(total=total):
                self.read_fixture.side_effect = None
                self.read_fixture.return_value = (
                    {**order, "total_cents": total},
                    "ok",
                    None,
                )
                self.assertEqual(
                    self.invoke(
                        {
                            "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                            "amount_cents": 100,
                        }
                    )["outcome"],
                    "storage_unavailable",
                )
        self.s3.put_object.assert_not_called()

    def test_refund_requires_trusted_buyer_even_with_forged_argument(self):
        event = {
            "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
            "amount_cents": 100,
            "actor_id": CUSTOMER,
        }
        self.assertEqual(
            self.invoke(event, customer_id=None)["outcome"], "not_authorized"
        )
        self.read_fixture.assert_not_called()
        self.s3.put_object.assert_not_called()

    def test_customer_must_own_order(self):
        result = self.invoke(
            {"order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e", "amount_cents": 100},
            customer_id="d40814d8-80c1-709c-846f-c8e3ad243e24",
        )
        self.assertEqual(result["outcome"], "not_authorized")
        self.read_fixture.assert_called_once_with(
            "orders/c3ee14c8-c73c-4956-978d-7278e6e0b28e.json"
        )
        self.s3.put_object.assert_not_called()

    def test_transient_write_failure_retries_with_same_request(self):
        self.s3.put_object.side_effect = [
            ClientError({"Error": {"Code": "SlowDown"}}, "PutObject"),
            {"ResponseMetadata": {"RequestId": "put-request"}},
        ]
        with patch.object(refund_customer, "sleep") as wait:
            result = self.invoke(
                {
                    "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                    "amount_cents": 100,
                }
            )
        self.assertEqual(result["outcome"], "ok")
        self.assertEqual(self.s3.put_object.call_count, 2)
        self.assertEqual(
            self.s3.put_object.call_args_list[0].kwargs,
            self.s3.put_object.call_args_list[1].kwargs,
        )
        wait.assert_called_once()

    def test_transient_write_failure_stops_at_retry_budget(self):
        self.s3.put_object.side_effect = EndpointConnectionError(
            endpoint_url="https://example.invalid"
        )
        with patch.object(refund_customer, "sleep") as wait:
            result = self.invoke(
                {
                    "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
                    "amount_cents": 100,
                }
            )
        self.assertEqual(result["outcome"], "storage_unavailable")
        self.assertEqual(
            self.s3.put_object.call_count, refund_customer.MAX_WRITE_ATTEMPTS
        )
        self.assertEqual(wait.call_count, refund_customer.MAX_WRITE_ATTEMPTS - 1)

    def test_duplicate_returns_original_record_and_changed_input_conflicts(self):
        event = {
            "order_id": "c3ee14c8-c73c-4956-978d-7278e6e0b28e",
            "amount_cents": 100,
        }
        self.invoke(event)
        record = json.loads(self.s3.put_object.call_args.kwargs["Body"])
        self.s3.put_object.side_effect = ClientError(
            {"Error": {"Code": "PreconditionFailed"}}, "PutObject"
        )
        self.s3.get_object.side_effect = lambda **kwargs: {
            "Body": io.BytesIO(json.dumps(record).encode()),
            "ResponseMetadata": {"RequestId": "get-request"},
        }
        self.assertEqual(
            self.invoke(event, invocation_id="different-request"),
            {"outcome": "ok", "refund_id": record["refund_id"], "status": "recorded"},
        )
        self.s3.get_object.assert_called_with(
            Bucket="offline-fixtures",
            Key=f"refunds/{CUSTOMER}/{event['order_id']}.json",
        )
        changed = {**event, "amount_cents": 101}
        self.assertEqual(
            self.invoke(changed, invocation_id="third-request")["outcome"],
            "idempotency_conflict",
        )
        self.assertEqual(self.s3.put_object.call_count, 3)
        self.s3.put_object.assert_called_with(
            Bucket="offline-fixtures",
            Key=f"refunds/{CUSTOMER}/{event['order_id']}.json",
            Body=ANY,
            ContentType="application/json",
            IfNoneMatch="*",
        )
