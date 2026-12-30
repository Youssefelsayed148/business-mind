"""Shopify connector (phase 2): mapping, ownership, errors, idempotent drafts.

Every call goes to an ``httpx.MockTransport``; no request ever leaves the process.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.agent.connectors.base import (
    Address,
    CartLine,
    StoreError,
    StoreOutcomeUnknown,
    StoreRefused,
)
from app.agent.connectors.shopify import IDEMPOTENCY_ATTRIBUTE, ShopifyConnector

SHOP = "demo-shop.myshopify.com"
TOKEN = "shpat_test_token_value"
MONA = "gid://shopify/Customer/1"
OMAR = "gid://shopify/Customer/2"
ORDER = "gid://shopify/Order/1001"
VARIANT = "gid://shopify/ProductVariant/11"

Handler = Callable[[httpx.Request], httpx.Response]


def order_node(
    *, customer: str = MONA, fulfillment: str = "UNFULFILLED", cancelled: bool = False
) -> dict[str, Any]:
    return {
        "id": ORDER,
        "name": "#1001",
        "createdAt": "2026-12-18T10:00:00Z",
        "cancelledAt": "2026-12-19T10:00:00Z" if cancelled else None,
        "closed": False,
        "email": "mona@example.test",
        "phone": "+201000000001",
        "currencyCode": "EGP",
        "displayFinancialStatus": "PAID",
        "displayFulfillmentStatus": fulfillment,
        "totalPriceSet": {"shopMoney": {"amount": "450.50", "currencyCode": "EGP"}},
        "customer": {"id": customer},
        "lineItems": {
            "nodes": [
                {
                    "title": "Classic Burger Box",
                    "quantity": 2,
                    "variant": {"id": VARIANT},
                    "originalUnitPriceSet": {"shopMoney": {"amount": "225.25"}},
                }
            ]
        },
        "fulfillments": [{"trackingInfo": [{"number": "TRK1", "url": "https://t.example/1"}]}],
        "shippingAddress": {
            "name": "Mona A.",
            "address1": "1 Nile St",
            "address2": None,
            "city": "Cairo",
            "province": "C",
            "zip": "11511",
            "countryCodeV2": "EG",
            "phone": None,
        },
    }


def draft_node(key: str) -> dict[str, Any]:
    return {
        "id": "gid://shopify/DraftOrder/7",
        "invoiceUrl": "https://demo-shop.myshopify.com/invoices/abc",
        "currencyCode": "EGP",
        "totalPriceSet": {"shopMoney": {"amount": "180.00", "currencyCode": "EGP"}},
        "customAttributes": [{"key": IDEMPOTENCY_ATTRIBUTE, "value": key}],
        "lineItems": {
            "nodes": [
                {
                    "title": "Classic Burger Box",
                    "quantity": 1,
                    "variant": {"id": VARIANT},
                    "originalUnitPriceSet": {"shopMoney": {"amount": "180.00"}},
                }
            ]
        },
    }


class FakeShopify:
    """Answers by looking at the GraphQL document; records every request."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        self.order = order_node()
        self.drafts: list[dict[str, Any]] = []
        self.cancel_errors: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        doc = json.loads(request.content)
        self.requests.append(doc)
        self.headers.append(request.headers)
        q = doc["query"]
        v = doc["variables"]
        data: dict[str, Any]
        if "draftOrderCreate" in q:
            key = v["input"]["customAttributes"][0]["value"]
            node = draft_node(key)
            self.drafts.append(node)
            data = {"draftOrderCreate": {"draftOrder": node, "userErrors": []}}
        elif "draftOrders(" in q:
            data = {"draftOrders": {"nodes": self.drafts}}
        elif "orderCancel" in q:
            if not self.cancel_errors:
                self.order = {**self.order, "cancelledAt": "2026-12-20T10:00:00Z"}
            data = {
                "orderCancel": {"job": {"id": "j"}, "orderCancelUserErrors": self.cancel_errors}
            }
        elif "orderUpdate" in q:
            address = v["input"]["shippingAddress"]
            self.order = {
                **self.order,
                "shippingAddress": {
                    "name": f"{address['firstName']} {address['lastName']}",
                    "address1": address["address1"],
                    "address2": address["address2"],
                    "city": address["city"],
                    "province": address.get("provinceCode"),
                    "zip": address["zip"],
                    "countryCodeV2": address["countryCode"],
                    "phone": None,
                },
            }
            data = {"orderUpdate": {"order": self.order, "userErrors": []}}
        elif "products(" in q:
            data = {
                "shop": {"currencyCode": "EGP"},
                "products": {
                    "nodes": [
                        {
                            "id": "gid://shopify/Product/1",
                            "title": "Classic Burger Box",
                            "description": "Beef burger with fries",
                            "status": "ACTIVE",
                            "onlineStoreUrl": "https://shop.example.test/p/1",
                            "variants": {
                                "nodes": [
                                    {
                                        "id": VARIANT,
                                        "title": "Default",
                                        "price": "180.00",
                                        "availableForSale": True,
                                    },
                                    {
                                        "id": "gid://shopify/ProductVariant/12",
                                        "title": "Large",
                                        "price": "220.00",
                                        "availableForSale": False,
                                    },
                                ]
                            },
                        }
                    ]
                },
            }
        elif "customers(" in q:
            data = {
                "customers": {
                    "nodes": [
                        {
                            "id": MONA,
                            "displayName": "Mona A.",
                            "defaultEmailAddress": {"emailAddress": "Mona@Example.test"},
                            "defaultPhoneNumber": {"phoneNumber": "+201000000001"},
                        }
                    ]
                }
            }
        elif "customer(id" in q:
            data = {"customer": {"orders": {"nodes": [self.order, order_node(customer=OMAR)]}}}
        elif "orders(" in q:
            data = {"orders": {"nodes": [self.order]}}
        elif "order(id" in q:
            data = {"order": self.order}
        else:  # pragma: no cover - a query the fake does not know
            raise AssertionError(q)
        return httpx.Response(200, json={"data": data})


def connector(handler: Handler, **kwargs: Any) -> ShopifyConnector:
    return ShopifyConnector(SHOP, TOKEN, transport=httpx.MockTransport(handler), **kwargs)


def test_request_shape_and_product_mapping() -> None:
    fake = FakeShopify()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return fake(request)

    products = connector(handler).search_products('burger status:draft "x"', limit=3)
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://{SHOP}/admin/api/2025-10/graphql.json"
    assert request.headers["X-Shopify-Access-Token"] == TOKEN
    # customer words cannot add search operators
    assert fake.requests[0]["variables"]["q"] == "status:active AND (burger status draft x)"
    assert fake.requests[0]["variables"]["n"] == 3
    (product,) = products
    assert product.id == "gid://shopify/Product/1" and product.currency == "EGP"
    assert product.variants[0].price == Decimal("180.00") and product.variants[0].available
    assert product.variants[1].available is False and product.price_from == Decimal("180.00")
    assert product.url == "https://shop.example.test/p/1"


def test_api_version_is_configurable_and_validated() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return FakeShopify()(request)

    connector(handler, api_version="2026-01").search_products("")
    assert seen == [f"https://{SHOP}/admin/api/2026-01/graphql.json"]
    with pytest.raises(ValueError):
        connector(handler, api_version="../x")
    for bad in ["evil.com", "a.myshopify.com.evil.com", "-x.myshopify.com", "A.myshopify.com"]:
        with pytest.raises(ValueError):
            ShopifyConnector(bad, TOKEN)
    assert TOKEN not in repr(connector(handler))


def test_order_mapping() -> None:
    fake = FakeShopify()
    order = connector(fake).get_order(MONA, ORDER)
    assert order is not None
    assert order.id == ORDER and order.number == "1001" and order.customer_id == MONA
    assert order.total == Decimal("450.50") and order.currency == "EGP"
    assert order.status == "open" and order.financial_status == "paid"
    assert order.fulfillment_status == "unfulfilled" and order.cancellable is True
    assert order.lines[0].quantity == 2 and order.lines[0].unit_price == Decimal("225.25")
    assert order.lines[0].variant_id == VARIANT
    assert order.tracking == ("TRK1",) and order.tracking_urls == ("https://t.example/1",)
    assert order.shipping_address is not None and order.shipping_address.city == "Cairo"
    assert order.shipping_address.country == "EG"


def test_ownership() -> None:
    fake = FakeShopify()
    shop = connector(fake)
    assert shop.get_order(OMAR, ORDER) is None  # someone else's order
    fake.order = order_node(customer=OMAR)
    assert shop.get_order(MONA, ORDER) is None
    # list filters out anything not belonging to the customer, even if the store returns it
    fake.order = order_node()
    orders = shop.list_orders(MONA)
    assert [o.customer_id for o in orders] == [MONA]
    # raw / malformed ids never reach the store
    calls = len(fake.requests)
    assert shop.get_order(MONA, "1001") is None
    assert shop.get_order("c1", ORDER) is None
    assert shop.list_orders("anything") == []
    assert len(fake.requests) == calls


def test_find_order_by_number_and_customer() -> None:
    fake = FakeShopify()
    shop = connector(fake)
    order = shop.find_order_by_number("#1001")
    assert order is not None and order.number == "1001"
    assert fake.requests[-1]["variables"]["q"] == "name:#1001"
    assert shop.find_order_by_number("1001") is not None
    assert shop.find_order_by_number("1002") is None  # store answered a different order
    calls = len(fake.requests)
    assert shop.find_order_by_number("1001 OR name:*") is None
    assert len(fake.requests) == calls

    customer = shop.find_customer(email="mona@example.test")
    assert customer is not None and customer.id == MONA and customer.name == "Mona A."
    assert fake.requests[-1]["variables"]["q"] == 'email:"mona@example.test"'
    assert shop.find_customer(phone="+201000000001") is not None
    assert shop.find_customer(email="other@example.test") is None  # not an exact match
    calls = len(fake.requests)
    assert shop.find_customer(email='x" OR email:*') is None
    assert len(fake.requests) == calls


def test_draft_order_is_idempotent() -> None:
    fake = FakeShopify()
    shop = connector(fake)
    first = shop.create_draft_order(MONA, [CartLine(VARIANT, 1)], idempotency_key="k-1")
    assert first.checkout_url == "https://demo-shop.myshopify.com/invoices/abc"
    assert first.total == Decimal("180.00") and first.lines[0].variant_id == VARIANT
    create = next(r for r in fake.requests if "draftOrderCreate" in r["query"])
    assert create["variables"]["input"]["purchasingEntity"] == {"customerId": MONA}
    assert create["variables"]["input"]["customAttributes"] == [
        {"key": IDEMPOTENCY_ATTRIBUTE, "value": "k-1"}
    ]
    # first a search of the last 24 h was made
    assert "draftOrders(" in fake.requests[0]["query"]
    assert fake.requests[0]["variables"]["q"].startswith("created_at:>=")
    again = shop.create_draft_order(MONA, [CartLine(VARIANT, 1)], idempotency_key="k-1")
    assert again == first
    assert sum("draftOrderCreate" in r["query"] for r in fake.requests) == 1
    shop.create_draft_order(MONA, [CartLine(VARIANT, 1)], idempotency_key="k-2")
    assert sum("draftOrderCreate" in r["query"] for r in fake.requests) == 2
    with pytest.raises(StoreRefused) as refused:
        shop.create_draft_order(MONA, [CartLine("v1", 1)], idempotency_key="k-3")
    assert refused.value.code == "UNKNOWN_VARIANT"


def test_draft_user_errors_are_refusals() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        q = json.loads(request.content)["query"]
        if "draftOrders(" in q:
            return httpx.Response(200, json={"data": {"draftOrders": {"nodes": []}}})
        errors = [{"field": ["lineItems"], "message": "out of stock", "code": "OUT_OF_STOCK"}]
        return httpx.Response(
            200, json={"data": {"draftOrderCreate": {"draftOrder": None, "userErrors": errors}}}
        )

    with pytest.raises(StoreRefused) as refused:
        connector(handler).create_draft_order(None, [CartLine(VARIANT, 1)], idempotency_key="k")
    assert refused.value.code == "OUT_OF_STOCK"


def test_cancel_order() -> None:
    fake = FakeShopify()
    shop = connector(fake)
    with pytest.raises(StoreRefused) as refused:
        shop.cancel_order(OMAR, ORDER, idempotency_key="c-1")
    assert refused.value.code == "NOT_FOUND"
    assert not any("orderCancel" in r["query"] for r in fake.requests)
    cancelled = shop.cancel_order(MONA, ORDER, idempotency_key="c-1")
    assert cancelled.status == "cancelled"
    mutation = next(r for r in fake.requests if "orderCancel" in r["query"])
    assert "refund: false" in mutation["query"]  # the agent never moves money
    # already cancelled -> refused without calling the mutation again
    with pytest.raises(StoreRefused) as refused:
        shop.cancel_order(MONA, ORDER, idempotency_key="c-2")
    assert refused.value.code == "NOT_CANCELLABLE"
    assert sum("orderCancel" in r["query"] for r in fake.requests) == 1


def test_cancel_refused_by_store() -> None:
    fake = FakeShopify()
    fake.cancel_errors = [{"field": None, "message": "no", "code": "INVALID"}]
    with pytest.raises(StoreRefused) as refused:
        connector(fake).cancel_order(MONA, ORDER, idempotency_key="c-1")
    assert refused.value.code == "NOT_CANCELLABLE"


def test_update_shipping_address() -> None:
    fake = FakeShopify()
    shop = connector(fake)
    address = Address("Mona Ali", "5 Tahrir Sq", "", "Giza", "GZ", "12511", "eg")
    updated = shop.update_shipping_address(MONA, ORDER, address, idempotency_key="a-1")
    assert updated.shipping_address is not None and updated.shipping_address.city == "Giza"
    mutation = next(r for r in fake.requests if "orderUpdate" in r["query"])
    assert mutation["variables"]["input"]["shippingAddress"]["countryCode"] == "EG"
    fake.order = order_node(fulfillment="FULFILLED")
    with pytest.raises(StoreRefused) as refused:
        shop.update_shipping_address(MONA, ORDER, address, idempotency_key="a-2")
    assert refused.value.code == "ALREADY_FULFILLED"
    with pytest.raises(StoreRefused):
        shop.update_shipping_address(OMAR, ORDER, address, idempotency_key="a-3")


def _status(code: int) -> Handler:
    return lambda request: httpx.Response(code, json={"errors": "x"})


@pytest.mark.parametrize(
    ("handler", "code"),
    [
        (_status(401), "AUTH"),
        (_status(403), "AUTH"),
        (_status(429), "RATE_LIMITED"),
        (_status(503), "UNAVAILABLE"),
        (lambda r: httpx.Response(200, content=b"<html>"), "BAD_RESPONSE"),
        (lambda r: httpx.Response(200, json={"data": {"products": "nope"}}), "BAD_RESPONSE"),
        (lambda r: httpx.Response(200, json=[1]), "BAD_RESPONSE"),
        (
            lambda r: httpx.Response(
                200, json={"errors": [{"message": "x", "extensions": {"code": "THROTTLED"}}]}
            ),
            "RATE_LIMITED",
        ),
        (
            lambda r: httpx.Response(
                200, json={"errors": [{"message": "x", "extensions": {"code": "ACCESS_DENIED"}}]}
            ),
            "AUTH",
        ),
        (
            lambda r: httpx.Response(302, headers={"Location": "https://evil.example/"}),
            "BAD_RESPONSE",
        ),
    ],
)
def test_read_error_mapping(handler: Handler, code: str) -> None:
    with pytest.raises(StoreError) as error:
        connector(handler).search_products("burger")
    assert error.value.code == code
    assert not isinstance(error.value, StoreOutcomeUnknown | StoreRefused)


def test_read_timeout_is_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(StoreError) as error:
        connector(handler).get_order(MONA, ORDER)
    assert error.value.code == "TIMEOUT"
    assert not isinstance(error.value, StoreOutcomeUnknown)


def test_write_timeout_after_send_is_unknown() -> None:
    fake = FakeShopify()

    def handler(request: httpx.Request) -> httpx.Response:
        if "draftOrderCreate" in json.loads(request.content)["query"]:
            raise httpx.ReadTimeout("slow", request=request)
        return fake(request)

    with pytest.raises(StoreOutcomeUnknown):
        connector(handler).create_draft_order(MONA, [CartLine(VARIANT, 1)], idempotency_key="k")


def test_write_connect_timeout_is_not_unknown() -> None:
    fake = FakeShopify()

    def handler(request: httpx.Request) -> httpx.Response:
        if "orderCancel" in json.loads(request.content)["query"]:
            raise httpx.ConnectTimeout("no route", request=request)
        return fake(request)

    with pytest.raises(StoreError) as error:
        connector(handler).cancel_order(MONA, ORDER, idempotency_key="c")
    assert error.value.code == "TIMEOUT" and not isinstance(error.value, StoreOutcomeUnknown)


def test_write_5xx_and_garbage_are_unknown() -> None:
    fake = FakeShopify()
    for answer in [httpx.Response(502), httpx.Response(200, content=b"{oops")]:

        def handler(request: httpx.Request, answer: httpx.Response = answer) -> httpx.Response:
            if "orderUpdate" in json.loads(request.content)["query"]:
                return answer
            return fake(request)

        address = Address("Mona", "x", "", "Cairo", "", "1", "EG")
        with pytest.raises(StoreOutcomeUnknown):
            connector(handler).update_shipping_address(MONA, ORDER, address, idempotency_key="a")


def test_oversize_response_is_refused() -> None:
    big = b'{"data": {"x": "' + b"a" * (300 * 1024) + b'"}}'
    with pytest.raises(StoreError) as error:
        connector(lambda r: httpx.Response(200, content=big)).search_products("")
    assert error.value.code == "BAD_RESPONSE"
