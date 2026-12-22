# Checkout API

## `checkout(items) -> dict`

Prices a cart. All amounts are integer cents.

Request:

| Field | Type | Notes |
|---|---|---|
| `items[].sku` | str | product id |
| `items[].unit_price_cents` | int | price of one unit |
| `items[].quantity` | int | defaults to 1 |

Response:

| Field | Type | Notes |
|---|---|---|
| `subtotal_cents` | int | sum of line totals |
| `tax_cents` | int | 8% of the subtotal, rounded half up |
| `total_cents` | int | `subtotal_cents + tax_cents` |

Example:

```python
checkout([{"sku": "MUG-01", "unit_price_cents": 1250, "quantity": 2}])
# {"subtotal_cents": 2500, "tax_cents": 200, "total_cents": 2700}
```
