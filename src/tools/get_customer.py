from time import monotonic

from .utils import buyer_identity, log_lookup, read_fixture, valid_id


def find_customer(identity):
    if not valid_id(identity):
        return {"outcome": "not_found"}, None

    customer, outcome, request_id = read_fixture(f"customers/{identity}.json")
    if customer is None:
        return {"outcome": outcome}, request_id

    name = customer.get("display_name")
    language = customer.get("preferred_language")
    if (
        customer.get("customer_id") != identity
        or not isinstance(name, str)
        or not isinstance(language, str)
    ):
        return {"outcome": "storage_unavailable"}, request_id

    return {
        "outcome": "ok",
        "record": {
            "customer_id": identity,
            "display_name": name,
            "preferred_language": language,
        },
    }, request_id


def handler(event, context):
    started = monotonic()
    if not isinstance(event, dict) or event:
        result, request_id = {"outcome": "invalid_argument"}, None
    else:
        result, request_id = find_customer(buyer_identity(context))
    log_lookup(
        "support-customers___get_customer",
        result["outcome"],
        started,
        context,
        request_id,
    )
    return result
