"""Custom store connector (phase 2): signature, SSRF guard, validation, errors, ownership.

DNS is monkeypatched and every request goes to an ``httpx.MockTransport``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import socket
import time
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
from app.agent.connectors.custom import CustomStoreConnector, UnsafeStoreUrl, validate_store_url

BASE = "https://store.example.test/api"
KEY = "k" * 40
PUBLIC_IP = "93.184.216.34"

Handler = Callable[[httpx.Request], httpx.Response]


def fake_dns(monkeypatch: pytest.MonkeyPatch, table: dict[str, list[str]]) -> None:
    def getaddrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> list[Any]:
        if host not in table:
            raise socket.gaierror("unknown host")
        out = []
        for ip in table[host]:
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
            out.append((family, socket.SOCK_STREAM, 6, "", sockaddr))
        return out

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dns(monkeypatch, {"store.example.test": [PUBLIC_IP]})


def order(
    oid: str = "o1", customer: str | None = "c1", **extra: Any
) -> dict[str, Any]:  # contract JSON
    body: dict[str, Any] = {
        "id": oid,
        "number": "1001",
        "customer_id": customer,
        "email": "mona@example.test",
        "phone": "+201000000001",
        "status": "open",
        "financial_status": "paid",
        "fulfillment_status": "unfulfilled",
        "currency": "EGP",
        "total": "450.50",
        "created_at": "2026-12-18T10:00:00Z",
        "lines": [{"variant_id": "v1", "title": "Burger", "quantity": 2, "unit_price": "225.25"}],
        "tracking": [],
        "tracking_urls": [],
        "shipping_address": None,
        "cancellable": True,
    }
    body.update(extra)
    return body


PRODUCT = {
    "id": "p 1/x",
    "title": "Burger",
    "description": "Beef",
    "currency": "EGP",
    "url": "https://store.example.test/p/1",
    "variants": [{"id": "v1", "title": "Default", "price": "180.00", "available": True}],
}


class Server:
    """A contract-following fake store that checks every signature independently."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.drafts: dict[str, dict[str, Any]] = {}

    def verify(self, request: httpx.Request) -> None:
        ts = request.headers["X-BM-Timestamp"]
        assert abs(int(ts) - time.time()) < 300
        target = request.url.raw_path.decode("ascii")
        message = f"{ts}.{request.method}.{target}.".encode() + request.content
        expected = "sha256=" + hmac.new(KEY.encode(), message, hashlib.sha256).hexdigest()
        assert hmac.compare_digest(request.headers["X-BM-Signature"], expected)
        assert request.headers["X-BM-Contract"] == "v1"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.verify(request)
        path = request.url.raw_path.decode("ascii").split("?", 1)[0]
        assert path.startswith("/api/v1/")
        path = path[len("/api") :]
        if request.method == "GET" and path == "/v1/products":
            return httpx.Response(200, json={"items": [PRODUCT]})
        if request.method == "GET" and path == "/v1/products/p%201%2Fx":
            return httpx.Response(200, json=PRODUCT)
        if request.method == "GET" and path.startswith("/v1/products/"):
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "no"}})
        if path == "/v1/customers":
            return httpx.Response(
                200,
                json={
                    "items": [{"id": "c1", "email": "Mona@example.test", "phone": "+201000000001"}]
                },
            )
        if path == "/v1/orders/by-number/1001":
            return httpx.Response(200, json=order())
        if path == "/v1/customers/c1/orders":
            return httpx.Response(200, json={"items": [order(), order("o2", customer="c2")]})
        if path == "/v1/customers/c1/orders/o1":
            return httpx.Response(200, json=order())
        if path == "/v1/customers/c1/orders/o2":  # a buggy store returning another's order
            return httpx.Response(200, json=order("o2", customer="c2"))
        if path == "/v1/draft-orders":
            assert request.method == "POST"
            key = request.headers["Idempotency-Key"]
            body = json.loads(request.content)
            if key not in self.drafts:
                self.drafts[key] = {
                    "id": f"d{len(self.drafts) + 1}",
                    "total": "180.00",
                    "currency": "EGP",
                    "checkout_url": "https://store.example.test/checkout/d1",
                    "lines": [
                        {
                            "variant_id": body["lines"][0]["variant_id"],
                            "title": "Burger",
                            "quantity": body["lines"][0]["quantity"],
                            "unit_price": "180.00",
                        }
                    ],
                }
            return httpx.Response(201, json=self.drafts[key])
        if path == "/v1/customers/c1/orders/o1/cancel":
            assert "Idempotency-Key" in request.headers
            return httpx.Response(200, json=order(status="cancelled", cancellable=False))
        if path == "/v1/customers/c1/orders/o9/cancel":
            return httpx.Response(
                409, json={"error": {"code": "NOT_CANCELLABLE", "message": "shipped"}}
            )
        if path == "/v1/customers/c1/orders/o1/shipping-address":
            address = json.loads(request.content)["address"]
            return httpx.Response(200, json=order(shipping_address=address))
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "no"}})


def store(handler: Handler, base: str = BASE, **kwargs: Any) -> CustomStoreConnector:
    return CustomStoreConnector(base, KEY, transport=httpx.MockTransport(handler), **kwargs)


def test_signature_headers_and_pinning() -> None:
    server = Server()
    products = store(server).search_products("burger & fries", limit=3)
    request = server.requests[0]
    # the connection goes to the checked address; Host and SNI keep the name
    assert request.url.host == PUBLIC_IP
    assert request.headers["Host"] == "store.example.test"
    assert request.extensions["sni_hostname"] == "store.example.test"
    assert request.url.raw_path == b"/api/v1/products?q=burger+%26+fries&limit=3"
    assert products[0].variants[0].price == Decimal("180.00")
    assert KEY not in repr(store(server)) and KEY not in str(request.headers)


def test_signature_is_exact_for_writes() -> None:
    server = Server()
    shop = store(server)
    shop.create_draft_order("c1", [CartLine("v1", 2)], idempotency_key="key-1")
    request = server.requests[-1]
    assert request.headers["Idempotency-Key"] == "key-1"
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.content) == {
        "customer_id": "c1",
        "lines": [{"variant_id": "v1", "quantity": 2}],
    }
    # a different key does not verify
    ts = request.headers["X-BM-Timestamp"]
    message = f"{ts}.POST./api/v1/draft-orders.".encode() + request.content
    wrong = "sha256=" + hmac.new(b"other-key", message, hashlib.sha256).hexdigest()
    assert request.headers["X-BM-Signature"] != wrong
    right = "sha256=" + hmac.new(KEY.encode(), message, hashlib.sha256).hexdigest()
    assert request.headers["X-BM-Signature"] == right


def test_reads_and_mapping() -> None:
    server = Server()
    shop = store(server)
    product = shop.get_product("p 1/x")  # path segment is URL-encoded
    assert product is not None and product.title == "Burger"
    assert shop.get_product("unknown") is None
    customer = shop.find_customer(email="mona@example.test")
    assert customer is not None and customer.id == "c1"
    assert server.requests[-1].url.params["email"] == "mona@example.test"
    assert shop.find_customer(email="else@example.test") is None
    found = shop.find_order_by_number("#1001")
    assert found is not None and found.total == Decimal("450.50") and found.number == "1001"
    assert shop.find_order_by_number("1002") is None
    got = shop.get_order("c1", "o1")
    assert got is not None and got.lines[0].unit_price == Decimal("225.25")


def test_ownership() -> None:
    shop = store(Server())
    assert shop.get_order("c1", "o2") is None  # store returned another customer's order
    assert [o.id for o in shop.list_orders("c1")] == ["o1"]


def test_writes() -> None:
    server = Server()
    shop = store(server)
    first = shop.create_draft_order("c1", [CartLine("v1", 1)], idempotency_key="k1")
    again = shop.create_draft_order("c1", [CartLine("v1", 1)], idempotency_key="k1")
    assert first == again and first.checkout_url == "https://store.example.test/checkout/d1"
    cancelled = shop.cancel_order("c1", "o1", idempotency_key="c1")
    assert cancelled.status == "cancelled"
    with pytest.raises(StoreRefused) as refused:
        shop.cancel_order("c1", "o9", idempotency_key="c2")
    assert refused.value.code == "NOT_CANCELLABLE"
    with pytest.raises(StoreRefused) as refused:
        shop.cancel_order("c1", "o404", idempotency_key="c3")
    assert refused.value.code == "NOT_FOUND"
    address = Address("Mona", "5 Tahrir", "", "Giza", "GZ", "12511", "EG")
    updated = shop.update_shipping_address("c1", "o1", address, idempotency_key="a1")
    assert updated.shipping_address == address
    with pytest.raises(ValueError):
        shop.cancel_order("c1", "o1", idempotency_key="bad key\n")


@pytest.mark.parametrize(
    "base",
    [
        "http://store.example.test",
        "https://user:pw@store.example.test",
        "https://store.example.test:8443",
        "https://store.example.test/?x=1",
        "ftp://store.example.test",
        "https:///nohost",
    ],
)
def test_static_url_rules(base: str) -> None:
    with pytest.raises(UnsafeStoreUrl):
        validate_store_url(base)


def test_non_443_port_only_in_test_mode() -> None:
    assert validate_store_url("https://store.example.test:8443", allow_any_port=True)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.5",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "240.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::",
        "::ffff:127.0.0.1",
    ],
)
def test_ssrf_literal_addresses_refused(ip: str) -> None:
    host = f"[{ip}]" if ":" in ip else ip
    with pytest.raises(UnsafeStoreUrl):
        validate_store_url(f"https://{host}")
    calls: list[httpx.Request] = []
    shop = store(lambda r: calls.append(r) or httpx.Response(200), base=f"https://{host}")  # type: ignore[func-returns-value]
    with pytest.raises(StoreError) as error:
        shop.search_products("x")
    assert error.value.code == "BLOCKED_ADDRESS" and calls == []


def test_ssrf_hostname_resolving_to_private(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_dns(
        monkeypatch,
        {
            "inside.example.test": ["10.0.0.7"],
            "mixed.example.test": [PUBLIC_IP, "127.0.0.1"],
            "v6.example.test": ["::1"],
        },
    )
    for host in ["inside.example.test", "mixed.example.test", "v6.example.test", "nx.test"]:
        with pytest.raises(UnsafeStoreUrl):
            validate_store_url(f"https://{host}")


def test_ssrf_recheck_on_every_request(monkeypatch: pytest.MonkeyPatch) -> None:
    server = Server()
    shop = store(server)
    shop.search_products("x")
    # DNS now points inside: the next request is refused before anything is sent
    fake_dns(monkeypatch, {"store.example.test": ["169.254.169.254"]})
    with pytest.raises(StoreError) as error:
        shop.search_products("x")
    assert error.value.code == "BLOCKED_ADDRESS"
    assert len(server.requests) == 1


def test_redirects_not_followed() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest"})

    with pytest.raises(StoreError) as error:
        store(handler).search_products("x")
    assert error.value.code == "BAD_RESPONSE" and len(calls) == 1


def test_oversize_response_refused() -> None:
    big = json.dumps({"items": [{**PRODUCT, "description": "a" * 19000}] * 20}).encode()
    assert len(big) > 256 * 1024
    with pytest.raises(StoreError) as error:
        store(lambda r: httpx.Response(200, content=big)).search_products("x")
    assert error.value.code == "BAD_RESPONSE"


@pytest.mark.parametrize(
    "payload",
    [
        {"items": [{**PRODUCT, "variants": [{"id": "v1", "price": 180, "available": True}]}]},
        {"items": [{**PRODUCT, "currency": "egp"}]},
        {"items": [{**PRODUCT, "variants": [{"id": "v1", "price": "1e9", "available": "yes"}]}]},
        {"items": "nope"},
        {"products": []},
        [],
    ],
)
def test_malformed_response_is_bad_response(payload: Any) -> None:
    with pytest.raises(StoreError) as error:
        store(lambda r: httpx.Response(200, json=payload)).search_products("x")
    assert error.value.code == "BAD_RESPONSE"


def _status(code: int) -> Handler:
    return lambda r: httpx.Response(code, json={"error": {"code": "X", "message": "m"}})


@pytest.mark.parametrize(
    ("handler", "code"),
    [
        (_status(401), "AUTH"),
        (_status(403), "AUTH"),
        (_status(429), "RATE_LIMITED"),
        (_status(500), "UNAVAILABLE"),
        (_status(418), "BAD_RESPONSE"),
    ],
)
def test_read_error_mapping(handler: Handler, code: str) -> None:
    with pytest.raises(StoreError) as error:
        store(handler).search_products("x")
    assert error.value.code == code and not isinstance(error.value, StoreOutcomeUnknown)


def test_timeouts() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(StoreError) as error:
        store(slow).get_order("c1", "o1")
    assert error.value.code == "TIMEOUT" and not isinstance(error.value, StoreOutcomeUnknown)
    with pytest.raises(StoreOutcomeUnknown):
        store(slow).cancel_order("c1", "o1", idempotency_key="k")
    with pytest.raises(StoreOutcomeUnknown):
        store(lambda r: httpx.Response(502)).create_draft_order(
            "c1", [CartLine("v1", 1)], idempotency_key="k"
        )
    with pytest.raises(StoreOutcomeUnknown):  # a 2xx we cannot read after a write
        store(lambda r: httpx.Response(200, json={"id": 1})).cancel_order(
            "c1", "o1", idempotency_key="k"
        )
