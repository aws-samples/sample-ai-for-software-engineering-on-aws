import unittest

from storefront.pricing import Item, loyalty_points, order_total_cents, shipping_cents, subtotal_cents


class PricingTest(unittest.TestCase):
    def test_subtotal(self):
        self.assertEqual(subtotal_cents([Item("A", 1250, 2), Item("B", 300)]), 2800)

    def test_shipping_below_threshold(self):
        self.assertEqual(shipping_cents([Item("A", 4999)]), 599)

    def test_free_shipping_at_threshold(self):
        self.assertEqual(shipping_cents([Item("A", 5000)]), 0)

    def test_empty_cart_has_no_shipping(self):
        self.assertEqual(shipping_cents([]), 0)

    def test_order_total(self):
        self.assertEqual(order_total_cents([Item("A", 1000)]), 1599)

    def test_loyalty_points_without_bonus(self):
        self.assertEqual(loyalty_points([Item("A", 4550)]), 45)

    def test_loyalty_points_with_bonus(self):
        self.assertEqual(loyalty_points([Item("A", 10000)]), 150)


if __name__ == "__main__":
    unittest.main()
