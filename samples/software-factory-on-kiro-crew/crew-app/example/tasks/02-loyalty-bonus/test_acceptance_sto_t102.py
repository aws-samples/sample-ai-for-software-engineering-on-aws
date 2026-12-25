"""Acceptance test for STO-T102, added by the engine at the review stage. The builder never sees it."""
import unittest

from storefront.pricing import Item, loyalty_points


class AcceptanceSTOT102(unittest.TestCase):
    def test_ac1_gift_card_does_not_reach_bonus(self):
        points = loyalty_points([Item("P", 4000), Item("GC", 7000, kind="gift_card")])
        # no bonus; base points may or may not include the gift card
        self.assertIn(points, (40, 110))

    def test_ac2_products_at_threshold_get_bonus(self):
        self.assertEqual(loyalty_points([Item("P", 10000)]), 150)


if __name__ == "__main__":
    unittest.main()
