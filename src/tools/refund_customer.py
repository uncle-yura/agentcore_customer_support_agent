import hashlib
import json
import os
import random
from time import monotonic, sleep

from botocore.exceptions import BotoCoreError, ClientError

from .utils import buyer_identity, log_lookup, read_fixture, s3_client, valid_id

MAX_REFUND_CENTS = 100_000
MAX_WRITE_ATTEMPTS = 3
TRANSIENT_CODES = {
    "ConditionalRequestConflict",
    "RequestTimeout",
    "SlowDown",
    "Throttling",
    "ServiceUnavailable",
    "InternalError",
    "500",
    "503",
}


def handler(event, context):
    started = monotonic()
    if not isinstance(event, dict):
        result = {"outcome": "invalid_argument"}
        log_lookup(
            "support-refunds___refund_customer",
            result["outcome"],
            started,
            context,
            None,
        )
        return result

    order_id = event.get("order_id")
    amount_cents = event.get("amount_cents")
    if (
        not valid_id(order_id)
        or "customer_id" in event
        or type(amount_cents) is not int
        or not 1 <= amount_cents <= MAX_REFUND_CENTS
    ):
        result = {"outcome": "invalid_argument"}
        log_lookup(
            "support-refunds___refund_customer",
            result["outcome"],
            started,
            context,
            None,
        )
        return result

    identity = buyer_identity(context)
    if identity is None:
        result = {"outcome": "not_authorized"}
        log_lookup(
            "support-refunds___refund_customer",
            result["outcome"],
            started,
            context,
            None,
        )
        return result

    order, outcome, request_id = read_fixture(f"orders/{order_id}.json")
    if order is None:
        result = {"outcome": outcome}
        log_lookup(
            "support-refunds___refund_customer", outcome, started, context, request_id
        )
        return result
    owner = order.get("customer_id")
    total_cents = order.get("total_cents")
    refundable = order.get("refundable")
    if (
        order.get("order_id") != order_id
        or not valid_id(owner)
        or type(total_cents) is not int
        or total_cents < 1
        or type(refundable) is not bool
    ):
        result = {"outcome": "storage_unavailable"}
        log_lookup(
            "support-refunds___refund_customer",
            result["outcome"],
            started,
            context,
            request_id,
        )
        return result
    rejection = None
    if owner != identity:
        rejection = "not_authorized"
    elif not refundable:
        rejection = "not_refundable"
    elif amount_cents > total_cents:
        rejection = "amount_exceeds_order"
    if rejection:
        result = {"outcome": rejection}
        log_lookup(
            "support-refunds___refund_customer",
            result["outcome"],
            started,
            context,
            request_id,
        )
        return result

    request = {
        "order_id": order["order_id"],
        "customer_id": owner,
        "amount_cents": amount_cents,
        "actor_id": identity,
    }
    request_hash = hashlib.sha256(
        json.dumps(request, sort_keys=True).encode()
    ).hexdigest()
    refund_id = f"refund-{owner}-{order_id}"
    key = f"refunds/{owner}/{order_id}.json"
    record = {
        **request,
        "request_hash": request_hash,
        "refund_id": refund_id,
        "status": "recorded",
    }
    try:
        response = _conditional_put(key, record)
        request_id = response.get("ResponseMetadata", {}).get("RequestId")
        result = {"outcome": "ok", "refund_id": refund_id, "status": "recorded"}
    except ClientError as error:
        request_id = error.response.get("ResponseMetadata", {}).get("RequestId")
        code = error.response.get("Error", {}).get("Code")
        if code not in ("PreconditionFailed", "412"):
            result = {"outcome": "storage_unavailable"}
        else:
            existing, outcome, request_id = _read_refund(key)
            if existing is None:
                result = {"outcome": outcome}
            elif existing.get("request_hash") == request_hash:
                result = {
                    "outcome": "ok",
                    "refund_id": existing["refund_id"],
                    "status": existing["status"],
                }
            else:
                result = {"outcome": "idempotency_conflict"}
    except (BotoCoreError, KeyError, TypeError, ValueError):
        result, request_id = {"outcome": "storage_unavailable"}, None

    log_lookup(
        "support-refunds___refund_customer",
        result["outcome"],
        started,
        context,
        request_id,
    )
    return result


def _conditional_put(key, record):
    body = json.dumps(record, sort_keys=True).encode()
    last_error = None
    for attempt in range(MAX_WRITE_ATTEMPTS):
        try:
            return s3_client().put_object(
                Bucket=os.environ["SUPPORT_BUCKET"],
                Key=key,
                Body=body,
                ContentType="application/json",
                IfNoneMatch="*",
            )
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code")
            if code in ("PreconditionFailed", "412") or code not in TRANSIENT_CODES:
                raise
            last_error = error
        except BotoCoreError as error:
            last_error = error
        if attempt < MAX_WRITE_ATTEMPTS - 1:
            sleep(min(0.1 * 2**attempt, 1) * random.uniform(0.5, 1.5))
    if last_error is not None:
        raise last_error
    raise RuntimeError("conditional write failed without an error")


def _read_refund(key):
    from contextlib import closing

    try:
        response = s3_client().get_object(Bucket=os.environ["SUPPORT_BUCKET"], Key=key)
        with closing(response["Body"]) as body:
            data = json.loads(body.read(65_537))
        if isinstance(data, dict):
            return data, "ok", response.get("ResponseMetadata", {}).get("RequestId")
    except ClientError as error:
        return (
            None,
            "storage_unavailable",
            error.response.get("ResponseMetadata", {}).get("RequestId"),
        )
    except (BotoCoreError, KeyError, OSError, TypeError, ValueError):
        pass
    return None, "storage_unavailable", None
