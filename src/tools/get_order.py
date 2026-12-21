from time import monotonic

from .utils import (
    buyer_identity,
    log_lookup,
    log_rejected_input,
    read_fixture,
    valid_id,
)


def find_order(order_id, identity):
    if not valid_id(order_id):
        return {"outcome": "invalid_argument"}, None

    if identity is None:
        return {"outcome": "not_authorized"}, None

    order, outcome, request_id = read_fixture(f"orders/{order_id}.json")
    if order is None:
        return {"outcome": outcome}, request_id

    status = order.get("status")
    if (
        order.get("order_id") != order_id
        or not valid_id(order.get("customer_id"))
        or not isinstance(status, str)
    ):
        return {"outcome": "storage_unavailable"}, request_id

    if order.get("customer_id") != identity:
        return {"outcome": "not_found"}, request_id

    record = {"order_id": order_id, "status": status}
    for field in ("delay_reason", "estimated_delivery_date"):
        if field in order:
            if not isinstance(order[field], str):
                return {"outcome": "storage_unavailable"}, request_id
            record[field] = order[field]
    return {"outcome": "ok", "record": record}, request_id


def handler(event, context):
    started = monotonic()
    order_id = event.get("order_id") if isinstance(event, dict) else None
    identity = buyer_identity(context)
    if identity is None:
        log_rejected_input(event, context)
    result, request_id = find_order(order_id, identity)
    log_lookup(
        "support-orders___get_order", result["outcome"], started, context, request_id
    )
    return result
