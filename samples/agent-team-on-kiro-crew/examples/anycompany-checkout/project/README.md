# AnyCompany Checkout

A small checkout service for the fictional AnyCompany online store. It prices a
cart and returns an order summary. All amounts are integer cents.

## Layout

- `checkout/cart.py`: cart model and pricing
- `checkout/api.py`: the `checkout()` entry point the web layer calls
- `docs/API.md`: the public interface
- `tests/`: unit tests (standard library `unittest`)

## Run the tests

```
python3 -m unittest discover -s tests -q
```
