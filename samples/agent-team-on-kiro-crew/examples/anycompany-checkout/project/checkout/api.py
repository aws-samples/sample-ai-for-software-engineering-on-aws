"""The checkout entry point the web layer calls."""

from __future__ import annotations

from checkout.cart import Cart, tax_cents


def checkout(items: list[dict]) -> dict:
    """Price a cart.

    `items` is a list of {"sku": str, "unit_price_cents": int, "quantity": int}.
    Returns {"subtotal_cents", "tax_cents", "total_cents"}.
    """
    cart = Cart()
    for item in items:
        cart.add(item["sku"], item["unit_price_cents"], item.get("quantity", 1))
    subtotal = cart.subtotal_cents()
    tax = tax_cents(subtotal)
    return {
        "subtotal_cents": subtotal,
        "tax_cents": tax,
        "total_cents": subtotal + tax,
    }
