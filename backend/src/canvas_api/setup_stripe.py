"""Create the products and prices the app sells, in the Stripe account of the
key given, skipping any whose lookup key exists. From backend/:

    docker run --rm --env-file .env -v "$PWD/src:/app/src:ro" \
        flowui/backend:test python -m canvas_api.setup_stripe

That uses STRIPE_SECRET_KEY (test mode). With --live it uses
STRIPE_LIVE_SECRET_KEY, which needs write access to Products and Prices.
"""

from __future__ import annotations

import argparse
import os
import sys

from .billing import plans
from .billing.stripe import Stripe, StripeError

# Stripe Tax: AI as a service, cloud based, business use.
TAX_CODE = "txcd_10105002"


def wanted() -> list[tuple[str, str, int, bool, tuple[str, ...]]]:
    """(lookup key, product name, US dollars, monthly, the lookup keys of its
    earlier prices)."""
    items = [
        (
            p.lookup_key,
            f"FlowUI {p.label}: {p.credits:,} credits a month",
            p.usd,
            True,
            p.old_lookup_keys,
        )
        for p in plans.PLANS.values()
    ]
    name = f"FlowUI top-up: {plans.TOPUP_CREDITS:,} credits"
    items.append((plans.TOPUP_KEY, name, plans.TOPUP_USD, False, ()))
    items.append(
        (
            plans.TOPUP_SUBSCRIBER_KEY,
            f"{name} (subscriber price)",
            plans.TOPUP_SUBSCRIBER_USD,
            False,
            (),
        )
    )
    return items


def _prices(stripe: Stripe, keys: list[str]) -> list[dict]:
    return stripe.get("/prices", {"lookup_keys": keys, "active": True})["data"]


def setup(stripe: Stripe) -> None:
    for key, name, usd, monthly, old_keys in wanted():
        if _prices(stripe, [key]):
            print(f"  {key}: exists")
            continue
        # A new price for a plan goes on the product it already has. The old
        # price keeps its key: subscribers on it are known by it.
        old = _prices(stripe, list(old_keys)) if old_keys else []
        product = (
            old[0]["product"]
            if old
            else stripe.post("/products", {"name": name, "tax_code": TAX_CODE})["id"]
        )
        price = {
            "product": product,
            "currency": "usd",
            "unit_amount": usd * 100,
            "lookup_key": key,
            "tax_behavior": "exclusive",
        }
        if monthly:
            price["recurring"] = {"interval": "month"}
        stripe.post("/prices", price)
        print(f"  {key}: created at ${usd}")


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--live", action="store_true", help="the real account")
    live = args.parse_args().live
    name = "STRIPE_LIVE_SECRET_KEY" if live else "STRIPE_SECRET_KEY"
    key = os.environ.get(name, "").strip().strip("\"'")
    if not key:
        sys.exit(f"{name} is not set")
    if ("_live_" in key) != live:
        sys.exit(f"{name} is not a {'live' if live else 'test'} key")
    try:
        setup(Stripe(key))
    except StripeError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
