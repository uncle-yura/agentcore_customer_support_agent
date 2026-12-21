# Fixtures

`customers/` contains three synthetic buyer profiles (UUID-named JSON files); `orders/` contains five synthetic orders linked by `customer_id`. Orders include delayed, shipped, and delivered cases, with refundable and nonrefundable examples. The Runtime/tools use corresponding S3 keys `customers/<buyer-id>.json` and `orders/<order-id>.json`; local tests read these files without contacting AWS.

`refunds/` contains three offline test cases for refund validation. Terraform deploys customer/order fixtures, **not** these local cases. Runtime refund records are written separately to S3 at `refunds/<buyer-id>/<order-id>.json`.
