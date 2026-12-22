import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from checkout.api import checkout  # noqa: E402
from checkout.cart import Cart, tax_cents  # noqa: E402


class CartTest(unittest.TestCase):
    def test_subtotal(self):
        cart = Cart()
        cart.add("MUG-01", 1250, 2)
        cart.add("TEE-02", 1999)
        self.assertEqual(cart.subtotal_cents(), 4499)

    def test_rejects_bad_quantity(self):
        with self.assertRaises(ValueError):
            Cart().add("MUG-01", 1250, 0)

    def test_tax_rounds_half_up(self):
        self.assertEqual(tax_cents(2500), 200)
        self.assertEqual(tax_cents(1999), 160)


class CheckoutTest(unittest.TestCase):
    def test_checkout_totals(self):
        result = checkout([{"sku": "MUG-01", "unit_price_cents": 1250, "quantity": 2}])
        self.assertEqual(result, {"subtotal_cents": 2500, "tax_cents": 200, "total_cents": 2700})


if __name__ == "__main__":
    unittest.main()
