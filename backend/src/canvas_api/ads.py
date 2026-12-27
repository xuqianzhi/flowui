"""Meta's Conversions API: tells Meta, from the server, about a signup or a
purchase, so it counts even where the browser's pixel is blocked.

Only for people who accepted the ad cookies in the site's banner (the browser
tells the server, which keeps it on their account: `users.ad_consent`); for
anyone else nothing is sent. Meta gets hashed email, phone and user ID, never
the plain ones. Sending runs in the background and never raises: Meta being
down or refusing an event must not break signing up or paying.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass

import httpx

from .store import Store

log = logging.getLogger(__name__)

GRAPH_URL = "https://graph.facebook.com/v21.0"
TIMEOUT_S = 10


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def signup_event_id(user_id: str) -> str:
    """The ID the browser's pixel gives the same signup, so Meta counts it
    once (see frontend/src/analytics/providers/meta.ts)."""
    return f"signup-{user_id}"


@dataclass(frozen=True)
class Purchase:
    """A payment that went through, to report as a purchase."""

    user_id: str
    event_id: str
    value: float
    currency: str


class MetaEvents:
    def __init__(
        self,
        pixel_id: str,
        token: str,
        test_event_code: str = "",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._pixel_id = pixel_id
        self._token = token
        self._test_code = test_event_code
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self._pixel_id and self._token)

    def send(
        self,
        name: str,
        event_id: str,
        *,
        source_url: str,
        user_id: str,
        email: str = "",
        phone: str = "",
        ip: str = "",
        agent: str = "",
        fbp: str = "",
        fbc: str = "",
        value: float | None = None,
        currency: str = "",
    ) -> bool:
        """Return whether Meta accepted the request."""
        if not self.enabled:
            return False
        user_data: dict = {"external_id": [sha256(user_id)]}
        if email.strip():
            user_data["em"] = [sha256(email.strip().lower())]
        if digits := re.sub(r"\D", "", phone):
            user_data["ph"] = [sha256(digits)]
        for key, field in (
            ("client_ip_address", ip),
            ("client_user_agent", agent),
            ("fbp", fbp),
            ("fbc", fbc),
        ):
            if field:
                user_data[key] = field
        event: dict = {
            "event_name": name,
            "event_time": int(time.time()),
            "event_id": event_id,
            "action_source": "website",
            "event_source_url": source_url,
            "user_data": user_data,
        }
        if value is not None:
            event["custom_data"] = {"value": value, "currency": currency.upper()}
        body: dict = {"data": [event], "access_token": self._token}
        if self._test_code:
            body["test_event_code"] = self._test_code
        try:
            with httpx.Client(transport=self._transport, timeout=TIMEOUT_S) as client:
                response = client.post(f"{GRAPH_URL}/{self._pixel_id}/events", json=body)
            if response.is_success:
                log.info("sent %s to Meta (%s)", name, event_id)
            else:
                log.warning(
                    "Meta refused %s: %s %s", name, response.status_code, _why(response)
                )
            return response.is_success
        except Exception as exc:  # noqa: BLE001 - nothing here may break the caller
            log.warning("could not send %s to Meta: %s", name, type(exc).__name__)
        return False


def _why(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])[:200]
    except Exception:  # noqa: BLE001 - not the shape Meta usually answers in
        return ""


def send_purchase(store: Store, meta: MetaEvents, app_url: str, purchase: Purchase) -> None:
    """Report a payment, if Meta is set up and its payer accepted the ad
    cookies. Never raises."""
    try:
        if not meta.enabled:
            return
        profile = store.ad_profile(purchase.user_id)
        if profile is None:
            return
        key = sha256(purchase.event_id)
        attempt = store.claim_ad_purchase(purchase.user_id, key)
        if attempt is None:
            return
        sent = meta.send(
            "Purchase",
            purchase.event_id,
            source_url=app_url,
            user_id=purchase.user_id,
            email=profile.email,
            phone=profile.phone,
            fbp=profile.fbp,
            fbc=profile.fbc,
            value=purchase.value,
            currency=purchase.currency,
        )
        store.finish_ad_purchase(purchase.user_id, key, attempt, sent)
    except Exception:  # noqa: BLE001 - nothing here may break the caller
        log.exception("could not report a purchase to Meta")
