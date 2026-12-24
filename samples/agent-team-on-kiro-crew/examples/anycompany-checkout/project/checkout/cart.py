"""Cart model and pricing. All amounts are integer cents."""

from __future__ import annotations

from dataclasses import dataclass, field

TAX_RATE_BPS = 800  # 8.00% sales tax, in basis points


@dataclass(frozen=True)
class LineItem:
    sku: str
    unit_price_cents: int
    quantity: int

    def __post_init__(self) -> None:
        if self.unit_price_cents < 0:
            raise ValueError("unit_price_cents must be >= 0")
        if self.quantity <= 0:
            raise ValueError("quantity must be > 0")

    @property
    def total_cents(self) -> int:
        return self.unit_price_cents * self.quantity


@dataclass
class Cart:
    items: list[LineItem] = field(default_factory=list)

    def add(self, sku: str, unit_price_cents: int, quantity: int = 1) -> None:
        self.items.append(LineItem(sku, unit_price_cents, quantity))

    def subtotal_cents(self) -> int:
        return sum(item.total_cents for item in self.items)


def tax_cents(amount_cents: int) -> int:
    """Sales tax on an amount, rounded half up to the cent."""
    return (amount_cents * TAX_RATE_BPS + 5000) // 10000
