"""Shopify connector over the Admin GraphQL API (design section 6).

POST https://{shop}/admin/api/{version}/graphql.json with ``X-Shopify-Access-Token``. Ids are
Shopify GIDs kept as strings; money is ``Decimal``. All values go in GraphQL variables; the
few search strings (product words, email, phone, order number) are reduced to a safe character
set first, so customer text cannot add search operators.

Ownership: ``get_order`` and ``list_orders`` return only orders whose ``customer.id`` equals
the linked customer; writes re-read the order through ``get_order`` first.

Scopes: phase 2 needs ``read_products``, ``read_orders``, ``read_customers``; writes need
``write_draft_orders`` (+ ``read_draft_orders``) and ``write_orders``. Without
``read_all_orders`` Shopify returns only the last 60 days of orders.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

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

DEFAULT_API_VERSION = "2025-10"
SHOP_DOMAIN = re.compile(r"^[a-z0-9][a-z0-9-]*\.myshopify\.com$")
API_VERSION = re.compile(r"^\d{4}-\d{2}$")
IDEMPOTENCY_ATTRIBUTE = "bm_idempotency_key"
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")
_GID = {
    "Product": re.compile(r"^gid://shopify/Product/\d{1,20}$"),
    "ProductVariant": re.compile(r"^gid://shopify/ProductVariant/\d{1,20}$"),
    "Order": re.compile(r"^gid://shopify/Order/\d{1,20}$"),
    "Customer": re.compile(r"^gid://shopify/Customer/\d{1,20}$"),
}
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")
_PHONE = re.compile(r"^\+?[0-9]{6,16}$")
_ORDER_NUMBER = re.compile(r"^#?([0-9]{1,12})$")
_WORD = re.compile(r"[\w]+(?:-[\w]+)*")

_FINANCIAL = {
    "PENDING": "pending",
    "AUTHORIZED": "pending",
    "PAID": "paid",
    "PARTIALLY_PAID": "pending",
    "REFUNDED": "refunded",
    "PARTIALLY_REFUNDED": "partially_refunded",
    "VOIDED": "voided",
    "EXPIRED": "voided",
}
_FULFILLMENT = {
    "UNFULFILLED": "unfulfilled",
    "PARTIALLY_FULFILLED": "partial",
    "FULFILLED": "fulfilled",
}

_PRODUCT_FIELDS = """
fragment P on Product {
  id title description status onlineStoreUrl
  variants(first: 25) { nodes { id title price availableForSale } }
}
"""
_ORDER_FIELDS = """
fragment O on Order {
  id name createdAt cancelledAt closed email phone currencyCode
  displayFinancialStatus displayFulfillmentStatus
  totalPriceSet { shopMoney { amount currencyCode } }
  customer { id }
  lineItems(first: 50) {
    nodes { title quantity variant { id } originalUnitPriceSet { shopMoney { amount } } }
  }
  fulfillments(first: 10) { trackingInfo(first: 5) { number url } }
  shippingAddress { name address1 address2 city province zip countryCodeV2 phone }
}
"""
_DRAFT_FIELDS = """
fragment D on DraftOrder {
  id invoiceUrl currencyCode
  totalPriceSet { shopMoney { amount currencyCode } }
  customAttributes { key value }
  lineItems(first: 50) {
    nodes { title quantity variant { id } originalUnitPriceSet { shopMoney { amount } } }
  }
}
"""


def valid_shop_domain(domain: str) -> bool:
    return bool(SHOP_DOMAIN.fullmatch(domain)) and len(domain) <= 255


def _is_gid(kind: str, value: str | None) -> bool:
    return isinstance(value, str) and bool(_GID[kind].fullmatch(value))


def _search_words(query: str) -> str:
    words = [w.lstrip("-") for w in _WORD.findall(query)][:8]
    return " ".join(w for w in words if w)


class ShopifyConnector:
    kind = "shopify"

    def __init__(
        self,
        shop_domain: str,
        access_token: str,
        *,
        api_version: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not valid_shop_domain(shop_domain):
            raise ValueError("Invalid Shopify shop domain.")
        version = api_version or DEFAULT_API_VERSION
        if not API_VERSION.fullmatch(version):
            raise ValueError("Invalid Shopify API version.")
        if not access_token:
            raise ValueError("A Shopify access token is required.")
        self._url = f"https://{shop_domain}/admin/api/{version}/graphql.json"
        self._token = access_token
        self._client = make_client(transport)

    def __repr__(self) -> str:  # never show the token
        return f"ShopifyConnector({self._url!r})"

    # --- transport ---------------------------------------------------------------------------

    def _graphql(self, query: str, variables: dict[str, Any], *, write: bool = False) -> Any:
        payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
        request = self._client.build_request(
            "POST",
            self._url,
            content=payload,
            headers={
                "X-Shopify-Access-Token": self._token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        status, body = send(self._client, request, write=write)
        if status == 404:
            raise StoreError("UNAVAILABLE", "shop or API version not found")
        if status >= 400:
            raise StoreError("UNAVAILABLE", f"store answered {status}")
        doc = parse_json(body, write=write)
        if not isinstance(doc, dict):
            raise bad_response(write=write)
        errors = doc.get("errors")
        if errors:
            codes = (
                {
                    str((e.get("extensions") or {}).get("code", ""))
                    for e in errors
                    if isinstance(e, dict)
                }
                if isinstance(errors, list)
                else set()
            )
            if "THROTTLED" in codes:
                raise StoreError("RATE_LIMITED")
            if "ACCESS_DENIED" in codes:
                raise StoreError("AUTH")
            # A top-level GraphQL error means the operation did not run.
            raise StoreError("BAD_RESPONSE", "GraphQL error")
        data = doc.get("data")
        if not isinstance(data, dict):
            raise bad_response(write=write)
        return data

    # --- mapping -----------------------------------------------------------------------------

    @staticmethod
    def _money(value: Any, *, write: bool = False) -> Decimal:
        if not isinstance(value, str | int | float) or isinstance(value, bool):
            raise bad_response(write=write, why="money")
        try:
            amount = Decimal(str(value))
        except InvalidOperation:
            raise bad_response(write=write, why="money") from None
        if not amount.is_finite():
            raise bad_response(write=write, why="money")
        return amount

    @staticmethod
    def _str(value: Any, *, write: bool = False, optional: bool = False) -> str:
        if value is None and optional:
            return ""
        if not isinstance(value, str):
            raise bad_response(write=write, why="string")
        return value

    def _product(self, node: Any, currency: str) -> Product:
        if not isinstance(node, dict):
            raise bad_response(write=False)
        variants_raw = (node.get("variants") or {}).get("nodes")
        if not isinstance(variants_raw, list):
            raise bad_response(write=False)
        variants = []
        for v in variants_raw:
            if not isinstance(v, dict) or not isinstance(v.get("availableForSale"), bool):
                raise bad_response(write=False)
            variants.append(
                ProductVariant(
                    id=self._str(v.get("id")),
                    title=self._str(v.get("title"), optional=True),
                    price=self._money(v.get("price")),
                    available=v["availableForSale"],
                    inventory=None,
                )
            )
        url = node.get("onlineStoreUrl")
        return Product(
            id=self._str(node.get("id")),
            title=self._str(node.get("title"), optional=True),
            description=self._str(node.get("description"), optional=True),
            currency=currency,
            url=url if isinstance(url, str) else None,
            variants=tuple(variants),
        )

    def _lines(self, node: Any, *, write: bool) -> tuple[OrderLine, ...]:
        raw = (node.get("lineItems") or {}).get("nodes") if isinstance(node, dict) else None
        if not isinstance(raw, list):
            raise bad_response(write=write)
        out = []
        for item in raw:
            if not isinstance(item, dict) or not isinstance(item.get("quantity"), int):
                raise bad_response(write=write)
            variant = item.get("variant")
            price = ((item.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount")
            out.append(
                OrderLine(
                    variant_id=variant.get("id") if isinstance(variant, dict) else None,
                    title=self._str(item.get("title"), write=write, optional=True),
                    quantity=item["quantity"],
                    unit_price=self._money(price, write=write),
                )
            )
        return tuple(out)

    def _order(self, node: Any, *, write: bool = False) -> Order:
        if not isinstance(node, dict):
            raise bad_response(write=write)
        total = ((node.get("totalPriceSet") or {}).get("shopMoney") or {}).get("amount")
        customer = node.get("customer")
        customer_id = customer.get("id") if isinstance(customer, dict) else None
        tracking: list[str] = []
        tracking_urls: list[str] = []
        fulfillments = node.get("fulfillments") or []
        if not isinstance(fulfillments, list):
            raise bad_response(write=write)
        for f in fulfillments:
            for info in (f.get("trackingInfo") if isinstance(f, dict) else None) or []:
                if isinstance(info, dict):
                    if isinstance(info.get("number"), str):
                        tracking.append(info["number"])
                    if isinstance(info.get("url"), str):
                        tracking_urls.append(info["url"])
        fulfillment = _FULFILLMENT.get(
            self._str(node.get("displayFulfillmentStatus"), write=write),
            str(node.get("displayFulfillmentStatus")).lower(),
        )
        financial_raw = self._str(node.get("displayFinancialStatus"), write=write, optional=True)
        financial = _FINANCIAL.get(financial_raw, financial_raw.lower() or "pending")
        if node.get("cancelledAt"):
            status = "cancelled"
        elif node.get("closed") is True:
            status = "closed"
        else:
            status = "open"
        created = self._str(node.get("createdAt"), write=write)
        name = self._str(node.get("name"), write=write)
        return Order(
            id=self._str(node.get("id"), write=write),
            number=name.lstrip("#"),
            customer_id=customer_id if isinstance(customer_id, str) else None,
            email=node.get("email") if isinstance(node.get("email"), str) else None,
            phone=node.get("phone") if isinstance(node.get("phone"), str) else None,
            status=status,
            financial_status=financial,
            fulfillment_status=fulfillment,
            currency=self._str(node.get("currencyCode"), write=write),
            total=self._money(total, write=write),
            created_at=created,
            lines=self._lines(node, write=write),
            tracking=tuple(tracking),
            tracking_urls=tuple(tracking_urls),
            shipping_address=self._address(node.get("shippingAddress")),
            cancellable=status == "open" and fulfillment == "unfulfilled",
        )

    @staticmethod
    def _address(node: Any) -> Address | None:
        if not isinstance(node, dict):
            return None

        def text(key: str) -> str:
            value = node.get(key)
            return value if isinstance(value, str) else ""

        phone = node.get("phone")
        return Address(
            name=text("name"),
            line1=text("address1"),
            line2=text("address2"),
            city=text("city"),
            region=text("province"),
            postal_code=text("zip"),
            country=text("countryCodeV2"),
            phone=phone if isinstance(phone, str) else None,
        )

    def _draft(self, node: Any, *, write: bool) -> DraftOrder:
        if not isinstance(node, dict):
            raise bad_response(write=write)
        total = ((node.get("totalPriceSet") or {}).get("shopMoney") or {}).get("amount")
        invoice = node.get("invoiceUrl")
        return DraftOrder(
            id=self._str(node.get("id"), write=write),
            total=self._money(total, write=write),
            currency=self._str(node.get("currencyCode"), write=write),
            checkout_url=invoice if isinstance(invoice, str) else None,
            lines=self._lines(node, write=write),
        )

    # --- reads -------------------------------------------------------------------------------

    def search_products(self, query: str, *, limit: int = 5) -> list[Product]:
        words = _search_words(query)
        search = "status:active" + (f" AND ({words})" if words else "")
        data = self._graphql(
            "query($q: String!, $n: Int!) { shop { currencyCode } "
            "products(first: $n, query: $q) { nodes { ...P } } }" + _PRODUCT_FIELDS,
            {"q": search, "n": max(1, min(limit, 25))},
        )
        currency = self._str((data.get("shop") or {}).get("currencyCode"))
        nodes = (data.get("products") or {}).get("nodes")
        if not isinstance(nodes, list):
            raise bad_response(write=False)
        return [self._product(n, currency) for n in nodes][:limit]

    def get_product(self, product_id: str) -> Product | None:
        if not _is_gid("Product", product_id):
            return None
        data = self._graphql(
            "query($id: ID!) { shop { currencyCode } product(id: $id) { ...P } }" + _PRODUCT_FIELDS,
            {"id": product_id},
        )
        node = data.get("product")
        if node is None:
            return None
        if not isinstance(node, dict) or node.get("status") != "ACTIVE":
            return None
        return self._product(node, self._str((data.get("shop") or {}).get("currencyCode")))

    def find_customer(
        self, *, email: str | None = None, phone: str | None = None
    ) -> Customer | None:
        if email and _EMAIL.fullmatch(email):
            search = f'email:"{email}"'
        elif phone and _PHONE.fullmatch(phone):
            search = f'phone:"{phone}"'
        else:
            return None
        data = self._graphql(
            "query($q: String!) { customers(first: 5, query: $q) { nodes { id displayName "
            "defaultEmailAddress { emailAddress } defaultPhoneNumber { phoneNumber } } } }",
            {"q": search},
        )
        nodes = (data.get("customers") or {}).get("nodes")
        if not isinstance(nodes, list):
            raise bad_response(write=False)
        for node in nodes:
            if not isinstance(node, dict):
                raise bad_response(write=False)
            found_email = (node.get("defaultEmailAddress") or {}).get("emailAddress")
            found_phone = (node.get("defaultPhoneNumber") or {}).get("phoneNumber")
            exact = (
                email is not None
                and isinstance(found_email, str)
                and found_email.casefold() == email.casefold()
            ) or (phone is not None and found_phone == phone)
            if exact:
                return Customer(
                    id=self._str(node.get("id")),
                    email=found_email if isinstance(found_email, str) else None,
                    phone=found_phone if isinstance(found_phone, str) else None,
                    name=self._str(node.get("displayName"), optional=True),
                )
        return None

    def find_order_by_number(self, number: str) -> Order | None:
        match = _ORDER_NUMBER.fullmatch(number.strip())
        if match is None:
            return None
        digits = match.group(1)
        data = self._graphql(
            "query($q: String!) { orders(first: 5, query: $q) { nodes { ...O } } }" + _ORDER_FIELDS,
            {"q": f"name:#{digits}"},
        )
        nodes = (data.get("orders") or {}).get("nodes")
        if not isinstance(nodes, list):
            raise bad_response(write=False)
        for node in nodes:
            order = self._order(node)
            if order.number == digits:
                return order
        return None

    def list_orders(self, customer_id: str, *, limit: int = 5) -> list[Order]:
        if not _is_gid("Customer", customer_id):
            return []
        data = self._graphql(
            "query($id: ID!, $n: Int!) { customer(id: $id) { "
            "orders(first: $n, sortKey: CREATED_AT, reverse: true) { nodes { ...O } } } }"
            + _ORDER_FIELDS,
            {"id": customer_id, "n": max(1, min(limit, 25))},
        )
        customer = data.get("customer")
        if customer is None:
            return []
        nodes = (customer.get("orders") or {}).get("nodes") if isinstance(customer, dict) else None
        if not isinstance(nodes, list):
            raise bad_response(write=False)
        orders = [self._order(n) for n in nodes]
        return [o for o in orders if o.customer_id == customer_id][:limit]

    def get_order(self, customer_id: str, order_id: str) -> Order | None:
        if not _is_gid("Customer", customer_id) or not _is_gid("Order", order_id):
            return None
        data = self._graphql(
            "query($id: ID!) { order(id: $id) { ...O } }" + _ORDER_FIELDS, {"id": order_id}
        )
        node = data.get("order")
        if node is None:
            return None
        order = self._order(node)
        return order if order.customer_id == customer_id else None

    # --- writes ------------------------------------------------------------------------------

    def _existing_draft(self, idempotency_key: str) -> DraftOrder | None:
        since = (datetime.now(UTC) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
        data = self._graphql(
            "query($q: String!) { draftOrders(first: 50, query: $q, sortKey: UPDATED_AT, "
            "reverse: true) { nodes { ...D } } }" + _DRAFT_FIELDS,
            {"q": f"created_at:>='{since}'"},
        )
        nodes = (data.get("draftOrders") or {}).get("nodes")
        if not isinstance(nodes, list):
            raise bad_response(write=False)
        for node in nodes:
            attributes = node.get("customAttributes") if isinstance(node, dict) else None
            for attribute in attributes or []:
                if (
                    isinstance(attribute, dict)
                    and attribute.get("key") == IDEMPOTENCY_ATTRIBUTE
                    and attribute.get("value") == idempotency_key
                ):
                    return self._draft(node, write=False)
        return None

    def create_draft_order(
        self, customer_id: str | None, lines: list[CartLine], *, idempotency_key: str
    ) -> DraftOrder:
        if not _IDEMPOTENCY_KEY.fullmatch(idempotency_key):
            raise ValueError("Invalid idempotency key.")
        if customer_id is not None and not _is_gid("Customer", customer_id):
            raise StoreRefused("UNKNOWN_CUSTOMER")
        if not lines:
            raise StoreRefused("EMPTY_CART")
        for line in lines:
            if not _is_gid("ProductVariant", line.variant_id):
                raise StoreRefused("UNKNOWN_VARIANT")
            if not 1 <= line.quantity <= 1000:
                raise StoreRefused("INVALID_QUANTITY")
        existing = self._existing_draft(idempotency_key)
        if existing is not None:
            return existing
        draft_input: dict[str, Any] = {
            "lineItems": [{"variantId": ln.variant_id, "quantity": ln.quantity} for ln in lines],
            "customAttributes": [{"key": IDEMPOTENCY_ATTRIBUTE, "value": idempotency_key}],
            "tags": ["business-mind-agent"],
        }
        if customer_id is not None:
            draft_input["purchasingEntity"] = {"customerId": customer_id}
        data = self._graphql(
            "mutation($input: DraftOrderInput!) { draftOrderCreate(input: $input) { "
            "draftOrder { ...D } userErrors { field message } } }" + _DRAFT_FIELDS,
            {"input": draft_input},
            write=True,
        )
        result = data.get("draftOrderCreate")
        if not isinstance(result, dict):
            raise bad_response(write=True)
        self._raise_user_errors(result.get("userErrors"), default="REFUSED")
        return self._draft(result.get("draftOrder"), write=True)

    @staticmethod
    def _raise_user_errors(errors: Any, *, default: str, force: str | None = None) -> None:
        if not errors:
            return
        if not isinstance(errors, list):
            raise StoreOutcomeUnknown("malformed userErrors")
        first = errors[0] if isinstance(errors[0], dict) else {}
        code = first.get("code")
        if force is not None:
            raise StoreRefused(force)
        raise StoreRefused(code if isinstance(code, str) and code else default)

    def _owned(self, customer_id: str, order_id: str) -> Order:
        order = self.get_order(customer_id, order_id)
        if order is None:
            raise StoreRefused("NOT_FOUND")
        return order

    def _reread(self, customer_id: str, order_id: str) -> Order:
        try:
            order = self.get_order(customer_id, order_id)
        except StoreError:
            raise StoreOutcomeUnknown("re-read after write failed") from None
        if order is None:
            raise StoreOutcomeUnknown("order missing after write")
        return order

    def cancel_order(self, customer_id: str, order_id: str, *, idempotency_key: str) -> Order:
        order = self._owned(customer_id, order_id)
        if not order.cancellable:
            raise StoreRefused("NOT_CANCELLABLE")
        # refund=false: the agent never moves money; a person handles any refund (V-D4).
        data = self._graphql(
            "mutation($id: ID!) { orderCancel(orderId: $id, reason: CUSTOMER, refund: false, "
            "restock: true, notifyCustomer: true) { job { id } "
            "orderCancelUserErrors { field message code } } }",
            {"id": order.id},
            write=True,
        )
        result = data.get("orderCancel")
        if not isinstance(result, dict):
            raise bad_response(write=True)
        self._raise_user_errors(
            result.get("orderCancelUserErrors"), default="NOT_CANCELLABLE", force="NOT_CANCELLABLE"
        )
        return self._reread(customer_id, order.id)

    def update_shipping_address(
        self, customer_id: str, order_id: str, address: Address, *, idempotency_key: str
    ) -> Order:
        order = self._owned(customer_id, order_id)
        if order.status != "open" or order.fulfillment_status != "unfulfilled":
            raise StoreRefused("ALREADY_FULFILLED")
        first, _, last = address.name.strip().partition(" ")
        mailing: dict[str, Any] = {
            "firstName": first,
            "lastName": last,
            "address1": address.line1,
            "address2": address.line2,
            "city": address.city,
            "zip": address.postal_code,
            "countryCode": address.country.upper(),
        }
        if address.region:
            mailing["provinceCode"] = address.region
        if address.phone:
            mailing["phone"] = address.phone
        data = self._graphql(
            "mutation($input: OrderInput!) { orderUpdate(input: $input) { order { ...O } "
            "userErrors { field message } } }" + _ORDER_FIELDS,
            {"input": {"id": order.id, "shippingAddress": mailing}},
            write=True,
        )
        result = data.get("orderUpdate")
        if not isinstance(result, dict):
            raise bad_response(write=True)
        self._raise_user_errors(result.get("userErrors"), default="REFUSED")
        updated = self._order(result.get("order"), write=True)
        if updated.customer_id != customer_id:
            raise StoreOutcomeUnknown("owner mismatch after write")
        return updated
