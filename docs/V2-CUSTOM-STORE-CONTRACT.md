# Business Mind custom store contract, v1

For businesses that run their own shop system (not Shopify). If you implement this small HTTPS
API, the Business Mind customer-service agent can search your products, look up a customer's
own orders, build carts and (when you switch it on) cancel orders or change a delivery address.
The agent is the same on your website chat, WhatsApp, Messenger and Instagram.

Implementation in Business Mind: `modules/saas/apps/api/app/agent/connectors/custom.py`.

## 1. Basics

- **Base URL.** You give us one `https://` base URL, for example `https://shop.example.com/bm`.
  All paths below are appended to it (`https://shop.example.com/bm/v1/products`).
- **HTTPS only, port 443.** The host must resolve to public IP addresses only. We refuse
  private, loopback, link-local, multicast, reserved and unspecified addresses, and we check
  this again before every request.
- **No redirects.** We never follow a redirect. A `3xx` answer counts as a failure.
- **Limits.** 5 second timeout per call. Responses larger than 256 KB are refused.
- **JSON only.** Requests and responses are `application/json`, UTF-8.
- **Server to server.** Calls come from the Business Mind API servers, never from a browser.
- **Strict checking.** A response that does not match the schema below is treated as "store
  unavailable" and the conversation is handed to a person. Extra fields are ignored.
- **Contract version.** Every request carries `X-BM-Contract: v1`.

## 2. Authentication: request signatures

When you connect the store you choose a **signing key**: a random secret of at least 32
characters (for example `openssl rand -hex 32`). You enter it once in Business Mind settings;
it is stored encrypted and is never shown again. Every request we send carries:

| Header | Value |
|---|---|
| `X-BM-Timestamp` | Unix time in seconds, e.g. `1766232000` |
| `X-BM-Signature` | `sha256=` + lowercase hex of HMAC-SHA256(key, message) |
| `X-BM-Contract` | `v1` |
| `Idempotency-Key` | On every `POST` (see section 5) |

The signed message is the four parts joined by dots:

```
{timestamp}.{METHOD}.{path}.{body}
```

- `timestamp`: the `X-BM-Timestamp` value.
- `METHOD`: `GET` or `POST`, upper case.
- `path`: the request target **exactly as received**: the full path (including your base URL
  path prefix) and the query string, still URL-encoded, e.g.
  `/bm/v1/products?q=burger+box&limit=5`.
- `body`: the raw request body bytes; empty for `GET`.

Your server must:

1. Reject the request (`401`) if either header is missing.
2. Reject it if `|now - timestamp| > 300` seconds (5 minute replay window).
3. Compute the HMAC over the raw bytes and compare in **constant time**.
4. Optionally remember `(timestamp, signature)` pairs for 5 minutes and reject repeats.

### Python (verification)

```python
import hashlib, hmac, time

def verify(key: str, method: str, target: str, body: bytes, headers: dict[str, str]) -> bool:
    ts = headers.get("X-BM-Timestamp", "")
    sig = headers.get("X-BM-Signature", "")
    if not ts.isdigit() or abs(time.time() - int(ts)) > 300:
        return False
    message = f"{ts}.{method.upper()}.{target}.".encode() + body
    expected = "sha256=" + hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)

# target = the raw request target (path + "?" + query, still encoded), e.g. in a WSGI app
# environ.get("RAW_URI") or environ.get("REQUEST_URI"); body = the raw bytes, not re-serialized JSON.
```

### Node.js (verification)

```js
const crypto = require("crypto");

function verify(key, method, target, rawBody, headers) {
  const ts = headers["x-bm-timestamp"] || "";
  const sig = headers["x-bm-signature"] || "";
  if (!/^\d+$/.test(ts) || Math.abs(Date.now() / 1000 - Number(ts)) > 300) return false;
  const message = Buffer.concat([
    Buffer.from(`${ts}.${method.toUpperCase()}.${target}.`),
    rawBody || Buffer.alloc(0),
  ]);
  const expected = "sha256=" + crypto.createHmac("sha256", key).update(message).digest("hex");
  const a = Buffer.from(sig), b = Buffer.from(expected);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

// Express: use express.raw({ type: "application/json" }) so req.body is the raw Buffer,
// and pass req.originalUrl as target.
```

## 3. Errors

Any non-2xx answer should carry:

```json
{"error": {"code": "NOT_CANCELLABLE", "message": "Order already shipped"}}
```

`code` is `UPPER_SNAKE_CASE` (max 64 characters). The `message` is for your logs; it is never
shown to the customer. How we read statuses:

| Status | Meaning for Business Mind |
|---|---|
| `200` / `201` | Success, body must match the schema |
| `400` | Our request was wrong (bug on our side); handed over |
| `401` / `403` | Signature or key problem; handed over (the settings test shows `AUTH`) |
| `404` | Not found. For orders: also when the order belongs to another customer |
| `409` / `422` with `error.code` | The store refuses (the customer is told why, by code) |
| `429` | Rate limited; handed over |
| `5xx`, timeout | Store unavailable. After a `POST` the outcome is "unknown": we re-read the order and never retry blindly |

Refusal codes we understand: `NOT_CANCELLABLE`, `ALREADY_FULFILLED`, `OUT_OF_STOCK`,
`UNKNOWN_VARIANT`, `INVALID_QUANTITY`, `INVALID_ADDRESS`, `NOT_FOUND`. Other codes are accepted
and handed to a person.

## 4. Shared objects

Money is always a **string** decimal (`"180.00"`, up to 12 digits and 4 decimals). Currency is
an ISO 4217 code in upper case (`"EGP"`). Dates are ISO-8601 strings in UTC. Ids are strings
(1 to 200 characters) that you choose; we treat them as opaque.

**Product**
```json
{
  "id": "p1",
  "title": "Classic Burger Box",
  "description": "Beef burger, fries and a drink",
  "currency": "EGP",
  "url": "https://shop.example.com/p/classic-burger-box",
  "variants": [
    {"id": "v1", "title": "Regular", "price": "180.00", "available": true, "inventory": 12}
  ]
}
```
`title` max 2000, `description` max 20000 characters, at most 100 variants. `url` and
`inventory` may be `null`.

**Customer**
```json
{"id": "c1", "email": "mona@example.com", "phone": "+201000000001", "name": "Mona A."}
```
`email` and `phone` may be `null`. Phone numbers in E.164 (`+` and digits).

**Address**
```json
{"name": "Mona A.", "line1": "1 Nile St", "line2": "", "city": "Cairo", "region": "C",
 "postal_code": "11511", "country": "EG", "phone": null}
```

**Order**
```json
{
  "id": "o1",
  "number": "1001",
  "customer_id": "c1",
  "email": "mona@example.com",
  "phone": "+201000000001",
  "status": "open",
  "financial_status": "paid",
  "fulfillment_status": "unfulfilled",
  "currency": "EGP",
  "total": "450.00",
  "created_at": "2026-12-18T10:00:00Z",
  "lines": [{"variant_id": "v1", "title": "Classic Burger Box", "quantity": 2, "unit_price": "225.00"}],
  "tracking": ["TRK123"],
  "tracking_urls": ["https://carrier.example/track/TRK123"],
  "shipping_address": null,
  "cancellable": true
}
```
- `status`: `open` | `cancelled` | `closed`
- `financial_status`: `pending` | `paid` | `refunded` | `partially_refunded` | `voided`
- `fulfillment_status`: `unfulfilled` | `partial` | `fulfilled`
- `cancellable`: your own rule (true only if you would accept a cancel right now).
- At most 200 lines, 20 tracking numbers.

**Draft order**
```json
{
  "id": "d1",
  "total": "180.00",
  "currency": "EGP",
  "checkout_url": "https://shop.example.com/checkout/d1",
  "lines": [{"variant_id": "v1", "title": "Classic Burger Box", "quantity": 1, "unit_price": "180.00"}]
}
```
The customer pays on **your** checkout page. Business Mind never sees card data.

## 5. Idempotency

Every `POST` carries `Idempotency-Key` (1 to 200 characters of `A-Z a-z 0-9 . _ : -`).

- Store the key with the result for at least **24 hours**.
- If the same key arrives again, do **not** repeat the action: return the stored result (same
  status and body), even if the first call is still being processed (then wait or return `409`
  with code `IN_PROGRESS`).
- The same key with a different body is a bug on our side: answer `422` with code
  `IDEMPOTENCY_MISMATCH`.

## 6. Ownership rule (mandatory)

Paths that contain `{customer_id}` act for that customer only.

- **Never return another customer's order.** If `{order_id}` exists but belongs to someone else,
  answer `404` exactly as if it did not exist.
- `GET /v1/customers/{customer_id}/orders` returns that customer's orders only.
- Cancel and address change apply only to the customer's own order.

Business Mind re-checks `customer_id` on every order it receives and drops anything that does
not match, but your API must enforce the rule as well.

## 7. Endpoints

Path segments are URL-encoded by us (`/v1/products/p%201`). Query strings use
`application/x-www-form-urlencoded` encoding.

### 7.1 Search products: `GET /v1/products?q={text}&limit={n}`
- `q`: free text from the customer (max 200 characters), may be empty (= any products).
- `limit`: 1 to 25.
- Return only products a customer may buy (published, not archived).

Response `200`: `{"items": [Product, ...]}` (at most 100 items; we use the first `limit`).

### 7.2 Get one product: `GET /v1/products/{product_id}`
Response `200`: `Product` (its `id` must equal the requested id). `404` if unknown.

### 7.3 Find a customer: `GET /v1/customers?email={email}` or `GET /v1/customers?phone={phone}`
Exactly one of the two parameters is sent. Match exactly (email case-insensitively).

Response `200`: `{"items": [Customer]}` (0 or 1 item; at most 10 accepted).

### 7.4 Order by number: `GET /v1/orders/by-number/{number}`
`number` is the customer-facing order number without `#`. Used only to verify a customer (we
compare the email or phone on the order with what the customer typed).

Response `200`: `Order`. `404` if unknown.

### 7.5 A customer's orders: `GET /v1/customers/{customer_id}/orders?limit={n}`
Newest first, `limit` 1 to 25.

Response `200`: `{"items": [Order, ...]}`. Unknown customer: `200` with an empty list, or `404`.

### 7.6 One order: `GET /v1/customers/{customer_id}/orders/{order_id}`
Response `200`: `Order`. `404` if unknown **or another customer's**.

### 7.7 Create a draft order: `POST /v1/draft-orders`
```json
{"customer_id": "c1", "lines": [{"variant_id": "v1", "quantity": 2}]}
```
`customer_id` may be `null` (guest). Nothing is charged.

Response `200`/`201`: `DraftOrder`. Refusals: `409`/`422` with `OUT_OF_STOCK`,
`UNKNOWN_VARIANT`, `INVALID_QUANTITY`.

### 7.8 Cancel an order: `POST /v1/customers/{customer_id}/orders/{order_id}/cancel`
Body: `{}`. Do not refund automatically unless that is your normal policy; refunds are handled
by your staff.

Response `200`: the updated `Order` (`status: "cancelled"`). `404` if unknown or another
customer's. `409` with `NOT_CANCELLABLE` when you will not cancel (shipped, too late...).

### 7.9 Change the delivery address: `POST /v1/customers/{customer_id}/orders/{order_id}/shipping-address`
```json
{"address": {"name": "Mona A.", "line1": "5 Tahrir Sq", "line2": "", "city": "Giza",
 "region": "GZ", "postal_code": "12511", "country": "EG", "phone": null}}
```
Response `200`: the updated `Order`. `409` with `ALREADY_FULFILLED` once shipped; `422` with
`INVALID_ADDRESS` if you cannot deliver there.

## 8. Test checklist (before going live)

Use the **Test connection** button in Business Mind settings, then check each item on a staging
copy of your store:

- [ ] `https://` URL on port 443 with a valid public certificate; the host resolves to public IPs only.
- [ ] No redirects on any path (including a trailing slash difference).
- [ ] A request with a wrong signature gets `401`; one with a timestamp 6 minutes old gets `401`.
- [ ] The signature is computed over the raw path **with** the query string and the raw body.
- [ ] `GET /v1/products?q=&limit=1` returns `{"items": [...]}` in under 5 seconds and under 256 KB.
- [ ] Money fields are strings (`"180.00"`), currency upper case, enums exactly as listed.
- [ ] `GET /v1/customers/{A}/orders/{order of B}` returns `404`.
- [ ] `GET /v1/customers/{A}/orders` never lists an order of B.
- [ ] Two `POST /v1/draft-orders` with the same `Idempotency-Key` create **one** draft and return the same body.
- [ ] Cancel of a shipped order returns `409` with `NOT_CANCELLABLE`; a second cancel with the same key returns the first result.
- [ ] Address change after shipping returns `409` with `ALREADY_FULFILLED`.
- [ ] Error bodies follow `{"error": {"code", "message"}}` and contain no stack traces or secrets.
- [ ] Product titles and descriptions are plain text (no scripts); remember they are shown to customers.
- [ ] Your logs do not store the `X-BM-Signature` header or the signing key.
- [ ] You can rotate the signing key: set the new key in Business Mind settings, accept both keys for a short time on your side, then drop the old one.
