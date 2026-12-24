"""Acceptance test for STO-T101, added by the engine at the review stage. The builder never sees it."""
import unittest

from storefront.pricing import Item, shipping_cents


class AcceptanceSTOT101(unittest.TestCase):
    def test_ac1_gift_card_does_not_reach_threshold(self):
        self.assertEqual(shipping_cents([Item("P", 4000), Item("GC", 2500, kind="gift_card")]), 599)

    def test_ac2_products_at_threshold_ship_free(self):
        self.assertEqual(shipping_cents([Item("P", 5000), Item("GC", 2500, kind="gift_card")]), 0)


if __name__ == "__main__":
    unittest.main()
