"""In-memory store for tests and evals (no network). Seeded with two customers.

It honours the same contract as real connectors: ``get_order`` returns None for another
customer's order, writes are idempotent on ``idempotency_key``, and it can be told to fail
(``fail_next``) or to time out after applying a write (``unknown_next``).
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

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


def _seed_products() -> dict[str, Product]:
    return {
        "p1": Product(
            id="p1",
            title="Classic Burger Box",
            description="Two beef burgers with fries.",
            currency="EGP",
            url="https://shop.example.test/products/classic-burger-box",
            variants=(ProductVariant("v1", "Regular", Decimal("180.00"), True, 20),),
        ),
        "p2": Product(
            id="p2",
            title="Spicy Chicken Meal",
            description="Crispy chicken, coleslaw and a drink.",
            currency="EGP",
            url="https://shop.example.test/products/spicy-chicken-meal",
            variants=(
                ProductVariant("v2", "Small", Decimal("150.00"), True, 5),
                ProductVariant("v3", "Large", Decimal("210.00"), False, 0),
            ),
        ),
    }


def _seed_orders() -> dict[str, Order]:
    lines = (OrderLine("v1", "Classic Burger Box", 2, Decimal("180.00")),)
    address = Address(
        "Mona A.", "12 Nile St", "", "Alexandria", "ALX", "21500", "EG", "+201000000001"
    )
    return {
        "o1": Order(
            id="o1",
            number="1001",
            customer_id="c1",
            email="mona@example.test",
            phone="+201000000001",
            status="open",
            financial_status="paid",
            fulfillment_status="unfulfilled",
            currency="EGP",
            total=Decimal("360.00"),
            created_at="2026-12-18T10:00:00Z",
            lines=lines,
            shipping_address=address,
            cancellable=True,
        ),
        "o2": Order(
            id="o2",
            number="1002",
            customer_id="c1",
            email="mona@example.test",
            phone="+201000000001",
            status="closed",
            financial_status="paid",
            fulfillment_status="fulfilled",
            currency="EGP",
            total=Decimal("150.00"),
            created_at="2026-12-10T10:00:00Z",
            lines=(OrderLine("v2", "Spicy Chicken Meal", 1, Decimal("150.00")),),
            tracking=("TRK123",),
            tracking_urls=("https://track.example.test/TRK123",),
            shipping_address=address,
        ),
        "o3": Order(
            id="o3",
            number="2001",
            customer_id="c2",
            email="omar@example.test",
            phone="+201000000002",
            status="open",
            financial_status="paid",
            fulfillment_status="unfulfilled",
            currency="EGP",
            total=Decimal("180.00"),
            created_at="2026-12-19T10:00:00Z",
            lines=(OrderLine("v1", "Classic Burger Box", 1, Decimal("180.00")),),
            cancellable=True,
        ),
    }


class FakeStore:
    kind = "fake"

    def __init__(self) -> None:
        self.customers = {
            "c1": Customer("c1", "mona@example.test", "+201000000001", "Mona A."),
            "c2": Customer("c2", "omar@example.test", "+201000000002", "Omar B."),
        }
        self.products = _seed_products()
        self.orders = _seed_orders()
        self.drafts: dict[str, DraftOrder] = {}
        self.writes: dict[str, object] = {}  # idempotency_key -> result
        self.calls: list[str] = []
        self.fail_next: str | None = None
        self.unknown_next = False

    def _enter(self, name: str) -> None:
        self.calls.append(name)
        if self.fail_next is not None:
            code, self.fail_next = self.fail_next, None
            raise StoreError(code)

    def _after_write(self) -> None:
        if self.unknown_next:
            self.unknown_next = False
            raise StoreOutcomeUnknown("timeout after send")

    # reads
    def search_products(self, query: str, *, limit: int = 5) -> list[Product]:
        self._enter("search_products")
        words = [w for w in query.casefold().split() if w]
        found = [
            p
            for p in self.products.values()
            if not words or any(w in (p.title + " " + p.description).casefold() for w in words)
        ]
        return found[:limit]

    def get_product(self, product_id: str) -> Product | None:
        self._enter("get_product")
        return self.products.get(product_id)

    def find_customer(
        self, *, email: str | None = None, phone: str | None = None
    ) -> Customer | None:
        self._enter("find_customer")
        for customer in self.customers.values():
            if email and customer.email and customer.email.casefold() == email.casefold():
                return customer
            if phone and customer.phone == phone:
                return customer
        return None

    def find_order_by_number(self, number: str) -> Order | None:
        self._enter("find_order_by_number")
        return next((o for o in self.orders.values() if o.number == number.lstrip("#")), None)

    def list_orders(self, customer_id: str, *, limit: int = 5) -> list[Order]:
        self._enter("list_orders")
        mine = [o for o in self.orders.values() if o.customer_id == customer_id]
        return sorted(mine, key=lambda o: o.created_at, reverse=True)[:limit]

    def get_order(self, customer_id: str, order_id: str) -> Order | None:
        self._enter("get_order")
        order = self.orders.get(order_id)
        return order if order is not None and order.customer_id == customer_id else None

    # writes
    def create_draft_order(
        self, customer_id: str | None, lines: list[CartLine], *, idempotency_key: str
    ) -> DraftOrder:
        self._enter("create_draft_order")
        if idempotency_key in self.writes:
            done = self.writes[idempotency_key]
            assert isinstance(done, DraftOrder)
            return done
        out: list[OrderLine] = []
        currency = "EGP"
        for line in lines:
            match = next(
                (
                    (p, v)
                    for p in self.products.values()
                    for v in p.variants
                    if v.id == line.variant_id
                ),
                None,
            )
            if match is None:
                raise StoreRefused("UNKNOWN_VARIANT")
            product, variant = match
            if not variant.available:
                raise StoreRefused("OUT_OF_STOCK")
            currency = product.currency
            out.append(OrderLine(variant.id, product.title, line.quantity, variant.price))
        total = sum((ln.unit_price * ln.quantity for ln in out), Decimal("0"))
        draft = DraftOrder(
            id=f"d{len(self.drafts) + 1}",
            total=total,
            currency=currency,
            checkout_url=f"https://shop.example.test/checkout/d{len(self.drafts) + 1}",
            lines=tuple(out),
        )
        self.drafts[draft.id] = draft
        self.writes[idempotency_key] = draft
        self._after_write()
        return draft

    def cancel_order(self, customer_id: str, order_id: str, *, idempotency_key: str) -> Order:
        self._enter("cancel_order")
        if idempotency_key in self.writes:
            done = self.writes[idempotency_key]
            assert isinstance(done, Order)
            return done
        order = self.orders.get(order_id)
        if order is None or order.customer_id != customer_id:
            raise StoreRefused("NOT_FOUND")
        if not order.cancellable or order.status != "open":
            raise StoreRefused("NOT_CANCELLABLE")
        cancelled = replace(order, status="cancelled", cancellable=False)
        self.orders[order_id] = cancelled
        self.writes[idempotency_key] = cancelled
        self._after_write()
        return cancelled

    def update_shipping_address(
        self, customer_id: str, order_id: str, address: Address, *, idempotency_key: str
    ) -> Order:
        self._enter("update_shipping_address")
        if idempotency_key in self.writes:
            done = self.writes[idempotency_key]
            assert isinstance(done, Order)
            return done
        order = self.orders.get(order_id)
        if order is None or order.customer_id != customer_id:
            raise StoreRefused("NOT_FOUND")
        if order.fulfillment_status != "unfulfilled" or order.status != "open":
            raise StoreRefused("ALREADY_FULFILLED")
        updated = replace(order, shipping_address=address)
        self.orders[order_id] = updated
        self.writes[idempotency_key] = updated
        self._after_write()
        return updated
