import json
import os
import re
from contextlib import closing
from functools import lru_cache
from time import monotonic

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


def valid_id(value):
    return (
        isinstance(value, str)
        and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value
        )
        is not None
    )


def propagated_headers(context):
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    headers = custom.get("bedrockAgentCorePropagatedHeaders") or {}
    if not isinstance(headers, dict):
        return {}
    result = {}
    for key, value in headers.items():
        if not isinstance(key, str) or key.lower() in result:
            return {}  # Ambiguous HTTP header casing must not select an identity.
        result[key.lower()] = value
    return result


def log_rejected_input(event, context):
    client_context = getattr(context, "client_context", None)
    custom = getattr(client_context, "custom", None)
    raw_headers = (
        custom.get("bedrockAgentCorePropagatedHeaders")
        if isinstance(custom, dict)
        else None
    )
    headers = propagated_headers(context)
    # Log structure and validated IDs only; raw values may contain credentials.
    print(
        json.dumps(
            {
                "event": "support.rejected_input",
                "event_type": type(event).__name__,
                "event_fields": list(event) if isinstance(event, dict) else [],
                "order_id": event.get("order_id")
                if isinstance(event, dict) and valid_id(event.get("order_id"))
                else None,
                "client_context_present": client_context is not None,
                "custom_type": type(custom).__name__,
                "custom_fields": list(custom) if isinstance(custom, dict) else [],
                "propagated_headers_type": type(raw_headers).__name__,
                "propagated_header_fields": list(raw_headers)
                if isinstance(raw_headers, dict)
                else [],
                "actor_header_present": "x-support-actor-id" in headers,
                "actor_header_type": type(headers.get("x-support-actor-id")).__name__,
                "actor_header_valid": valid_id(headers.get("x-support-actor-id")),
                "invocation_header_present": "x-support-invocation-id" in headers,
            }
        )
    )


def buyer_identity(context):
    headers = propagated_headers(context)
    actor = headers.get("x-support-actor-id")
    if not valid_id(actor):
        print(
            json.dumps(
                {
                    "event": "support.identity_rejected",
                    "reason": "missing_actor" if actor is None else "invalid_actor",
                    "propagated_headers_present": bool(headers),
                }
            )
        )
        return None
    return actor


@lru_cache(maxsize=1)
def s3_client():
    return boto3.client(
        "s3",
        config=Config(
            connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}
        ),
    )


def read_fixture(key):
    """Return the fixture, outcome, and S3 request ID without listing the bucket."""
    request_id = None
    try:
        response = s3_client().get_object(Bucket=os.environ["SUPPORT_BUCKET"], Key=key)
        request_id = response["ResponseMetadata"].get("RequestId")
        with closing(response["Body"]) as body:
            raw = body.read(65_537)
        if len(raw) <= 65_536:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data, "ok", request_id
    except ClientError as error:
        request_id = error.response.get("ResponseMetadata", {}).get("RequestId")
        code = error.response.get("Error", {}).get("Code")
        outcome = {
            "NoSuchKey": "not_found",
            "AccessDenied": "storage_denied",
            "403": "storage_denied",
        }
        return None, outcome.get(code, "storage_unavailable"), request_id
    except (BotoCoreError, KeyError, OSError, TypeError, ValueError):
        pass
    return None, "storage_unavailable", request_id


def log_lookup(tool, outcome, started, context, s3_request_id):
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    headers = propagated_headers(context)
    ids = {
        "invocation_id": headers.get("x-support-invocation-id"),
        "gateway_request_id": custom.get("bedrockAgentCoreAwsRequestId"),
        "mcp_message_id": custom.get("bedrockAgentCoreMcpMessageId"),
        "lambda_request_id": context.aws_request_id,
        "s3_request_id": s3_request_id,
    }
    print(
        json.dumps(
            {
                "event": "support_lookup",
                "tool": tool,
                "outcome": outcome,
                "duration_ms": round((monotonic() - started) * 1000, 2),
                **{
                    key: value
                    for key, value in ids.items()
                    if isinstance(value, str)
                    and re.fullmatch(r"[A-Za-z0-9._:/+=-]{1,128}", value)
                },
            }
        )
    )
