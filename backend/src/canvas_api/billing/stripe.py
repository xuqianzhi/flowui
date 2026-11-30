"""The few Stripe API calls the app makes, and checking its webhooks."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

API_URL = "https://api.stripe.com/v1"
# How old a signed webhook may be.
TOLERANCE_S = 300


class StripeError(Exception):
    pass


def form(value: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Nested dicts and lists as Stripe's form fields: a[b][0][c]=..."""
    if isinstance(value, dict):
        items = value.items()
    elif isinstance(value, list):
        items = enumerate(value)
    else:
        text = str(value).lower() if isinstance(value, bool) else str(value)
        return [(prefix, text)]
    fields: list[tuple[str, str]] = []
    for key, item in items:
        if item is not None:
            fields += form(item, f"{prefix}[{key}]" if prefix else str(key))
    return fields


class Stripe:
    def __init__(self, secret_key: str, transport: httpx.BaseTransport | None = None) -> None:
        self._key = secret_key
        self._transport = transport

    def get(self, path: str, params: dict | None = None) -> dict:
        return self._call("GET", path, params=form(params or {}))

    def post(self, path: str, data: dict) -> dict:
        return self._call("POST", path, data=dict(form(data)))

    def delete(self, path: str) -> dict:
        return self._call("DELETE", path)

    def _call(self, method: str, path: str, **kwargs: Any) -> dict:
        try:
            with httpx.Client(timeout=30, transport=self._transport) as client:
                response = client.request(
                    method, f"{API_URL}{path}", auth=(self._key, ""), **kwargs
                )
        except httpx.HTTPError as exc:
            raise StripeError(f"could not reach Stripe: {exc}") from exc
        if response.status_code >= 400:
            try:
                message = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = f"HTTP {response.status_code}"
            raise StripeError(f"Stripe: {message}")
        return response.json()

    def price_id(self, lookup_key: str) -> str:
        found = self.get("/prices", {"lookup_keys": [lookup_key], "active": True})["data"]
        if not found:
            raise StripeError(f"no Stripe price has the lookup key {lookup_key!r}")
        return found[0]["id"]


def verify_event(payload: bytes, header: str, secret: str) -> dict:
    """The event in a webhook, if Stripe signed it recently; else ValueError."""
    parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
    timestamp = next((v for k, v in parts if k == "t"), "")
    signatures = [v for k, v in parts if k == "v1"]
    if not secret or not timestamp.isdigit() or not signatures:
        raise ValueError("not signed")
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + payload, hashlib.sha256
    ).hexdigest()
    if not any(hmac.compare_digest(expected, s) for s in signatures):
        raise ValueError("bad signature")
    if abs(time.time() - int(timestamp)) > TOLERANCE_S:
        raise ValueError("too old")
    return json.loads(payload)
