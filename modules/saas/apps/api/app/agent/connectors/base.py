"""The store connector interface (design section 6).

Every connector returns these plain dataclasses, never raw store payloads, so the agent and
the policy engine see one shape whatever the store is. Text fields coming from the store are
untrusted (product titles, order notes): callers wrap them as data before the model sees them.

Ownership: ``get_order`` takes the linked customer id and a connector MUST return ``None``
when the order belongs to someone else. The tool layer re-checks ``order.customer_id`` too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol


class StoreError(Exception):
    """The store could not answer (down, timeout, bad response). Leads to a handover."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class StoreOutcomeUnknown(StoreError):
    """A write may or may not have happened (timeout after sending). Re-read before replying."""

    def __init__(self, message: str = "") -> None:
        super().__init__("OUTCOME_UNKNOWN", message)


class StoreRefused(StoreError):
    """The store said no (not cancellable, out of stock...). The customer is told why."""


@dataclass(frozen=True)
class Customer:
    id: str
    email: str | None
    phone: str | None
    name: str = ""


@dataclass(frozen=True)
class ProductVariant:
    id: str
    title: str
    price: Decimal
    available: bool
    inventory: int | None = None


@dataclass(frozen=True)
class Product:
    id: str
    title: str
    description: str
    currency: str
    url: str | None
    variants: tuple[ProductVariant, ...] = ()

    @property
    def price_from(self) -> Decimal | None:
        prices = [v.price for v in self.variants]
        return min(prices) if prices else None


@dataclass(frozen=True)
class OrderLine:
    variant_id: str | None
    title: str
    quantity: int
    unit_price: Decimal


@dataclass(frozen=True)
class Address:
    name: str
    line1: str
    line2: str
    city: str
    region: str
    postal_code: str
    country: str
    phone: str | None = None


@dataclass(frozen=True)
class Order:
    id: str
    number: str
    customer_id: str | None
    email: str | None
    phone: str | None
    status: str  # open | cancelled | closed
    financial_status: str  # pending | paid | refunded | partially_refunded | voided
    fulfillment_status: str  # unfulfilled | partial | fulfilled
    currency: str
    total: Decimal
    created_at: str  # ISO-8601
    lines: tuple[OrderLine, ...] = ()
    tracking: tuple[str, ...] = ()
    tracking_urls: tuple[str, ...] = ()
    shipping_address: Address | None = None
    cancellable: bool = False


@dataclass(frozen=True)
class CartLine:
    variant_id: str
    quantity: int


@dataclass(frozen=True)
class DraftOrder:
    id: str
    total: Decimal
    currency: str
    checkout_url: str | None
    lines: tuple[OrderLine, ...] = field(default_factory=tuple)


class StoreConnector(Protocol):
    kind: str

    def search_products(self, query: str, *, limit: int = 5) -> list[Product]: ...

    def get_product(self, product_id: str) -> Product | None: ...

    def find_customer(
        self, *, email: str | None = None, phone: str | None = None
    ) -> Customer | None: ...

    def find_order_by_number(self, number: str) -> Order | None:
        """Lookup for verification only; the caller compares email/phone itself."""
        ...

    def list_orders(self, customer_id: str, *, limit: int = 5) -> list[Order]: ...

    def get_order(self, customer_id: str, order_id: str) -> Order | None: ...

    def create_draft_order(
        self, customer_id: str | None, lines: list[CartLine], *, idempotency_key: str
    ) -> DraftOrder: ...

    def cancel_order(self, customer_id: str, order_id: str, *, idempotency_key: str) -> Order: ...

    def update_shipping_address(
        self, customer_id: str, order_id: str, address: Address, *, idempotency_key: str
    ) -> Order: ...
