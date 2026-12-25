"""AnyCompany storefront pricing. Amounts are integer cents."""

from __future__ import annotations

from dataclasses import dataclass

FREE_SHIPPING_THRESHOLD_CENTS = 5_000
SHIPPING_FEE_CENTS = 599
LOYALTY_BONUS_THRESHOLD_CENTS = 10_000
LOYALTY_BONUS_POINTS = 50


@dataclass(frozen=True)
class Item:
    sku: str
    price_cents: int
    quantity: int = 1
    kind: str = "product"  # "product" or "gift_card"


def subtotal_cents(items: list[Item]) -> int:
    return sum(i.price_cents * i.quantity for i in items)


def shipping_cents(items: list[Item]) -> int:
    if not items:
        return 0
    if subtotal_cents(items) >= FREE_SHIPPING_THRESHOLD_CENTS:
        return 0
    return SHIPPING_FEE_CENTS


def loyalty_points(items: list[Item]) -> int:
    """One point per whole unit of currency spent, plus a bonus above the threshold."""
    total = subtotal_cents(items)
    points = total // 100
    if total >= LOYALTY_BONUS_THRESHOLD_CENTS:
        points += LOYALTY_BONUS_POINTS
    return points


def order_total_cents(items: list[Item]) -> int:
    return subtotal_cents(items) + shipping_cents(items)
