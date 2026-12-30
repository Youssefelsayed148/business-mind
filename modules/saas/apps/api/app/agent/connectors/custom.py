"""Custom store connector: the signed JSON HTTPS contract in docs/V2-CUSTOM-STORE-CONTRACT.md.

* Every request is signed: ``X-BM-Timestamp`` and
  ``X-BM-Signature: sha256=<hex HMAC-SHA256(key, "{ts}.{METHOD}.{path}.{body}")>`` where
  ``path`` is the request target exactly as sent (path and query string) and ``body`` the raw
  body ("" for GET). Writes carry ``Idempotency-Key``. ``X-BM-Contract: v1`` on every call.
* SSRF guard on EVERY request: https only, no credentials in the URL, port 443 (any port only
  when ``allow_any_port``, i.e. environment=test), the host is resolved and every address must
  be public (no private, loopback, link-local, multicast, reserved, unspecified, CGNAT...).
  The connection is pinned to the checked address (SNI and Host keep the hostname), so a DNS
  answer cannot change between the check and the connect. Redirects are never followed.
* Responses are validated strictly; anything malformed is ``StoreError("BAD_RESPONSE")`` on
  reads and ``StoreOutcomeUnknown`` after a write.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import socket
import time
from decimal import Decimal
from typing import Annotated, Any, Literal, TypeVar
from urllib.parse import quote, urlencode, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.agent.connectors.base import (
    Address,
    CartLine,
    Customer,
    DraftOrder,
    Order,
    OrderLine,
    Product,
    ProductVariant,
    StoreError,
    StoreOutcomeUnknown,
    StoreRefused,
)
from app.agent.connectors.http import bad_response, make_client, parse_json, send

CONTRACT_VERSION = "v1"
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")
_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_MONEY = r"^-?\d{1,12}(\.\d{1,4})?$"

# --- SSRF guard ----------------------------------------------------------------------------


class UnsafeStoreUrl(ValueError):
    """The custom store URL is not allowed (scheme, port, credentials or a non-public host)."""


def _public(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _public(ip.ipv4_mapped)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local)
        or not ip.is_global
    )


def check_base_url(base_url: str, *, allow_any_port: bool = False) -> tuple[str, int, str]:
    """Static checks. Returns (host, port, path prefix without trailing slash)."""
    if len(base_url) > 500:
        raise UnsafeStoreUrl("URL too long.")
    parts = urlsplit(base_url)
    if parts.scheme != "https":
        raise UnsafeStoreUrl("Only https URLs are allowed.")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UnsafeStoreUrl("Credentials in the URL are not allowed.")
    if parts.query or parts.fragment:
        raise UnsafeStoreUrl("The base URL cannot have a query or fragment.")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise UnsafeStoreUrl("A host is required.")
    try:
        port = parts.port or 443
    except ValueError:
        raise UnsafeStoreUrl("Invalid port.") from None
    if port != 443 and not allow_any_port:
        raise UnsafeStoreUrl("Only port 443 is allowed.")
    return host, port, parts.path.rstrip("/")


def resolve_public(host: str, port: int) -> str:
    """Resolve ``host`` and return one address, refusing if ANY address is not public."""
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        if not _public(literal):
            raise UnsafeStoreUrl("The store address is not public.")
        return str(literal)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise UnsafeStoreUrl("The store host cannot be resolved.") from None
    addresses: list[str] = []
    for info in infos:
        raw = str(info[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            raise UnsafeStoreUrl("The store host resolved to an invalid address.") from None
        if not _public(ip):
            raise UnsafeStoreUrl("The store address is not public.")
        addresses.append(str(ip))
    if not addresses:
        raise UnsafeStoreUrl("The store host cannot be resolved.")
    return addresses[0]


def validate_store_url(base_url: str, *, allow_any_port: bool = False) -> str:
    """Full check used when saving: static rules plus DNS resolution. Returns the clean URL."""
    host, port, _ = check_base_url(base_url, allow_any_port=allow_any_port)
    resolve_public(host, port)
    return base_url.rstrip("/")


def sign(key: str, timestamp: str, method: str, target: str, body: bytes) -> str:
    message = f"{timestamp}.{method.upper()}.{target}.".encode() + body
    return "sha256=" + hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()


# --- response schemas ----------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", frozen=True)


Money = Annotated[str, Field(pattern=_MONEY)]
Text = Annotated[str, Field(max_length=2000)]
Ident = Annotated[str, Field(min_length=1, max_length=200)]


class _Variant(_Strict):
    id: Ident
    title: Text = ""
    price: Money
    available: bool
    inventory: int | None = None


class _Product(_Strict):
    id: Ident
    title: Text
    description: Annotated[str, Field(max_length=20000)] = ""
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    url: Annotated[str, Field(max_length=2000)] | None = None
    variants: Annotated[list[_Variant], Field(max_length=100)] = []


class _Customer(_Strict):
    id: Ident
    email: Annotated[str, Field(max_length=320)] | None = None
    phone: Annotated[str, Field(max_length=32)] | None = None
    name: Text = ""


class _Line(_Strict):
    variant_id: Ident | None = None
    title: Text
    quantity: Annotated[int, Field(ge=0, le=100000)]
    unit_price: Money


class _Address(_Strict):
    name: Text = ""
    line1: Text = ""
    line2: Text = ""
    city: Text = ""
    region: Text = ""
    postal_code: Annotated[str, Field(max_length=32)] = ""
    country: Annotated[str, Field(max_length=64)] = ""
    phone: Annotated[str, Field(max_length=32)] | None = None


class _Order(_Strict):
    id: Ident
    number: Annotated[str, Field(min_length=1, max_length=64)]
    customer_id: Ident | None
    email: Annotated[str, Field(max_length=320)] | None = None
    phone: Annotated[str, Field(max_length=32)] | None = None
    status: Literal["open", "cancelled", "closed"]
    financial_status: Literal["pending", "paid", "refunded", "partially_refunded", "voided"]
    fulfillment_status: Literal["unfulfilled", "partial", "fulfilled"]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    total: Money
    created_at: Annotated[str, Field(min_length=10, max_length=40)]
    lines: Annotated[list[_Line], Field(max_length=200)] = []
    tracking: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=20)] = []
    tracking_urls: Annotated[
        list[Annotated[str, Field(max_length=2000)]], Field(max_length=20)
    ] = []
    shipping_address: _Address | None = None
    cancellable: bool = False


class _Draft(_Strict):
    id: Ident
    total: Money
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    checkout_url: Annotated[str, Field(max_length=2000)] | None = None
    lines: Annotated[list[_Line], Field(max_length=200)] = []


class _Products(_Strict):
    items: Annotated[list[_Product], Field(max_length=100)]


class _Customers(_Strict):
    items: Annotated[list[_Customer], Field(max_length=10)]


class _Orders(_Strict):
    items: Annotated[list[_Order], Field(max_length=100)]


_M = TypeVar("_M", bound=_Strict)


def _line(raw: _Line) -> OrderLine:
    return OrderLine(raw.variant_id, raw.title, raw.quantity, Decimal(raw.unit_price))


def _to_product(raw: _Product) -> Product:
    return Product(
        id=raw.id,
        title=raw.title,
        description=raw.description,
        currency=raw.currency,
        url=raw.url,
        variants=tuple(
            ProductVariant(v.id, v.title, Decimal(v.price), v.available, v.inventory)
            for v in raw.variants
        ),
    )


def _to_order(raw: _Order) -> Order:
    a = raw.shipping_address
    return Order(
        id=raw.id,
        number=raw.number.lstrip("#"),
        customer_id=raw.customer_id,
        email=raw.email,
        phone=raw.phone,
        status=raw.status,
        financial_status=raw.financial_status,
        fulfillment_status=raw.fulfillment_status,
        currency=raw.currency,
        total=Decimal(raw.total),
        created_at=raw.created_at,
        lines=tuple(_line(ln) for ln in raw.lines),
        tracking=tuple(raw.tracking),
        tracking_urls=tuple(raw.tracking_urls),
        shipping_address=(
            Address(a.name, a.line1, a.line2, a.city, a.region, a.postal_code, a.country, a.phone)
            if a is not None
            else None
        ),
        cancellable=raw.cancellable,
    )


# --- connector -----------------------------------------------------------------------------


class CustomStoreConnector:
    kind = "custom"

    def __init__(
        self,
        base_url: str,
        signing_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        allow_any_port: bool = False,
    ) -> None:
        if not signing_key:
            raise ValueError("A signing key is required.")
        self._host, self._port, self._prefix = check_base_url(
            base_url, allow_any_port=allow_any_port
        )
        self._allow_any_port = allow_any_port
        self._key = signing_key
        self._client = make_client(transport)

    def __repr__(self) -> str:  # never show the key
        return f"CustomStoreConnector({self._host!r})"

    @staticmethod
    def _seg(value: str) -> str:
        return quote(value, safe="")

    def _call(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, str | int] | None = None,
        body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[int, Any]:
        write = method != "GET"
        try:
            address = resolve_public(self._host, self._port)
        except UnsafeStoreUrl:
            raise StoreError("BLOCKED_ADDRESS") from None
        target = self._prefix + path
        if query:
            target += "?" + urlencode(query)
        raw = (
            json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if body is not None
            else b""
        )
        timestamp = str(int(time.time()))
        host_header = self._host if self._port == 443 else f"{self._host}:{self._port}"
        ip_host = f"[{address}]" if ":" in address else address
        headers = {
            "Host": host_header,
            "Accept": "application/json",
            "X-BM-Contract": CONTRACT_VERSION,
            "X-BM-Timestamp": timestamp,
            "X-BM-Signature": sign(self._key, timestamp, method, target, raw),
        }
        if write:
            headers["Content-Type"] = "application/json"
            if idempotency_key is not None:
                headers["Idempotency-Key"] = idempotency_key
        request = self._client.build_request(
            method,
            f"https://{ip_host}:{self._port}{target}",
            content=raw if write else None,
            headers=headers,
            extensions={"sni_hostname": self._host},
        )
        status, data = send(self._client, request, write=write)
        if 200 <= status < 300:
            if not data:
                raise bad_response(write=write)
            return status, parse_json(data, write=write)
        try:
            doc = json.loads(data) if data else None
        except (ValueError, UnicodeDecodeError):
            doc = None
        code = None
        if isinstance(doc, dict) and isinstance(doc.get("error"), dict):
            candidate = doc["error"].get("code")
            if isinstance(candidate, str) and _ERROR_CODE.fullmatch(candidate):
                code = candidate
        if status == 404:
            return status, None
        if status in (409, 422) and code is not None:
            raise StoreRefused(code)
        if status == 400:
            raise StoreError("BAD_REQUEST")
        raise StoreError("BAD_RESPONSE", f"unexpected status {status}")

    @staticmethod
    def _parse(model: type[_M], doc: Any, *, write: bool = False) -> _M:
        try:
            return model.model_validate(doc)
        except ValidationError:
            raise bad_response(write=write) from None

    def _check_key(self, idempotency_key: str) -> None:
        if not _IDEMPOTENCY_KEY.fullmatch(idempotency_key):
            raise ValueError("Invalid idempotency key.")

    # --- reads -------------------------------------------------------------------------------

    def search_products(self, query: str, *, limit: int = 5) -> list[Product]:
        n = max(1, min(limit, 25))
        _, doc = self._call("GET", "/v1/products", query={"q": query[:200], "limit": n})
        if doc is None:
            raise StoreError("BAD_RESPONSE")
        return [_to_product(p) for p in self._parse(_Products, doc).items][:n]

    def get_product(self, product_id: str) -> Product | None:
        if not product_id or len(product_id) > 200:
            return None
        _, doc = self._call("GET", f"/v1/products/{self._seg(product_id)}")
        if doc is None:
            return None
        product = _to_product(self._parse(_Product, doc))
        return product if product.id == product_id else None

    def find_customer(
        self, *, email: str | None = None, phone: str | None = None
    ) -> Customer | None:
        if email:
            query: dict[str, str | int] = {"email": email[:320]}
        elif phone:
            query = {"phone": phone[:32]}
        else:
            return None
        _, doc = self._call("GET", "/v1/customers", query=query)
        if doc is None:
            return None
        for c in self._parse(_Customers, doc).items:
            if (email and c.email and c.email.casefold() == email.casefold()) or (
                phone and c.phone == phone
            ):
                return Customer(c.id, c.email, c.phone, c.name)
        return None

    def find_order_by_number(self, number: str) -> Order | None:
        clean = number.strip().lstrip("#")
        if not clean or len(clean) > 64:
            return None
        _, doc = self._call("GET", f"/v1/orders/by-number/{self._seg(clean)}")
        if doc is None:
            return None
        order = _to_order(self._parse(_Order, doc))
        return order if order.number == clean else None

    def list_orders(self, customer_id: str, *, limit: int = 5) -> list[Order]:
        n = max(1, min(limit, 25))
        _, doc = self._call(
            "GET", f"/v1/customers/{self._seg(customer_id)}/orders", query={"limit": n}
        )
        if doc is None:
            return []
        orders = [_to_order(o) for o in self._parse(_Orders, doc).items]
        return [o for o in orders if o.customer_id == customer_id][:n]

    def get_order(self, customer_id: str, order_id: str) -> Order | None:
        _, doc = self._call(
            "GET", f"/v1/customers/{self._seg(customer_id)}/orders/{self._seg(order_id)}"
        )
        if doc is None:
            return None
        order = _to_order(self._parse(_Order, doc))
        if order.customer_id != customer_id or order.id != order_id:
            return None
        return order

    # --- writes ------------------------------------------------------------------------------

    def _write_order(self, path: str, body: dict[str, Any], customer_id: str, key: str) -> Order:
        self._check_key(key)
        status, doc = self._call("POST", path, body=body, idempotency_key=key)
        if doc is None:  # 404: unknown order or not this customer's
            raise StoreRefused("NOT_FOUND")
        order = _to_order(self._parse(_Order, doc, write=True))
        if order.customer_id != customer_id:
            raise StoreOutcomeUnknown("owner mismatch after write")
        return order

    def create_draft_order(
        self, customer_id: str | None, lines: list[CartLine], *, idempotency_key: str
    ) -> DraftOrder:
        self._check_key(idempotency_key)
        if not lines:
            raise StoreRefused("EMPTY_CART")
        body = {
            "customer_id": customer_id,
            "lines": [{"variant_id": ln.variant_id, "quantity": ln.quantity} for ln in lines],
        }
        _, doc = self._call("POST", "/v1/draft-orders", body=body, idempotency_key=idempotency_key)
        if doc is None:
            raise StoreError("BAD_RESPONSE", "draft-orders endpoint missing")
        raw = self._parse(_Draft, doc, write=True)
        return DraftOrder(
            id=raw.id,
            total=Decimal(raw.total),
            currency=raw.currency,
            checkout_url=raw.checkout_url,
            lines=tuple(_line(ln) for ln in raw.lines),
        )

    def cancel_order(self, customer_id: str, order_id: str, *, idempotency_key: str) -> Order:
        path = f"/v1/customers/{self._seg(customer_id)}/orders/{self._seg(order_id)}/cancel"
        return self._write_order(path, {}, customer_id, idempotency_key)

    def update_shipping_address(
        self, customer_id: str, order_id: str, address: Address, *, idempotency_key: str
    ) -> Order:
        path = (
            f"/v1/customers/{self._seg(customer_id)}/orders/{self._seg(order_id)}/shipping-address"
        )
        body = {
            "address": {
                "name": address.name,
                "line1": address.line1,
                "line2": address.line2,
                "city": address.city,
                "region": address.region,
                "postal_code": address.postal_code,
                "country": address.country,
                "phone": address.phone,
            }
        }
        return self._write_order(path, body, customer_id, idempotency_key)
